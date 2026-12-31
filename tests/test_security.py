"""Attempts to get past the admin checks, against a real Keycloak with the demo realm."""
import json
import urllib.error
import urllib.request

import pytest

from conftest import BASE, REALM_URL, http

HELPER_RIGHTS = ["view-users", "view-clients", "manage-users"]


def change(demo, method, path, body=None):
    """PUT, DELETE or an empty POST on Keycloak's own admin API."""
    request = urllib.request.Request(
        f"{BASE}/admin/realms/demo/{path}", method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + demo.admin_token(), "Content-Type": "application/json"})
    urllib.request.urlopen(request).close()


def id_of(demo, name):
    return demo.admin(f"users?username={name}&exact=true")[1][0]["id"]


def admin_client(demo):
    return demo.admin("clients?clientId=realm-management")[1][0]["id"]


def admin_roles(demo, *names):
    return [demo.admin(f"clients/{admin_client(demo)}/roles/{name}")[1] for name in names]


def give(demo, name, *rights):
    path = f"users/{id_of(demo, name)}/role-mappings/clients/{admin_client(demo)}"
    assert demo.admin(path, admin_roles(demo, *rights))[0] == 204


def page_token(demo, name):
    return demo.sign_in(name, "live-access")["access_token"]


def assert_untouchable(demo, admin, person):
    """The admin can neither disconnect nor block the person, whose access stays."""
    tokens = demo.sign_in(person, "orders")
    order = {"user": id_of(demo, person)}
    token = page_token(demo, admin)
    assert demo.call("disconnect", token, order)[0] == 403
    assert demo.call("block", token, order)[0] == 403
    assert demo.is_active(tokens)


@pytest.fixture
def helper(demo):
    """An admin with just enough rights to use the page. Removed afterwards."""
    name = demo.new_user()
    give(demo, name, *HELPER_RIGHTS)
    yield name
    demo.delete_user(id_of(demo, name))


# ---- People with more rights ---------------------------------------------------

def test_helper_can_disconnect_an_ordinary_person(demo, helper, temp_user):
    tokens = demo.sign_in(temp_user, "orders")
    assert demo.call("disconnect", page_token(demo, helper), {"user": id_of(demo, temp_user)})[0] == 200
    assert not demo.is_active(tokens)


@pytest.mark.parametrize("right", ["realm-admin", "manage-realm", "manage-clients", "impersonation", "view-events"])
def test_helper_cannot_touch_someone_with_one_more_right(demo, helper, temp_user, right):
    give(demo, temp_user, right)
    assert_untouchable(demo, helper, temp_user)


def test_a_right_from_a_parent_group_counts(demo, helper, temp_user):
    name = "group-" + temp_user
    assert demo.admin("groups", {"name": name})[0] == 201
    parent = next(g["id"] for g in demo.admin("groups")[1] if g["name"] == name)
    try:
        assert demo.admin(f"groups/{parent}/children", {"name": "child"})[0] == 201
        child = demo.admin(f"groups/{parent}/children")[1][0]["id"]
        rights = admin_roles(demo, "manage-realm")
        assert demo.admin(f"groups/{parent}/role-mappings/clients/{admin_client(demo)}", rights)[0] == 204
        change(demo, "PUT", f"users/{id_of(demo, temp_user)}/groups/{child}")
        assert_untouchable(demo, helper, temp_user)
    finally:
        change(demo, "DELETE", f"groups/{parent}")


def test_a_right_inside_another_role_counts(demo, helper, temp_user):
    name = "role-" + temp_user
    assert demo.admin("roles", {"name": name})[0] == 201
    try:
        assert demo.admin(f"roles/{name}/composites", admin_roles(demo, "manage-realm"))[0] == 204
        role = demo.admin(f"roles/{name}")[1]
        assert demo.admin(f"users/{id_of(demo, temp_user)}/role-mappings/realm", [role])[0] == 204
        assert_untouchable(demo, helper, temp_user)
    finally:
        change(demo, "DELETE", f"roles/{name}")


# ---- Admins without the needed rights --------------------------------------------

@pytest.mark.parametrize("rights", [
    ["view-users"], ["view-clients"], ["query-users", "query-clients"],
    ["manage-clients"], ["manage-users"], ["view-realm"]], ids="+".join)
def test_some_of_the_rights_are_not_enough(demo, temp_user, rights):
    give(demo, temp_user, *rights)
    token = page_token(demo, temp_user)
    demo.sign_in("ben", "orders")
    assert demo.call("data", token)[0] == 403
    assert demo.call("disconnect", token, {"user": id_of(demo, "ben")})[0] == 403


def test_rights_removed_after_sign_in_are_gone_at_once(demo, helper, temp_user):
    token = page_token(demo, helper)
    tokens = demo.sign_in(temp_user, "orders")
    change(demo, "DELETE", f"users/{id_of(demo, helper)}/role-mappings/clients/{admin_client(demo)}",
           admin_roles(demo, *HELPER_RIGHTS))
    assert demo.call("disconnect", token, {"user": id_of(demo, temp_user)})[0] == 403
    assert demo.is_active(tokens)


def test_a_disabled_admin_is_refused(demo, helper):
    token = page_token(demo, helper)
    change(demo, "PUT", f"users/{id_of(demo, helper)}", {"enabled": False})
    assert demo.call("data", token)[0] == 401


def test_a_signed_out_admin_is_refused(demo, helper):
    token = page_token(demo, helper)
    change(demo, "POST", f"users/{id_of(demo, helper)}/logout")
    assert demo.call("data", token)[0] == 401


# ---- Wrong tokens and requests ------------------------------------------------------

