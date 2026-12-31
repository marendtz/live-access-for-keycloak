# Changelog

## Unreleased

No change to how the plugin works.

- Built and tested against Keycloak 26.8.4, a security release. Update your Keycloak: the install guide and the demo now use this version.
- README: Keycloak 26.8.4 itself now ends offline sessions with "Logout all sessions". 26.8.3 left them listed.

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
