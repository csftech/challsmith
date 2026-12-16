#!/bin/sh
# Tests the Alpine helpers of infra/install/alpine.sh on temp files: the community repository and the challsmith block
# of Docker's OpenRC settings. No root and no network needed.
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
failed=0

. "$repo/infra/install/lib.sh"
. "$repo/infra/install/alpine.sh"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    printf '%s\n' "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

same_bytes() { # prints whether files $1 and $2 are equal
  if cmp -s "$1" "$2"; then echo same; else echo different; fi
}

# --- the words of the messages

check "no sudo in the words of the messages on Alpine" "" \
  "$(printf '%s\n' "$ROOT_HINT" "$SUDO_HINT" "$DOCKER_START_HINT" "$SERVICES_TEXT" "$COMPOSE_USER_HINT" | grep -i sudo)"

# --- enable_community

repos="$work/repositories"
main=http://mirror.example.test/alpine/v3.25/main
community=http://mirror.example.test/alpine/v3.25/community

# as Alpine's installer leaves the file
printf '%s\n' '#/media/cdrom/apks' "$main" "#$community" > "$repos"
enable_community "$repos"
check "enable_community: the commented community line is enabled, the other lines stay" "#/media/cdrom/apks
$main
$community" "$(cat "$repos")"

cp "$repos" "$work/enabled"
enable_community "$repos"
check "enable_community: with community enabled the file stays byte for byte" same \
  "$(same_bytes "$work/enabled" "$repos")"

printf '%s\n' '#/media/cdrom/apks' "$main" > "$repos"
enable_community "$repos"
check "enable_community: without a community line, one is added for the main line's mirror and version" \
  "#/media/cdrom/apks
$main
$community" "$(cat "$repos")"

printf '%s\n' "$main" '#http://mirror.example.test/alpine/edge/community' > "$repos"
enable_community "$repos"
check "enable_community: the community line of another version stays commented" "$main
#http://mirror.example.test/alpine/edge/community
$community" "$(cat "$repos")"

printf '%s\n' '/media/cdrom/apks' > "$repos"
cp "$repos" "$work/cdrom"
enable_community "$repos" 2>/dev/null
code=$?
check "enable_community without a main line: exit code" 1 "$code"
check "enable_community without a main line: the file stays" same "$(same_bytes "$work/cdrom" "$repos")"

# --- write_docker_confd and remove_docker_confd

confd="$work/docker"
printf '%s\n' '# /etc/conf.d/docker: config file for /etc/init.d/docker' '' 'DOCKER_OPTS=""' > "$confd"
cp "$confd" "$work/docker.before"
before="$(cat "$confd")"

proxy_values() { # prints the three proxy variables that a process started with the settings file gets
  (
    unset HTTP_PROXY HTTPS_PROXY NO_PROXY
    . "$confd"
    sh -c 'printf "%s\n" "${HTTP_PROXY-unset}" "${HTTPS_PROXY-unset}" "${NO_PROXY-unset}"'
  )
}

# values with quotes, $, & and spaces, as a proxy login can have
http="http://us er:p'a\$s&w@proxy.example.test:3128"
https="https://proxy.example.test:3129/?a=1&b='2'"
no_proxy_value="localhost,127.0.0.1,registry,\$HOME,.example.test"
write_docker_confd "$confd" "$http" "$https" "$no_proxy_value"
check "write_docker_confd: reading the file back gives the values verbatim, exported" "$http
$https
$no_proxy_value" "$(proxy_values)"

write_docker_confd "$confd" http://proxy.example.test:3128 "" localhost
check "write_docker_confd twice: one block at the end, with the values of the second run that are not empty" "$before
# challsmith begin
rc_need=\"challsmith-firewall\"
export HTTP_PROXY='http://proxy.example.test:3128'
export NO_PROXY='localhost'
# challsmith end" "$(cat "$confd")"

write_docker_confd "$confd" "" "" ""
check "write_docker_confd without a proxy: the block holds rc_need only" "$before
# challsmith begin
rc_need=\"challsmith-firewall\"
# challsmith end" "$(cat "$confd")"

remove_docker_confd "$confd"
check "remove_docker_confd: the file is as it was before challsmith" same "$(same_bytes "$work/docker.before" "$confd")"

if [ "$failed" -eq 0 ]; then
  echo "alpine install test: PASS"
else
  exit 1
fi