def test_only_a_real_access_token_of_this_realm_counts(demo):
    tokens = demo.sign_in("boss", "live-access")
    forged = tokens["access_token"][:-6] + "AAAAAA"
    for token in (tokens["id_token"], tokens["refresh_token"], forged, demo.admin_token()):
        assert demo.call("data", token)[0] == 401


def test_a_person_of_another_realm_is_not_found(demo, boss):
    admin = http(f"{BASE}/admin/realms/master/users?username=admin", token=demo.admin_token())[1][0]["id"]
    assert demo.call("block", boss, {"user": admin})[0] == 404


def test_a_form_on_another_website_cannot_block_anyone(demo, temp_user):
    body = json.dumps({"user": id_of(demo, temp_user)}).encode()
    for content_type in ("text/plain", "application/x-www-form-urlencoded"):
        request = urllib.request.Request(f"{REALM_URL}/live-access/block", body, {"Content-Type": content_type})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request)
        refused.value.close()
        assert refused.value.code in (401, 415)
    assert demo.sign_in(temp_user, "orders") is not None


def test_a_wrong_content_type_is_refused_even_with_a_valid_token(demo, boss, temp_user):
    body = json.dumps({"user": id_of(demo, temp_user)}).encode()
    for content_type in ("text/plain", "application/x-www-form-urlencoded"):
        request = urllib.request.Request(f"{REALM_URL}/live-access/block", body,
                                         {"Content-Type": content_type, "Authorization": "Bearer " + boss})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request)
        refused.value.close()
        assert refused.value.code == 415
    assert demo.sign_in(temp_user, "orders") is not None


def test_a_misspelt_app_does_not_end_everything(demo, boss, temp_user):
    tokens = demo.sign_in(temp_user, "orders")
    assert demo.call("disconnect", boss, {"user": id_of(demo, temp_user), "clientId": "wiki"})[0] == 400
    assert demo.is_active(tokens)


def test_the_page_cannot_get_permanent_access(demo):
    assert demo.sign_in("boss", "live-access", scope="openid offline_access") is None


# ---- Fine-grained admin permissions ---------------------------------------------------

@pytest.fixture
def limited(demo, temp_user):
    """An admin who may see and manage everyone except temp_user, and see every app except wiki."""
    change(demo, "PUT", "", {"adminPermissionsEnabled": True})
    name = demo.new_user()
    server = f"clients/{demo.admin('clients?clientId=admin-permissions')[1][0]['id']}/authz/resource-server"
    made = []

    def make(kind, body):
        status, answer = demo.admin(f"{server}/{kind}", body)
        assert status == 201
        made.append(f"{server}/{kind}/{answer['id']}")
        return answer["id"]

    yes = make("policy/user", {"name": "yes", "users": [id_of(demo, name)]})
    no = make("policy/user", {"name": "no", "users": [id_of(demo, name)], "logic": "NEGATIVE"})
    wiki = demo.admin("clients?clientId=wiki")[1][0]["id"]
    both = ["view", "manage"]
    make("permission/scope", {"name": "people", "resourceType": "Users", "scopes": both, "policies": [yes]})
    make("permission/scope", {"name": "not this one", "resourceType": "Users", "resources": [id_of(demo, temp_user)],
                              "scopes": both, "policies": [no]})
    make("permission/scope", {"name": "apps", "resourceType": "Clients", "scopes": ["view"], "policies": [yes]})
    make("permission/scope", {"name": "not wiki", "resourceType": "Clients", "resources": [wiki],
                              "scopes": ["view"], "policies": [no]})
    yield name
    for path in reversed(made):
        change(demo, "DELETE", path)
    demo.delete_user(id_of(demo, name))
    change(demo, "PUT", "", {"adminPermissionsEnabled": False})


def test_denied_people_and_apps_are_hidden_and_out_of_reach(demo, limited, temp_user):
    hidden = demo.sign_in(temp_user, "orders")
    seen = demo.sign_in("ben", "orders")
    wiki_tokens = demo.sign_in("ben", "wiki")
    wiki = demo.admin("clients?clientId=wiki")[1][0]["id"]
    token = page_token(demo, limited)

    for path in ("data", f"data?search={temp_user}", "data?search=ben"):
        status, data = demo.call(path, token)
        assert status == 200
        assert temp_user not in [p["name"] for p in data["people"]]
        assert id_of(demo, temp_user) not in [link["user"] for link in data["links"]]
        assert wiki not in [link["client"] for link in data["links"]]
    assert ("ben", "orders") in demo.overview(token)[1]

    for path in ("disconnect", "block"):
        assert demo.call(path, token, {"user": id_of(demo, temp_user)})[0] == 403
    assert demo.call("disconnect", token, {"user": id_of(demo, "ben"), "client": wiki})[0] == 403
    assert all(demo.is_active(t) for t in (hidden, seen, wiki_tokens))


# ---- Record of actions ------------------------------------------------------------------

def test_the_event_names_the_app_even_without_details(demo, boss, temp_user):
    user = id_of(demo, temp_user)
    orders = demo.admin("clients?clientId=orders")[1][0]["id"]
    change(demo, "PUT", "", {"adminEventsDetailsEnabled": False})
    try:
        for path, body, app in (("disconnect", {"client": orders}, orders), ("disconnect", {}, "all"), ("block", {}, "all")):
            demo.sign_in(temp_user, "orders")
            assert demo.call(path, boss, {"user": user, **body})[0] == 200
            events = demo.admin("admin-events?operationTypes=ACTION&max=50")[1]
            event = next(e for e in events if e["resourcePath"] == f"users/{user}/{path}")
            assert "representation" not in event
            assert event["details"]["client"] == app
    finally:
        change(demo, "PUT", "", {"adminEventsDetailsEnabled": True})
