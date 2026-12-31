# Live Access for Keycloak

[![CI](https://github.com/marendtz/live-access-for-keycloak/actions/workflows/ci.yml/badge.svg)](https://github.com/marendtz/live-access-for-keycloak/actions/workflows/ci.yml)

**See who is logged in to which app in Keycloak, and log a user out of a single application.**

Live Access is a Keycloak extension (plugin) for admins. It shows active user sessions on one page, by person and by app, including offline sessions. You can end one person's access to one app while their other apps keep working, sign them out everywhere, or block them.

It is a community project, not made or endorsed by the Keycloak project. Keycloak™ is a trademark of The Linux Foundation.

https://github.com/user-attachments/assets/953798f1-9db3-4bea-b19e-1ae0f8e8857e

*One minute: a stolen laptop, the map of who is signed in where, one click to disconnect, and the app refusing the old token at once (with [backchannel-logout](https://github.com/marendtz/backchannel-logout)).*

## Try it

```sh
mvn package         # builds the plugin jar, needs JDK 21 and Maven
docker compose up
# open http://localhost:8080/realms/demo/live-access and sign in as boss / demo-password
```

The demo realm has made-up people (anna, ben, boss, viewer, password `demo-password`) and the apps orders, payroll and wiki. Sign people in with the password grant, for example:
`curl -d grant_type=password -d client_id=orders -d username=anna -d password=demo-password http://localhost:8080/realms/demo/protocol/openid-connect/token`.
Only the demo realm lets the page's client use that grant (the tests need it). `setup.sh` leaves it off.

## What Keycloak already does

Keycloak can end all sessions of one person (Users, the person, Sessions, "Logout all sessions") or of everyone (Sessions, "Sign out all active sessions"). If that is all you need, you do not need this plugin. It adds:

- one map of people, apps and where their rights come from
- ending one person's access to one app while the rest keeps working
- permanent (offline) access in the same view. In Keycloak 26.8, "Logout all sessions" of a person makes their offline tokens unusable but leaves the offline sessions listed, here and on the realm's Sessions page, until you disconnect or revoke them.

Disconnecting does not take rights away. To keep a person out of an app, remove their rights or group first, then disconnect.

## Install

The plugin is one jar that runs inside Keycloak. There is no second server and no database. Get `live-access-for-keycloak.jar` and `setup.sh` from the [latest release](https://github.com/marendtz/live-access-for-keycloak/releases/latest).

| Live Access | Keycloak |
| --- | --- |
| 0.1 | 26.8 (tested with 26.8.3) |

**1. Add the jar.** Try it on a copy of your setup first.

On a server, run this as the user that runs Keycloak, then restart Keycloak:

```sh
cp live-access-for-keycloak.jar /opt/keycloak/providers/
/opt/keycloak/bin/kc.sh build
```

With containers, put the jar into your own image. For Kubernetes, use that image in your deployment or in the Keycloak operator's `spec.image`:

```dockerfile
FROM quay.io/keycloak/keycloak:26.8.3 AS builder
# Set your own build options here, for example: ENV KC_DB=postgres
COPY --chown=keycloak:keycloak --chmod=644 live-access-for-keycloak.jar /opt/keycloak/providers/
RUN /opt/keycloak/bin/kc.sh build

FROM quay.io/keycloak/keycloak:26.8.3
COPY --from=builder /opt/keycloak/ /opt/keycloak/
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
```

**2. Add the page's sign-in**, once per realm. This creates the client `live-access` (public, PKCE, no password grant). Its tokens carry only the three roles the page uses, and it cannot get offline access. If Keycloak runs in a container, run it from any computer with the Keycloak download unpacked and use that folder instead of `/opt/keycloak`:

```sh
/opt/keycloak/bin/kcadm.sh config credentials --server https://login.example.com --realm master --user admin
sh setup.sh /opt/keycloak REALM https://login.example.com
```

**3. Open** `https://login.example.com/realms/REALM/live-access`. If a proxy in front of Keycloak limits paths, allow this one, best for your internal network only.

To update, replace the jar and build again. If you ran `setup.sh` from 0.1.1 or older, delete the client `live-access` and run the new `setup.sh`, so that the page gets the smaller set of rights. Nobody but signed-in admins of this page notices. To remove it, delete the jar, build again and delete the client `live-access`. Nobody loses access by that, only the page is gone.

To check that a jar was built by this project: `gh attestation verify live-access-for-keycloak.jar --repo marendtz/live-access-for-keycloak`

### Who can use the page

Anyone who can reach the address can open the sign-in, but only admins with these `realm-management` roles get any data. Sign in as a user of that realm.

| Roles | See the map | Disconnect or block |
| --- | --- | --- |
| none | no | no |
| `view-users` and `view-clients` | yes | no |
| the same, plus `manage-users` | yes | yes |
| `realm-admin` | yes | yes |

Assign them in the admin console: Users, choose the person, Role mapping, Assign role, Client roles.

- Nobody can disconnect or block a person who has more `realm-management` rights than they have.
- Give `manage-users` to few people. It also lets them change users in Keycloak itself, for example reset passwords. Use two-factor login for them.
- To keep a history of who did what: Realm settings, Events, Admin events settings, switch on "Save events". Each event names the person and the app. Refused attempts are in Keycloak's server log.
- Only tokens issued to the client `live-access` are accepted.

## Set up your apps

Without more setup, Disconnect ends the Keycloak side only. The app's own session (its cookie) ends right away only if the app has a back-channel logout address. Then Keycloak sends it a signed logout message with the person's `sub` and the session's `sid`.

In the admin console (26.8): Clients, choose the app, Settings, Logout settings. Fill in "Backchannel logout URL", switch on "Backchannel logout session required", then Save. The same with kcadm:

```sh
kcadm.sh update clients/CLIENT_UUID -r REALM \
  -s 'attributes."backchannel.logout.url"=https://app.example.com/backchannel-logout' \
  -s 'attributes."backchannel.logout.session.required"=true'
```

Keycloak must be able to reach that address. The page shows per connection whether the app gets a logout message. If the app does not answer, Disconnect still works. When messages take longer than about 20 seconds in total, the remaining sessions end without one, and the page says so.

What the app must do when it receives a POST with a `logout_token`:

1. Verify the signature, the issuer, the audience (its own client id) and the logout event.
2. Reject a token that has a `nonce`.
3. End all of its own sessions with that `sid`, or with that `sub` when there is no `sid`.

For Python apps (FastAPI, Starlette, FastMCP), [backchannel-logout](https://github.com/marendtz/backchannel-logout) does this, and also refuses tokens that are already out there. Spring Security (`oidcLogout` with `backChannel`) and Quarkus (`quarkus.oidc.logout.backchannel.path`) have it built in.

| What ends at once | Needs |
| --- | --- |
| Refreshing: the app needs a new sign-in to get more tokens | nothing |
| The app's own session (cookie) | back-channel logout address |
| A token that is already out there | the API asks Keycloak (introspection), or keeps a list of ended sessions |

## What the buttons do

- **Disconnect** ends one person's access to one app, including permanent (offline) access. Their other apps stay on. They can sign in again, and while they are still signed in to Keycloak, even without a password. Use Block to keep someone out.
- **Sign out everywhere** does the same for all apps.
- **Block this person** signs out and disables the user. Undo it by enabling the user in the admin console. You cannot block yourself.

Each action is written to Keycloak's admin events, if those are switched on. Dashed lines on the map are permanent (offline) access.

## Stopping a token that is already out there

An access token cannot be called back. An API that only checks the signature keeps accepting it until it expires, one hour in the demo realm. An API that asks Keycloak (token introspection, RFC 7662) refuses it right away. A short cache of a few seconds keeps this fast, and the cache time is the longest delay.

Introspection needs a confidential client, such as `api` in the demo realm. Check the audience too: an active token for another app must still be refused. A short access token lifetime is the simple alternative. The tests show all of this against a real Keycloak.

Libraries (as checked in these versions):

| Library | How |
| --- | --- |
| FastMCP 4.2 | `IntrospectionTokenVerifier`, `cache_ttl_seconds` |
| fastapi-keycloak-middleware 2.0 | `use_introspection_endpoint=True` |
| python-keycloak 7.1 | `introspect(token)`, add your own cache |
| Authlib 1.9 | `IntrospectTokenValidator`, you write the request, add your own cache |
| Spring Security | `opaqueToken` support, also accepts JWTs, add your own cache |
| PyJWT, python-jose, joserfc | signature only, no introspection |

## Known limits

- Only Keycloak 26.8.3 is tested.
- Tested with a handful of made-up users on one server, not with large realms or clusters. It reads at most 5000 normal and 5000 offline sessions every 10 seconds while the page is visible, and says when it cuts.
- It shows sign-ins, not everyone who would be allowed to sign in.
- "More `realm-management` rights" counts roles only. Rights given through fine-grained admin permissions do not count, and in the master realm neither do rights over other realms. Use the page in your app realms, not in master.
- When it cuts, search asks Keycloak for up to 20 matching people, so everyone can still be found by username.
- People and apps that fine-grained admin permissions deny to an admin are not shown to them.
- Rights shown are app (client) roles. Realm roles are not shown.
- Keycloak replaces the Content-Security-Policy header of the page itself, so the page sets its own policy in a meta tag. The script and style files carry the header.
- The page says that a logout message was sent, not that the app acted on it. Keycloak logs a warning if the app does not answer.
- Needs a security review before real use. See `SECURITY.md`.

## Questions and bugs

Open an issue, with your Keycloak version and what you expected. For security problems, see `SECURITY.md`.

## Development

Needs JDK 21, Maven, Python 3.13 and an unpacked Keycloak 26.8.3 that you can throw away: the tests put the jar and the demo realm into it and delete its H2 database.

The dev container in `.devcontainer/` (VS Code, JetBrains, Codespaces) sets all of this up, with `KEYCLOAK_HOME` already set. Run the `docker compose` demo on your own computer.

```sh
mvn package
pip install -r tests/requirements.txt && playwright install chromium
KEYCLOAK_HOME=/path/to/keycloak pytest tests
```

The tests start Keycloak on port 8080 and stop it at the end. Set `LIVE_ACCESS_JAR` to test another jar. See `CONTRIBUTING.md`. Apache-2.0, see `LICENSE`.

Copyright 2026 Maren Dietzel. Built with the help of Claude (Anthropic). I review and test the changes and am responsible for this project.
