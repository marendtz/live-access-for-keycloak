"""Starts a real Keycloak with the plugin and the demo realm, once per test run.

KEYCLOAK_HOME must point to an unpacked Keycloak. Use a folder you can throw
away: the tests put the jar and the realm into it and delete its H2 database.
"""
import base64
import json
import os
import pathlib
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import pytest
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).parent.parent
PORT = 8080
BASE = f"http://localhost:{PORT}"
REALM_URL = f"{BASE}/realms/demo"
PASSWORD = "demo-password"
API_CLIENT = ("api", "demo-api-secret")
ADMIN = ("admin", "test-admin-only")


def http(url, form=None, body=None, token=None, basic=None):
    """Returns (status, answer). The answer is parsed JSON if the server sent JSON."""
    headers = {}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    if basic:
        headers["Authorization"] = "Basic " + base64.b64encode(":".join(basic).encode()).decode()
    request = urllib.request.Request(url, data, headers)
    try:
        with urllib.request.urlopen(request) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    text = raw.decode()
    return status, json.loads(text) if text[:1] in ("{", "[") else text


def _wait_for_keycloak(process):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError("Keycloak stopped while starting, see the log in the temp folder")
        try:
            if http(REALM_URL)[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("Keycloak did not become ready in 2 minutes")


@pytest.fixture(scope="session", autouse=True)
def keycloak(tmp_path_factory):
    home = os.environ.get("KEYCLOAK_HOME")
    if not home:
        pytest.exit("Set KEYCLOAK_HOME to an unpacked Keycloak 26.8.3", returncode=2)
    home = pathlib.Path(home)
    jar = pathlib.Path(os.environ.get("LIVE_ACCESS_JAR", ROOT / "target/live-access-for-keycloak.jar"))
    installed_jar = home / "providers" / jar.name
    installed_realm = home / "data/import/realm.json"

    shutil.rmtree(home / "data/h2", ignore_errors=True)
    shutil.copy(jar, installed_jar)
    installed_realm.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "demo/realm.json", installed_realm)

    log = open(tmp_path_factory.mktemp("keycloak") / "keycloak.log", "w")
    environment = dict(os.environ, KC_BOOTSTRAP_ADMIN_USERNAME=ADMIN[0], KC_BOOTSTRAP_ADMIN_PASSWORD=ADMIN[1])
    process = subprocess.Popen(
        [str(home / "bin/kc.sh"), "start-dev", "--import-realm", f"--http-port={PORT}"],
        env=environment, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        _wait_for_keycloak(process)
        yield process
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
        installed_jar.unlink(missing_ok=True)
        installed_realm.unlink(missing_ok=True)
        installed_realm.parent.rmdir()
        shutil.rmtree(home / "data/h2", ignore_errors=True)
        log.close()


class Demo:
    """Small helpers for talking to the demo realm."""

    def sign_in(self, username, client, scope="openid", password=PASSWORD):
        status, tokens = http(f"{REALM_URL}/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": client, "username": username,
            "password": password, "scope": scope})
        return tokens if status == 200 else None

    def refresh(self, tokens, client):
        return http(f"{REALM_URL}/protocol/openid-connect/token", form={
            "grant_type": "refresh_token", "client_id": client,
            "refresh_token": tokens["refresh_token"]})[0]

    def introspect(self, access_token):
        """What Keycloak says about a token, asked the way an API would ask."""
        return http(f"{REALM_URL}/protocol/openid-connect/token/introspect",
                    form={"token": access_token}, basic=API_CLIENT)[1]

    def is_active(self, tokens):
        return self.introspect(tokens["access_token"])["active"] is True

    def call(self, path, token, body=None):
        return http(f"{REALM_URL}/live-access/{path}", body=body, token=token)

    def admin_token(self):
        status, tokens = http(f"{BASE}/realms/master/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": "admin-cli",
            "username": ADMIN[0], "password": ADMIN[1]})
        assert status == 200
        return tokens["access_token"]

    def admin(self, path, body=None):
        return http(f"{BASE}/admin/realms/demo/{path}", body=body, token=self.admin_token())

    def new_user(self):
        name = "tmp-" + uuid.uuid4().hex[:8]
        status, _ = self.admin("users", {
            "username": name, "enabled": True, "email": name + "@example.com", "emailVerified": True,
            "firstName": "Tmp", "lastName": "Demo",
            "credentials": [{"type": "password", "value": PASSWORD, "temporary": False}]})
        assert status == 201
        return name

    def make_realm_admin(self, name):
        user = self.admin(f"users?username={name}&exact=true")[1][0]["id"]
        client = self.admin("clients?clientId=realm-management")[1][0]["id"]
        role = self.admin(f"clients/{client}/roles/realm-admin")[1]
        assert self.admin(f"users/{user}/role-mappings/clients/{client}", [role])[0] == 204

    def delete_user(self, user_id):
        request = urllib.request.Request(f"{BASE}/admin/realms/demo/users/{user_id}", method="DELETE",
                                         headers={"Authorization": "Bearer " + self.admin_token()})
        urllib.request.urlopen(request).close()

    def overview(self, token):
        """(people by name, links by (person, app)) as the page sees them."""
        status, data = self.call("data", token)
        assert status == 200
        names = {p["id"]: p["name"] for p in data["people"]}
        ids = {p["name"]: p["id"] for p in data["people"]}
        links = {(names[link["user"]], link["app"]): link for link in data["links"]}
        return ids, links


@pytest.fixture(scope="session")
def demo():
    return Demo()


@pytest.fixture
def boss(demo):
    """A token of the admin 'boss' for the page's own client."""
    return demo.sign_in("boss", "live-access")["access_token"]


@pytest.fixture
def temp_user(demo):
    """A fresh person that a test may disconnect or block. Removed afterwards."""
    name = demo.new_user()
    yield name
    status, found = demo.admin(f"users?username={name}&exact=true")
    if found:
        demo.delete_user(found[0]["id"])


@pytest.fixture(scope="session")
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

    def open_as(username, realm_url=REALM_URL):
        page.goto(f"{realm_url}/live-access")
        page.fill("#username", username)
        page.fill("#password", PASSWORD)
        page.click("#kc-login")
        page.wait_for_selector("#people button")
        return page

    yield open_as
    context.close()
