#!/bin/sh
# Adds the sign-in for the page to one realm. Sign in with kcadm.sh first.
# Usage: ./setup.sh /path/to/keycloak REALM https://login.example.com
set -e

if [ "$#" -ne 3 ]; then
  echo "Usage: $0 /path/to/keycloak REALM https://login.example.com" >&2
  exit 1
fi

keycloak=$1
realm=$2
base=$3

"$keycloak/bin/kcadm.sh" create clients -r "$realm" \
  -s clientId=live-access \
  -s enabled=true \
  -s publicClient=true \
  -s standardFlowEnabled=true \
  -s directAccessGrantsEnabled=false \
  -s "redirectUris=[\"$base/realms/$realm/live-access\"]" \
  -s 'attributes={"pkce.code.challenge.method":"S256"}'

echo "Open $base/realms/$realm/live-access"
