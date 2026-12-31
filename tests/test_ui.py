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


def test_says_that_it_is_loading(open_page):
    page = open_page("boss")
    page.route("**/live-access/data", lambda route: None)  # no answer yet
    page.reload()
    expect(page.locator("#sum")).to_have_text("Loading…")


def test_a_slow_server_gets_one_refresh_at_a_time(demo, open_page, temp_user):
    demo.sign_in(temp_user, "wiki")
    page = open_page("boss")
    page.clock.install()
    page.reload()
    person = page.locator("#people button", has_text=temp_user)
    expect(person).to_be_visible()
    waiting = []  # requests without an answer
    page.route("**/live-access/data", waiting.append)

    def wait(seconds):
        page.clock.run_for(seconds * 1000)
        page.wait_for_timeout(300)

    wait(45)
    assert len(waiting) == 1
    wait(35)  # over a minute without an answer: ask again
    assert len(waiting) == 2

    demo.sign_in(temp_user, "orders")
    waiting[1].continue_()
    expect(person).to_contain_text("2 apps")
    waiting[0].fulfill(json={"realm": "late", "people": [], "links": [], "now": 0, "tokenSeconds": 60, "cut": False})
    page.wait_for_timeout(300)
    expect(person).to_contain_text("2 apps")  # the late answer is older than what is shown

    wait(10)
    assert len(waiting) == 3  # and refreshing goes on
