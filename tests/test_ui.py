"""The page in a real browser."""
import json
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import BASE, PASSWORD, REALM_URL


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(args=["--no-proxy-server"])
        yield chromium
        chromium.close()


@pytest.fixture
def open_page(browser):
    """Opens the page and signs in as the given person. Collects console errors and requests."""
    context = browser.new_context(viewport={"width": 1060, "height": 720})
    page = context.new_page()
    page.errors = []
    page.requests = []
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.on("console", lambda message: message.type == "error" and page.errors.append(message.text))
    page.on("request", lambda request: page.requests.append(request.url))

    def open_as(username):
        page.goto(f"{REALM_URL}/live-access")
        page.fill("#username", username)
        page.fill("#password", PASSWORD)
        page.click("#kc-login")
        page.wait_for_selector("#people button")
        return page

    yield open_as
    context.close()


def test_shows_people_and_apps(demo, open_page, temp_user):
    demo.sign_in(temp_user, "orders")
    demo.sign_in(temp_user, "wiki")
    page = open_page("boss")
    assert "people connected to" in page.inner_text("#sum")
    assert "demo" in page.inner_text("#sum")
    assert page.locator("#people button", has_text=temp_user).count() == 1
    assert page.locator("#apps button", has_text="wiki").count() == 1


def test_page_makes_no_external_requests_and_no_errors(demo, open_page, temp_user):
    demo.sign_in(temp_user, "orders")
    page = open_page("boss")
    page.locator("#people button", has_text=temp_user).click()
    assert page.errors == []
    assert all(url.startswith(BASE) for url in page.requests)


def test_disconnect_asks_twice_then_removes_the_app(demo, open_page, temp_user):
    demo.sign_in(temp_user, "orders")
    wiki = demo.sign_in(temp_user, "wiki")
    assert demo.is_active(wiki)
    page = open_page("boss")
    page.locator("#people button", has_text=temp_user).click()

    page.locator(".link", has_text="wiki").locator(".cut").click()
    page.locator("text=Tap again to confirm").click()
    page.wait_for_selector("#note:not(:empty)")

    assert f"{temp_user} is disconnected from wiki" in page.inner_text("#note")
    assert "wiki has no logout address" in page.inner_text("#note")
    expect(page.locator("#side")).not_to_contain_text("wiki")
    assert not demo.is_active(wiki)
    assert "code=" not in page.url
    assert page.errors == []


def test_first_click_changes_nothing(demo, open_page, temp_user):
    tokens = demo.sign_in(temp_user, "wiki")
    page = open_page("boss")
    page.locator("#people button", has_text=temp_user).click()
    page.locator(".link", has_text="wiki").locator(".cut").click()
    assert page.locator("text=Tap again to confirm").count() == 1
    assert demo.is_active(tokens)


def test_keeps_updating_after_an_abandoned_confirmation(demo, open_page, temp_user):
    demo.sign_in(temp_user, "wiki")
    page = open_page("boss")
    page.locator("#people button", has_text=temp_user).click()
    page.locator(".link", has_text="wiki").locator(".cut").click()
    page.locator("#people button", has_text="boss").click()  # changes their mind

    demo.sign_in(temp_user, "orders")

    expect(page.locator("#people button", has_text=temp_user)).to_contain_text("2 apps", timeout=20000)


def test_viewer_gets_no_buttons(demo, open_page, temp_user):
    demo.sign_in(temp_user, "wiki")
    page = open_page("viewer")
    page.locator("#people button", has_text=temp_user).click()
    assert "wiki" in page.inner_text("#side")
    assert "The app gets no logout message: no address set" in page.inner_text("#side")
    assert page.locator("#side .cut").count() == 0


def test_does_not_scroll_sideways_on_a_phone(demo, open_page, temp_user):
    demo.sign_in(temp_user, "wiki")
    page = open_page("boss")
    page.locator("#people button", has_text=temp_user).click()
    page.set_viewport_size({"width": 375, "height": 900})
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth") <= 375


def test_search_reaches_people_who_were_cut_from_the_list(demo, open_page, temp_user):
    """Plays a large realm: the full list comes back cut and without the person, the search is real."""
    demo.sign_in(temp_user, "wiki")
    page = open_page("boss")

    def cut_list(route):
        answer = route.fetch()
        data = answer.json()
        hidden = {p["id"] for p in data["people"] if p["name"] == temp_user}
        data["people"] = [p for p in data["people"] if p["id"] not in hidden]
        data["links"] = [link for link in data["links"] if link["user"] not in hidden]
        data["cut"] = True
        route.fulfill(response=answer, json=data)

    page.route("**/live-access/data", cut_list)
    person = page.locator("#people button", has_text=temp_user)
    expect(person).to_have_count(0, timeout=20000)

    page.fill("#q", temp_user)
    person.click()
    expect(page.locator("#side .cut", has_text="Sign out everywhere")).to_have_count(1)


def test_names_are_shown_as_text(demo, open_page, temp_user):
    name = '<img src=x onerror="window.ran=1">'
    client = demo.admin("clients?clientId=wiki")[1][0]
    admin = BASE + "/admin/realms/demo/clients/" + client["id"]

    def rename(new):
        request = urllib.request.Request(admin, json.dumps({**client, "name": new}).encode(), method="PUT", headers={
            "Authorization": "Bearer " + demo.admin_token(), "Content-Type": "application/json"})
        urllib.request.urlopen(request).close()

    rename(name)
    try:
        demo.sign_in(temp_user, "wiki")
        page = open_page("boss")
        page.locator("#people button", has_text=temp_user).click()
        assert name in page.inner_text("#side")
        assert page.locator("main img").count() == 0
        assert page.evaluate("window.ran") is None
    finally:
        rename("")


def test_sign_out_ends_the_admins_own_session(demo, open_page):
    page = open_page("boss")
    with page.expect_request("**/live-access/data") as sent:
        pass
    token = sent.value.headers["authorization"].removeprefix("Bearer ")
    page.click("text=Sign out")
    page.wait_for_selector("#kc-login")  # asks for the password again
    assert demo.call("data", token)[0] == 401


def test_does_nothing_inside_another_page(browser):
    page = browser.new_page()
    try:
        # Keycloak's default headers allow framing by the same site, so here only the page's own check stops it.
        page.route(f"{BASE}/outer", lambda route: route.fulfill(
            content_type="text/html", body=f'<iframe src="{BASE}/realms/demo/live-access"></iframe>'))
        page.goto(f"{BASE}/outer")
        expect(page.frame_locator("iframe").locator("#sum")).to_have_text("This page does not work inside another page.")
    finally:
        page.close()
