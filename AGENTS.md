# Notes for coding agents

`README.md` and `CONTRIBUTING.md` are the rules of this project. Read them first. This file only adds how to work here.

## Setup

Work in the dev container (`.devcontainer/`). It has JDK 21, Maven, Python 3.13, Chromium and a throwaway Keycloak 26.8.2 in `$KEYCLOAK_HOME`. A change under `.devcontainer/` needs a rebuild of the container: say so, do not claim it is active.

## Done means checked

```sh
mvn -B -ntp package
python -m pytest tests   # starts Keycloak on port 8080
```

Show the output. "Looks done" is not a check.

## Rules

- Keep it small: no new features and no new dependencies unless asked.
- Fix the cause, not the check. Never weaken, skip or delete a test to get green.
- Keep every permission check. A refused case needs a test.
- The Keycloak version is in `pom.xml`, `.github/workflows/ci.yml` and `.devcontainer/setup.sh`. Change them together.
- Do not push tags, create releases or change the repository's visibility unless asked. A `v*` tag starts the release workflow.
- Reusing code from elsewhere: check first that its license fits Apache-2.0 (GPL does not), keep its copyright notice and name the source in the file and the commit. Ideas and patterns need no credit, copied code does.
