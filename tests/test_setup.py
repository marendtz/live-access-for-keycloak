"""setup.sh against a real Keycloak: the client it makes can do no more than the page needs."""
import os
import subprocess

from conftest import ADMIN, BASE, ROOT, http


def test_setup_makes_a_client_with_only_the_needed_rights(demo, tmp_path):
    home = os.environ["KEYCLOAK_HOME"]
    environment = dict(os.environ, KC_OPTS=f"-Duser.home={tmp_path}")  # keeps kcadm's sign-in out of the real home
    assert http(f"{BASE}/admin/realms", body={"realm": "fresh", "enabled": True}, token=demo.admin_token())[0] == 201
    try:
        subprocess.run([f"{home}/bin/kcadm.sh", "config", "credentials", "--server", BASE, "--realm", "master",
                        "--user", ADMIN[0], "--password", ADMIN[1]], env=environment, check=True)
        subprocess.run(["sh", str(ROOT / "setup.sh"), home, "fresh", BASE], env=environment, check=True)

        def admin(path):
            return http(f"{BASE}/admin/realms/fresh/{path}", token=demo.admin_token())[1]

        client = admin("clients?clientId=live-access")[0]
        assert client["publicClient"] and client["standardFlowEnabled"]
        assert not client["directAccessGrantsEnabled"] and not client["implicitFlowEnabled"]
        assert client["fullScopeAllowed"] is False
        assert client["optionalClientScopes"] == []
        assert client["redirectUris"] == [f"{BASE}/realms/fresh/live-access"]
        assert client["attributes"]["pkce.code.challenge.method"] == "S256"
        scope = admin(f"clients/{client['id']}/scope-mappings")["clientMappings"]
        assert list(scope) == ["realm-management"]
        assert {r["name"] for r in scope["realm-management"]["mappings"]} == {"view-users", "view-clients", "manage-users"}
    finally:
        demo.delete_realm("fresh")
