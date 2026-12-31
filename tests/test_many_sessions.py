"""Thousands of real sign-ins: the limit of 5000 sessions per kind, and the time of the first load."""
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from playwright.sync_api import expect

from conftest import BASE, PASSWORD, http

LIMIT = 5000  # Access.MAX_SESSIONS
PEOPLE = 50
CUT_NOTE = "Only the first sessions are shown."


class Crowd:
    """A realm of its own, so that the other tests do not see these sessions."""

    def __init__(self, demo, kind, people=PEOPLE):
        self.demo = demo
        self.people = people
        self.name = "many-" + kind
        self.url = f"{BASE}/realms/{self.name}"
        self.scope = "openid offline_access" if kind == "offline" else "openid"
        self.signed_in = 0
        status, answer = http(f"{BASE}/admin/realms", body=self._realm(), token=demo.admin_token())
        assert status == 201, answer

    def _realm(self):
        def person(username, **more):
            return {"username": username, "enabled": True, "email": username + "@example.com", "emailVerified": True,
                    "firstName": "Many", "lastName": "Demo", "realmRoles": ["default-roles-" + self.name],
                    "credentials": [{"type": "password", "value": PASSWORD, "temporary": False}], **more}

        def client(client_id, **more):
            return {"clientId": client_id, "publicClient": True, "directAccessGrantsEnabled": True, **more}

        return {
            "realm": self.name, "enabled": True, "sslRequired": "none",
            # Thousands of sign-ins in seconds. Never do this in a real realm.
            "passwordPolicy": "hashAlgorithm(pbkdf2-sha256) and hashIterations(1)",
            "roles": {"client": {"app": [{"name": "use"}]}},
            "clients": [client("app", optionalClientScopes=["offline_access"]),
                        client("live-access", redirectUris=[self.url + "/live-access"])],
            "users": [person("boss", clientRoles={"realm-management": ["view-users", "view-clients", "manage-users"]})]
                     + [person(f"person-{n}") for n in range(self.people)]}

    def token(self, username, client, scope="openid"):
        status, tokens = http(f"{self.url}/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": client, "username": username,
            "password": PASSWORD, "scope": scope})
        assert status == 200, tokens
        return tokens["access_token"]

    def sign_in(self, count):
        """The next sign-ins, one session each, shared evenly between the people."""
        numbers = range(self.signed_in, self.signed_in + count)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda n: self.token(f"person-{n % self.people}", "app", self.scope), numbers))
        self.signed_in += count

    def read(self, token):
        """(sessions of this kind in the answer, whether the answer says that some may be missing)"""
        status, data = http(f"{self.url}/live-access/data", token=token)
        assert status == 200
        offline = "offline_access" in self.scope
        return sum(link["sessions"] for link in data["links"] if link["permanent"] is offline), data["cut"]

    def person_id(self, username):
        url = f"{BASE}/admin/realms/{self.name}/users?username={username}&exact=true"
        return http(url, token=self.demo.admin_token())[1][0]["id"]

    def remove(self):
        request = urllib.request.Request(f"{BASE}/admin/realms/{self.name}", method="DELETE",
                                         headers={"Authorization": "Bearer " + self.demo.admin_token()})
        urllib.request.urlopen(request).close()


@pytest.fixture(params=["normal", "offline"])
def crowd(demo, request):
    crowd = Crowd(demo, request.param)
    yield crowd
    crowd.remove()


def test_more_than_5000_sessions_are_cut_and_the_page_says_so(crowd, open_page):
    boss = crowd.token("boss", "live-access")
    crowd.sign_in(PEOPLE)
    page = open_page("boss", crowd.url)
    expect(page.locator("#sum")).to_contain_text("people connected to")
    expect(page.locator("#sum")).not_to_contain_text(CUT_NOTE)

    already, _ = crowd.read(boss)  # the sign-ins of boss are normal sessions too
    crowd.sign_in(LIMIT - 1 - already)
    assert crowd.read(boss) == (LIMIT - 1, False)

    crowd.sign_in(1)
    assert crowd.read(boss) == (LIMIT, True)  # nothing is missing yet, but there may be more

    crowd.sign_in(1)
    assert crowd.read(boss) == (LIMIT, True)
    expect(page.locator("#sum")).to_contain_text(CUT_NOTE, timeout=20000)  # by itself, without a reload
    assert page.errors == []

    # The cut is only in what is shown: signing a person out still ends all of their sessions.
    user = crowd.person_id("person-0")
    status, answer = http(f"{crowd.url}/live-access/disconnect", body={"user": user}, token=boss)
    assert (status, answer) == (200, {"ended": len(range(0, crowd.signed_in, PEOPLE))})


def test_the_first_load_is_fast_when_the_user_cache_is_empty(demo):
    """As after a restart of Keycloak. With one big transaction, 2000 people took 13 seconds."""
    crowd = Crowd(demo, "cold", people=2000)
    try:
        crowd.sign_in(2000)
        boss = crowd.token("boss", "live-access")
        crowd.read(boss)  # so that only the user cache is cold
        assert http(f"{BASE}/admin/realms/{crowd.name}/clear-user-cache", body={}, token=demo.admin_token())[0] == 204

        started = time.monotonic()
        sessions, _ = crowd.read(boss)
        seconds = time.monotonic() - started

        print(f"first load of 2000 people took {seconds:.1f} s")
        assert sessions == 2001
        assert seconds < 6
    finally:
        crowd.remove()
