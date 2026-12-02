#!/bin/sh
# Build and push the example challenges, then run the e2e tests against the installed stack.
# Run on the challsmith host as a docker-group user (aps).
set -eu
repo=$(cd "$(dirname "$0")/../.." && pwd)
envfile=${CHALLSMITH_ENV:-/opt/challsmith/challsmith.env}
reg=localhost:5000/challsmith/examples

build() { docker build -q -t "$reg/$1:test" "$repo/tests/e2e/fixtures/$2" && docker push -q "$reg/$1:test"; }
build hello-php hello-php
build hello-multi-web hello-multi/web
build hello-multi-app hello-multi/app

CTFD_ADMIN_NAME=$(sed -n 's/^CTFD_ADMIN_NAME=//p' "$envfile")
CTFD_ADMIN_PASSWORD=$(sed -n 's/^CTFD_ADMIN_PASSWORD=//p' "$envfile")
WEB_ADMIN_USER=$(sed -n 's/^WEB_ADMIN_USER=//p' "$envfile")
WEB_ADMIN_PASSWORD=$(sed -n 's/^WEB_ADMIN_PASSWORD=//p' "$envfile")
export CTFD_ADMIN_NAME CTFD_ADMIN_PASSWORD WEB_ADMIN_USER WEB_ADMIN_PASSWORD

# Same pip_conf secret as a publish: empty unless NEXUS_PYPI_URL is set (env or challsmith.env); credentials only from $NEXUS_CREDENTIALS
sec=$(mktemp -d)
trap 'rm -rf "$sec"' EXIT
trap 'exit 1' INT TERM
NEXUS_PYPI_URL=${NEXUS_PYPI_URL:-$(sed -n 's/^NEXUS_PYPI_URL=//p' "$envfile")} \
  python3 "$repo/backend/app/utils/nexus_util.py" "$sec" ${NEXUS_CREDENTIALS:+"$NEXUS_CREDENTIALS"}
pytests() {
  docker run --rm --network host -v "$sec/pip_conf:/run/secrets/pip_conf:ro" -e PIP_CONFIG_FILE=/run/secrets/pip_conf -e CTFD_ADMIN_NAME -e CTFD_ADMIN_PASSWORD -e WEB_ADMIN_USER -e WEB_ADMIN_PASSWORD \
    -e PIP_DISABLE_PIP_VERSION_CHECK=1 -v "$repo/tests/e2e:/t" -w /t python:3.15-alpine \
    sh -c "pip install -q --root-user-action=ignore -r requirements.txt && pytest -v -p no:cacheprovider $*"
}
# The cleanup test deletes every non-admin user and all web sessions, so it runs last, in its own pytest.
# It and the leftover checks run even when other tests failed, so a failed run does not leave instances behind.
status=0
pytests --ignore=test_cleanup.py "$@" || status=1
pytests test_cleanup.py || status=1
leftover=0
if [ -n "$(docker ps -a --filter name='^challenge-' -q)" ]; then
  echo "challenge-* containers left after cleanup:" >&2
  docker ps -a --filter name='^challenge-' >&2
  leftover=1
fi
if [ -n "$(docker volume ls -q --filter name='^challenge-')" ]; then
  echo "challenge-* volumes left after cleanup:" >&2
  docker volume ls --filter name='^challenge-' >&2
  leftover=1
fi
if [ "$leftover" -eq 0 ]; then
  echo "no challenge-* containers or volumes left"
else
  status=1
fi
exit "$status"
