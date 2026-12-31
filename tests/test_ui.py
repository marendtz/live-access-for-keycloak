"""The page in a real browser."""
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


def test_draws_thousands_of_people_without_freezing(open_page):
    page = open_page("boss")
    people = [{"id": f"u{n}", "name": f"person-{n:04}", "you": False, "canManage": True} for n in range(6000)]
    links = [{"user": f"u{n}", "client": f"c{n % 3}", "clientId": f"app-{n % 3}", "app": f"app-{n % 3}",
              "since": 0, "last": 0, "sessions": 1, "permanent": False, "notified": False, "rights": []}
             for n in range(6000)]
    page.route("**/live-access/data", lambda route: route.fulfill(json={
        "realm": "big", "people": people, "links": links, "now": 60, "tokenSeconds": 60, "cut": False}))
    page.reload()
    expect(page.locator("#people button")).to_have_count(6000)

    milliseconds = page.evaluate("() => { const start = performance.now(); draw(); return performance.now() - start; }")

    print(f"drawing 6000 people took {milliseconds:.0f} ms")
    assert milliseconds < 1000
    assert page.locator("#lines path").count() == 6000
    assert page.inner_text("#apps button >> nth=0").split("\n") == ["app-0", "2000 people"]
    assert page.locator("#people button").first.inner_text().split("\n") == ["person-0000", "1 app"]
