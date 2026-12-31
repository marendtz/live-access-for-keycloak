"""The API of the plugin, against a real Keycloak with the demo realm."""
import base64
import json
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import REALM_URL


def unexpired_when_read_locally(access_token):
    """What an API sees that only looks at the token itself."""
    payload = access_token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return claims["exp"] > time.time()


def claims_of(jwt):
    payload = jwt.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


@pytest.fixture
def receiver():
    """Plays the app 'orders': listens where the demo realm sends back-channel logouts."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            received.append(urllib.parse.parse_qs(body)["logout_token"][0])
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("localhost", 8099), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield received
    server.shutdown()
    server.server_close()


def sign_in_to(demo, user, *apps, offline=()):
    """Signs the user in to each app. Returns the tokens by app name."""
    tokens = {app: demo.sign_in(user, app) for app in apps}
    for app in offline:
        tokens[app] = demo.sign_in(user, app, scope="openid offline_access")
    return tokens


# ---- What the page shows ------------------------------------------------------

def test_lists_who_is_connected_to_what(demo, boss):
    sign_in_to(demo, "anna", "orders", "payroll")
    sign_in_to(demo, "ben", "orders")
    _, links = demo.overview(boss)
    assert {("anna", "orders"), ("anna", "payroll"), ("ben", "orders")} <= set(links)


def test_marks_permanent_access(demo, boss):
    sign_in_to(demo, "anna", "orders", offline=["payroll"])
    _, links = demo.overview(boss)
    assert links["anna", "payroll"]["permanent"] is True
    assert links["anna", "orders"]["permanent"] is False


def test_shows_where_a_right_comes_from(demo, boss):
    sign_in_to(demo, "anna", "orders", "payroll")
    _, links = demo.overview(boss)
    assert links["anna", "payroll"]["rights"] == [{"role": "edit", "from": ["group Finance"]}]
    assert links["anna", "orders"]["rights"] == [{"role": "edit", "from": ["given directly"]}]


def test_access_tokens_last_one_hour(demo):
    assert demo.sign_in("ben", "orders")["expires_in"] == 3600


def test_reports_the_token_lifetime_and_who_you_are(demo, boss):
    status, data = demo.call("data", boss)
    assert status == 200
    assert data["realm"] == "demo"
    assert data["tokenSeconds"] == 3600
    assert [p["name"] for p in data["people"] if p["you"]] in ([], ["boss"])


# ---- Ending access ---------------------------------------------------------------

def test_disconnect_one_app_is_felt_at_once(demo, boss, temp_user):
    tokens = sign_in_to(demo, temp_user, "orders")["orders"]
    ids, links = demo.overview(boss)
    assert demo.is_active(tokens)

    status, answer = demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})

    assert (status, answer) == (200, {"ended": 1})
    assert unexpired_when_read_locally(tokens["access_token"])
    assert not demo.is_active(tokens)
    assert demo.refresh(tokens, "orders") == 400


def test_disconnect_keeps_other_apps_and_other_people(demo, boss, temp_user):
    mine = sign_in_to(demo, temp_user, "orders", "payroll")
    other = sign_in_to(demo, "ben", "orders")["orders"]
    ids, links = demo.overview(boss)

    demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})

    assert not demo.is_active(mine["orders"])
    assert demo.is_active(mine["payroll"])
    assert demo.is_active(other)


def test_disconnect_ends_permanent_access(demo, boss, temp_user):
    tokens = sign_in_to(demo, temp_user, offline=["payroll"])["payroll"]
    ids, links = demo.overview(boss)
    assert links[temp_user, "payroll"]["permanent"]

    status, _ = demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "payroll"]["client"]})

    assert status == 200
    assert not demo.is_active(tokens)
    assert demo.refresh(tokens, "payroll") == 400


def test_disconnect_is_not_a_block(demo, boss, temp_user):
    sign_in_to(demo, temp_user, "orders")
    ids, links = demo.overview(boss)
    demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})
    assert demo.sign_in(temp_user, "orders") is not None


def test_disconnect_everywhere(demo, boss, temp_user):
    tokens = sign_in_to(demo, temp_user, "orders", "payroll", "wiki")
    ids, _ = demo.overview(boss)

    status, _ = demo.call("disconnect", boss, {"user": ids[temp_user]})

    assert status == 200
    assert not any(demo.is_active(t) for t in tokens.values())
    assert all(demo.refresh(t, app) == 400 for app, t in tokens.items())


def test_block_ends_access_and_stops_new_sign_ins(demo, boss, temp_user):
    tokens = sign_in_to(demo, temp_user, "orders")["orders"]
    ids, _ = demo.overview(boss)

    status, _ = demo.call("block", boss, {"user": ids[temp_user]})

    assert status == 200
    assert not demo.is_active(tokens)
    assert demo.sign_in(temp_user, "orders") is None


def test_cannot_block_yourself(demo, boss):
    ids, _ = demo.overview(boss)
    assert demo.call("block", boss, {"user": ids["boss"]})[0] == 400
    assert demo.sign_in("boss", "live-access") is not None


def test_unknown_person_is_not_found(demo, boss):
    assert demo.call("disconnect", boss, {"user": "no-such-user"})[0] == 404
    assert demo.call("disconnect", boss, {})[0] == 404


def test_unknown_app_is_not_found(demo, boss, temp_user):
    sign_in_to(demo, temp_user, "orders")
    ids, _ = demo.overview(boss)
    assert demo.call("disconnect", boss, {"user": ids[temp_user], "client": "no-such-app"})[0] == 404


# ---- Who may do what ---------------------------------------------------------------

def test_viewer_sees_but_cannot_change(demo, temp_user):
    viewer = demo.sign_in("viewer", "live-access")["access_token"]
    tokens = sign_in_to(demo, temp_user, "orders")["orders"]
    ids, links = demo.overview(viewer)
    assert links[temp_user, "orders"]

    assert demo.call("disconnect", viewer, {"user": ids[temp_user]})[0] == 403
    assert demo.call("block", viewer, {"user": ids[temp_user]})[0] == 403
    assert demo.is_active(tokens)


def test_cannot_touch_someone_with_more_admin_rights(demo, boss, temp_user):
    demo.make_realm_admin(temp_user)
    tokens = demo.sign_in(temp_user, "orders")
    ids, _ = demo.overview(boss)

    assert demo.call("disconnect", boss, {"user": ids[temp_user]})[0] == 403
    assert demo.call("block", boss, {"user": ids[temp_user]})[0] == 403
    assert demo.is_active(tokens)
    person = next(p for p in demo.call("data", boss)[1]["people"] if p["name"] == temp_user)
    assert person["canManage"] is False


def test_viewer_is_told_what_they_cannot_manage(demo, temp_user):
    viewer = demo.sign_in("viewer", "live-access")["access_token"]
    sign_in_to(demo, temp_user, "orders")
    _, data = demo.call("data", viewer)
    assert not any(p["canManage"] for p in data["people"])


def test_ordinary_user_sees_nothing(demo):
    token = demo.sign_in("ben", "live-access")["access_token"]
    assert demo.call("data", token)[0] == 403


def test_token_of_another_app_is_refused(demo):
    token = demo.sign_in("boss", "orders")["access_token"]
    assert demo.call("data", token)[0] == 403


def test_no_token_no_data(demo):
    assert demo.call("data", None)[0] == 401
    assert demo.call("data", "not-a-token")[0] == 401


# ---- Telling the app ---------------------------------------------------------------

def test_only_apps_with_a_logout_address_are_marked_as_told(demo, boss, temp_user):
    sign_in_to(demo, temp_user, "orders", "wiki")
    _, links = demo.overview(boss)
    assert links[temp_user, "orders"]["notified"] is True
    assert links[temp_user, "wiki"]["notified"] is False


def test_disconnect_sends_the_app_a_logout_token(demo, boss, temp_user, receiver):
    sign_in_to(demo, temp_user, "orders")
    ids, links = demo.overview(boss)

    demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})

    for _ in range(50):
        if receiver:
            break
        time.sleep(.1)
    assert len(receiver) == 1
    claims = claims_of(receiver[0])
    assert claims["sub"] == ids[temp_user]
    assert claims["sid"]
    assert claims["aud"] == "orders"
    assert "http://schemas.openid.net/event/backchannel-logout" in claims["events"]
    assert "nonce" not in claims


@pytest.mark.parametrize("everywhere", [False, True])
def test_the_app_is_told_about_permanent_access_too(demo, boss, temp_user, receiver, everywhere):
    tokens = sign_in_to(demo, temp_user, offline=["orders"])["orders"]
    ids, links = demo.overview(boss)
    body = {"user": ids[temp_user]}
    if not everywhere:
        body["client"] = links[temp_user, "orders"]["client"]

    assert demo.call("disconnect", boss, body) == (200, {"ended": 1})

    time.sleep(1)
    assert len(receiver) == 1
    assert claims_of(receiver[0])["sid"] == claims_of(tokens["access_token"])["sid"]
    assert not demo.is_active(tokens)
    assert demo.refresh(tokens, "orders") == 400


def test_disconnect_works_when_the_app_does_not_answer(demo, boss, temp_user):
    tokens = sign_in_to(demo, temp_user, "orders")["orders"]
    ids, links = demo.overview(boss)  # nothing listens on the logout address of orders

    started = time.monotonic()
    status, answer = demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})
    seconds = time.monotonic() - started

    print(f"disconnect with a dead app took {seconds:.2f} s")
    assert (status, answer) == (200, {"ended": 1})
    assert not demo.is_active(tokens)


# ---- Record and page files -------------------------------------------------------

def test_actions_are_written_to_the_admin_events(demo, boss, temp_user):
    sign_in_to(demo, temp_user, "orders")
    ids, links = demo.overview(boss)
    demo.call("disconnect", boss, {"user": ids[temp_user], "client": links[temp_user, "orders"]["client"]})

    _, events = demo.admin("admin-events?operationTypes=ACTION&max=50")

    mine = [e for e in events if e["resourcePath"] == f"users/{ids[temp_user]}/disconnect"]
    assert len(mine) == 1
    assert json.loads(mine[0]["representation"]) == {"action": "disconnect", "client": links[temp_user, "orders"]["client"]}


def fetch(path):
    with urllib.request.urlopen(f"{REALM_URL}/live-access{path}") as response:
        assert response.status == 200
        return response.headers, response.read().decode()


@pytest.mark.parametrize("path", ["", "/app.js", "/style.css"])
def test_page_files_are_not_cached_or_sniffed(path):
    headers, _ = fetch(path)
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"


@pytest.mark.parametrize("path", ["/app.js", "/style.css"])
def test_scripts_and_styles_carry_the_policy_header(path):
    csp = fetch(path)[0]["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe" not in csp


def test_page_states_its_own_policy_because_keycloak_replaces_the_header():
    _, html = fetch("")
    assert 'http-equiv="Content-Security-Policy"' in html
    assert "default-src 'none'; script-src 'self'" in html
    assert "unsafe" not in html
    assert "<script>" not in html and "style=" not in html


# ---- Searching past the limit -----------------------------------------------------

def test_search_finds_a_person_by_part_of_the_name(demo, boss, temp_user):
    sign_in_to(demo, temp_user, "orders", offline=["payroll"])
    sign_in_to(demo, "ben", "orders")
    status, data = demo.call(f"data?search={temp_user[2:]}", boss)
    assert status == 200
    assert [p["name"] for p in data["people"]] == [temp_user]
    assert {link["app"]: link["permanent"] for link in data["links"]} == {"orders": False, "payroll": True}


def test_search_needs_the_same_rights(demo):
    token = demo.sign_in("ben", "live-access")["access_token"]
    assert demo.call("data?search=anna", token)[0] == 403
    assert demo.call("data?search=anna", None)[0] == 401
