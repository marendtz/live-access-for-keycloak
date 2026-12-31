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

kcadm() {
  "$keycloak/bin/kcadm.sh" "$@"
}

role() {
  kcadm get-roles -r "$realm" --cclientid realm-management --rolename "$1"
}

admin=$(kcadm get clients -r "$realm" -q clientId=realm-management --fields id --format csv --noquotes)
view_users=$(role view-users)
view_clients=$(role view-clients)
manage_users=$(role manage-users)

client=$(kcadm create clients -r "$realm" -i \
  -s clientId=live-access \
  -s enabled=true \
  -s publicClient=true \
  -s standardFlowEnabled=true \
  -s directAccessGrantsEnabled=false \
  -s fullScopeAllowed=false \
  -s 'optionalClientScopes=[]' \
  -s "redirectUris=[\"$base/realms/$realm/live-access\"]" \
  -s 'attributes={"pkce.code.challenge.method":"S256"}')

# The page's token carries only the rights the page uses, even for an admin who has more.
kcadm create "clients/$client/scope-mappings/clients/$admin" -r "$realm" \
  -b "[$view_users,$view_clients,$manage_users]"

echo "Open $base/realms/$realm/live-access"
