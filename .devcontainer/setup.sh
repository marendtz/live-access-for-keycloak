#!/bin/sh
# Runs once when the dev container is created. Same versions and checksum as .github/workflows/ci.yml.
set -eu

KEYCLOAK_VERSION=26.8.3
KEYCLOAK_SHA256=288125e5bcb833cd4fee47deeee4a01ede0d5100d2a024cd50f0955df077b726

# The base image lists Yarn's apt repository, whose signing key has expired. Nothing here needs Yarn,
# and apt refuses to run while it is listed (playwright --with-deps uses apt).
sudo rm -f /etc/apt/sources.list.d/yarn.list

pip install -r tests/requirements.txt
# Playwright's download server often drops connections: try three times.
for attempt in 1 2 3; do
  python -m playwright install --with-deps chromium && break
  [ "$attempt" = 3 ] && exit 1
  sleep 10
done

if [ ! -d "$KEYCLOAK_HOME" ]; then
  zip=$(mktemp)
  curl -fsSL -o "$zip" "https://github.com/keycloak/keycloak/releases/download/${KEYCLOAK_VERSION}/keycloak-${KEYCLOAK_VERSION}.zip"
  echo "${KEYCLOAK_SHA256}  $zip" | sha256sum --check
  unzip -q "$zip" -d "$(dirname "$KEYCLOAK_HOME")"
  mv "$(dirname "$KEYCLOAK_HOME")/keycloak-${KEYCLOAK_VERSION}" "$KEYCLOAK_HOME"
  rm "$zip"
fi
