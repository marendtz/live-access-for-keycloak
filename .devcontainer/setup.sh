#!/bin/sh
# Runs once when the dev container is created. Same versions and checksum as .github/workflows/ci.yml.
set -eu

KEYCLOAK_VERSION=26.8.2
KEYCLOAK_SHA256=321ffee62ec28fab18fe885d8cd62cc814edce72a35cd062dc81b504c1a406b3

# The base image lists Yarn's apt repository, whose signing key has expired. Nothing here needs Yarn,
# and apt refuses to run while it is listed (playwright --with-deps uses apt).
sudo rm -f /etc/apt/sources.list.d/yarn.list

pip install -r tests/requirements.txt
python -m playwright install --with-deps chromium

if [ ! -d "$KEYCLOAK_HOME" ]; then
  zip=$(mktemp)
  curl -fsSL -o "$zip" "https://github.com/keycloak/keycloak/releases/download/${KEYCLOAK_VERSION}/keycloak-${KEYCLOAK_VERSION}.zip"
  echo "${KEYCLOAK_SHA256}  $zip" | sha256sum --check
  unzip -q "$zip" -d "$(dirname "$KEYCLOAK_HOME")"
  mv "$(dirname "$KEYCLOAK_HOME")/keycloak-${KEYCLOAK_VERSION}" "$KEYCLOAK_HOME"
  rm "$zip"
fi
