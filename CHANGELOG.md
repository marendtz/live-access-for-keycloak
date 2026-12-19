# Changelog

## 0.1.0

First release.

- Page at `/realms/{realm}/live-access`: who is signed in to which app, with their app roles and where each comes from.
- Disconnect one person from one app, sign a person out everywhere, or block them. Permanent (offline) access is included.
- Shows whether the app is told through a back-channel logout address.
- Actions are written to the admin events.
- Demo realm and `docker compose` setup, tested against Keycloak 26.8.2.
