#!/usr/bin/env bash
# Build the Go scenarios in a container and push them as OCI artifacts to the local registry.
# Usage: infra/scenarios/push.sh [tag]
#   env: NEXUS_GOPROXY, NEXUS_GOSUMDB (win over GOPROXY, GOSUMDB), GO_NETRC (netrc file for the Nexus login), ORAS_BIN
set -euo pipefail

TAG="${1:-v1}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$SRC/bin/.cache"

# No company proxy here: modules come from Nexus or the official proxy. Only set values are forwarded;
# GOTOOLCHAIN=local stops Go from downloading a toolchain.
GO_ARGS=()
GOPROXY="${NEXUS_GOPROXY:-${GOPROXY:-}}"
GOSUMDB="${NEXUS_GOSUMDB:-${GOSUMDB:-}}"
[ -z "$GOPROXY" ] || GO_ARGS+=(-e "GOPROXY=$GOPROXY")
[ -z "$GOSUMDB" ] || GO_ARGS+=(-e "GOSUMDB=$GOSUMDB")
# the login reaches Go only through netrc, never in GOPROXY/GOSUMDB
[ ! -s "${GO_NETRC:-}" ] || GO_ARGS+=(-v "$GO_NETRC:/run/secrets/go_netrc:ro" -e NETRC=/run/secrets/go_netrc)

for name in single multi; do
  docker run --rm -u "$(id -u):$(id -g)" -v "$SRC:/src" -w /src \
    -e HOME=/src/bin/.cache -e GOCACHE=/src/bin/.cache/gocache -e GOMODCACHE=/src/bin/.cache/gomod \
    -e CGO_ENABLED=0 -e GOTOOLCHAIN=local "${GO_ARGS[@]}" \
    golang:1.27-alpine go build -o "bin/$name/main" "./$name"

  cat > "$SRC/bin/$name/Pulumi.yaml" <<YAML
name: $name
runtime:
  name: go
  options:
    binary: ./main
YAML

  (cd "$SRC/bin/$name" && "${ORAS_BIN:-oras}" \
    push --plain-http "localhost:5000/challsmith/scenarios/$name:$TAG" \
    --artifact-type application/vnd.ctfer-io.scenario \
    main:application/vnd.ctfer-io.file Pulumi.yaml:application/vnd.ctfer-io.file)
done
