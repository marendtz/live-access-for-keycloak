# Contributing

Small, clear changes are welcome. Open an issue first for anything bigger than a fix.

- Keep it small: no new runtime dependencies, no build step for the page, no external requests.
- Every behaviour change needs a test in `tests/`. The tests run against a real Keycloak.
- Keep every permission check. A refused case needs a test.
- Names plain, functions short, comments only for why.
- Run `mvn package` and `KEYCLOAK_HOME=... pytest tests` before you open a pull request.
- Commit messages: short, imperative ("Add X", "Fix Y").

New Keycloak versions are supported when CI tests them.
