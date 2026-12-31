# Changelog

## Unreleased

- Disconnect and Block now hold even if an app accepts the logout message and never answers. Before, many sessions at such an app could make the whole action fail.
- Search finds people who are missing from the map because the realm has too many sessions.
- People and apps that fine-grained admin permissions deny to an admin are no longer shown to them.
- `setup.sh` gives the page only the rights it needs. To get this on an existing realm, delete the client `live-access` and run it again.
- Admin events name the app even when event details are off. Refused attempts are written to the server log.
- New "Sign out" button. The page refuses to run inside another page.

## 0.1.1 (2026-12-29)

No change to how the plugin works. No need to update from 0.1.0.

- More tests that try to get past the admin checks: inherited rights, partial rights, removed or disabled admins, wrong tokens.
- Clearer introduction in the README.

## 0.1.0 (2026-12-22)

First release.

- Page at `/realms/{realm}/live-access`: who is signed in to which app, with their app roles and where each comes from.
- Disconnect one person from one app, sign a person out everywhere, or block them. Permanent (offline) access is included, and its apps are told too.
- Shows whether the app is told through a back-channel logout address.
- Actions are written to the admin events.
- Install guide for servers, containers and Kubernetes, and how to remove the plugin.
- Releases carry a signed proof of which source and build made the jar.
- Demo realm and `docker compose` setup, tested against Keycloak 26.8.3.
- Dev container for contributors, with the same versions as CI.
