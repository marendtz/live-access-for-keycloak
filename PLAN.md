# Plan: live-access-for-keycloak

Goal: a small, honest open source project. One job: see who is signed in to which app in Keycloak, and end that access.

## Decisions
- Name: live-access-for-keycloak ("for Keycloak", because Keycloak is someone else's name). Not official, say so once.
- License: Apache-2.0, the same as Keycloak.
- Java 17 bytecode, built with Maven (standard for Keycloak plugins). All Keycloak dependencies "provided". No other runtime dependencies.
- Web page: plain HTML, CSS, JS. No framework, no build step, no external requests.
- Tests run against a real Keycloak, not mocks. The same demo realm serves tests and "try it".
- Supported: the one Keycloak version we test (26.8.2). Add others only when CI tests them.

## Files, and nothing else
    README.md  LICENSE  SECURITY.md  CONTRIBUTING.md  CHANGELOG.md  .gitignore  .editorconfig
    pom.xml  compose.yaml  setup.sh
    src/main/java/io/github/liveaccess/   LiveAccessFactory, LiveAccessResource (HTTP and permissions), Access (read and end sessions)
    src/main/resources/                   META-INF/services/..., META-INF/beans.xml, web/index.html, web/app.js, web/style.css
    demo/realm.json                       made-up realm "demo", for tests and compose
    guard/guard.py                        the door check for APIs
    tests/                                test_api.py, test_guard.py, test_ui.py, conftest.py, requirements.txt
    docs/screenshot.png
    .github/workflows/ci.yml  release.yml   .github/dependabot.yml

## Left out on purpose
Code of conduct, issue templates, badges, website, Docker image, Helm chart, settings page, realm roles, "who would be allowed". Add when someone needs them.

## Quality bar
1. Every claim in the README is covered by a test or marked as a limit.
2. Read and end permissions come from Keycloak's own admin rights. Each refused case has a test.
3. GitHub Actions pinned to commit hashes, minimal permissions.
4. Functions small, names plain, comments only for "why".
5. No secrets except clearly fake ones in demo/.

## Release steps (owner)
Push, wait for green CI, turn on private vulnerability reporting, tag v0.1.0, then post it.
