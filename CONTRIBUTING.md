# Contributing

Small, clear changes are welcome. Open an issue first for anything bigger than a fix.

- Keep it small: no new runtime dependencies, no build step for the page, no external requests.
- Every behaviour change needs a test in `tests/`. The tests run against a real Keycloak.
- Keep every permission check. A refused case needs a test.
- Names plain, functions short, comments only for why.
- Run `mvn package` and `KEYCLOAK_HOME=... pytest tests` before you open a pull request.
- Commit messages: short, imperative ("Add X", "Fix Y").

New Keycloak versions are supported when CI tests them.

## Pull requests

Work on a branch and open a pull request. `test`, `secrets` and `workflows` must be green before merging. Once per clone, run `git config core.hooksPath .githooks`, which blocks accidental pushes to `main`.

GitHub enforces this only on a paid plan while the repository is private. Once it is public or upgraded, switch it on once:

```sh
gh api -X POST repos/marendtz/live-access-for-keycloak/rulesets --input .github/rulesets/main.json
gh api -X POST repos/marendtz/live-access-for-keycloak/rulesets --input .github/rulesets/tags.json
```
