#!/bin/sh
# Functions shared by install.sh, uninstall.sh and cleanup.sh. Sourced: it defines functions and NEW_SECRETS only.

# the keys fill_secret generated in this run, each followed by a space
NEW_SECRETS=" "

# system_id <os-release file>: prints ubuntu or alpine, from the file's ID only. Any other system gets a message on
# stderr and status 1. uninstall.sh and cleanup.sh use it: they must keep working on an installed Ubuntu that has lost
# its ubuntu-desktop package (apt removes it along with some desktop components).
system_id() {
  (
    . "$1"
    case "${ID:-}" in
      ubuntu|alpine)
        printf '%s\n' "$ID"
        ;;
      *)
        printf '%s\n' "Unsupported system (${PRETTY_NAME:-unknown}): challsmith installs on Ubuntu Desktop or Alpine." >&2
        exit 1
        ;;
    esac
  )
}

# detect_os <os-release file>: like system_id, but an Ubuntu without an ubuntu-desktop package (Ubuntu Server) gets a
# message on stderr and status 1 too. os-release does not tell Desktop from Server, but only a desktop install has an
# ubuntu-desktop package (ubuntu-desktop, ubuntu-desktop-minimal and the like).
detect_os() {
  (
    . "$1"
    system="$(system_id "$1")" || exit 1
    if [ "$system" = ubuntu ]; then
      if ! dpkg-query -W -f='${db:Status-Abbrev}\n' 'ubuntu-desktop*' 2>/dev/null | grep -q '^ii'; then
        printf '%s\n' "Ubuntu Desktop required: no ubuntu-desktop package is installed on ${PRETTY_NAME:-unknown}." >&2
        exit 1
      fi
    fi
    echo "$system"
  )
}

# set_env_value <file> <KEY> <value>: replaces every KEY= line of an env file, or adds one at the end. awk takes the
# value from the environment, so it is written verbatim (sed would expand & and choke on |), and writing it back
# with cat keeps the file's mode.
set_env_value() {
  local temp
  temp="$(mktemp "$1.XXXXXX")" || return 1
  K="$2" V="$3" awk '
    index($0, ENVIRON["K"] "=") == 1 { print ENVIRON["K"] "=" ENVIRON["V"]; replaced = 1; next }
    { print }
    END { if (!replaced) print ENVIRON["K"] "=" ENVIRON["V"] }
  ' "$1" > "$temp" || { rm -f "$temp"; return 1; }
  cat "$temp" > "$1"
  rm -f "$temp"
}

# env_value <env file> <KEY>: prints the value of the first KEY= line
env_value() {
  awk -v key="$2=" 'index($0, key) == 1 { print substr($0, length(key) + 1); exit }' "$1"
}

# fill_secret <installed env> <previous env> <KEY> [bytes, 32 by default]: gives KEY a value when it has none. The
# previous install's value always wins, since the copy replaced the env file with the repository's. Without one, an
# empty KEY gets 2 x bytes random hex characters and is added to NEW_SECRETS.
fill_secret() {
  local old cur value
  # a failed read stops here: taken for an empty value, it would replace a secret that existing data depends on
  old="$(env_value "$2" "$3")" || return 1
  cur="$(env_value "$1" "$3")" || return 1
  if [ -n "$old" ]; then
    if [ -n "$cur" ] && [ "$cur" != "$old" ]; then
      printf '%s\n' "WARNING: $3 in challsmith.env differs from the installed value; ignored, keeping the installed one." >&2
    fi
    value="$old"
  elif [ -z "$cur" ]; then
    # -v: od would print a repeated line as *
    value="$(od -v -An -tx1 -N"${4:-32}" /dev/urandom | tr -d ' \n')"
    # the pipe hides a failure of od, which must not leave an empty secret
    [ -n "$value" ] || return 1
    NEW_SECRETS="$NEW_SECRETS$3 "
  else
    return 0
  fi
  set_env_value "$1" "$3" "$value"
}

# write_secret <file> <value>: writes the value as it is, without a newline, to a file only its owner can read.
write_secret() {
  (
    umask 077
    printf '%s' "$2" > "$1"
  )
}

# render_setup_yaml <template> <output>: replaces ${CTFD_ADMIN_NAME}, ${CTFD_ADMIN_EMAIL} and ${CTFD_ADMIN_PASSWORD}
# with their values from the environment, verbatim; everything else stays as it is. The values are joined in, not
# put in with gsub, which would turn & into the matched text.
render_setup_yaml() {
  awk '
    {
      rest = $0
      line = ""
      while (match(rest, /[$][{]CTFD_ADMIN_(NAME|EMAIL|PASSWORD)[}]/)) {
        name = substr(rest, RSTART + 2, RLENGTH - 3)
        line = line substr(rest, 1, RSTART - 1) ENVIRON[name]
        rest = substr(rest, RSTART + RLENGTH)
      }
      print line rest
    }
  ' "$1" > "$2"
}

# copy_tree <source> <destination>: copies the repository into the install folder, without Git data, the developer's
# .env, the Nexus login and build output. backend and frontend are replaced as a whole, so their images (built with
# COPY . .) get no file an older version left behind; other files the destination has stay. Others get no permissions.
copy_tree() {
  local archive status
  # an archive file, not a pipe: without pipefail a failed read of the source would go unnoticed, and the source
  # may be the destination itself (the repository cloned into the install folder)
  archive="$(mktemp)" || return 1
  status=0
  tar -C "$1" -cf "$archive" --exclude=.git --exclude=.env --exclude=nexus.credentials --exclude=.superpowers \
    --exclude=infra/scenarios/bin --exclude=node_modules --exclude=.next --exclude=__pycache__ --exclude=.pytest_cache \
    . || status=$?
  if [ "$status" -eq 0 ]; then
    rm -rf "$2/backend" "$2/frontend"
    tar -C "$2" -xf "$archive" || status=$?
  fi
  rm -f "$archive"
  [ "$status" -eq 0 ] || return "$status"
  chmod -R o-rwx "$2"
}

# as_owner <command...>: runs a command as $OWNER. Only root running it for another account switches users, with
# runuser rather than sudo: sudo logs the command line, and the values of --preserve-env too (classic sudo), while a
# proxy URL may carry a login. runuser logs neither, keeps the environment (compose sees what it sees on Alpine, where
# root runs it), and sets HOME, USER and LOGNAME for $OWNER.
as_owner() {
  if [ "$(id -u)" -eq 0 ] && [ "$OWNER" != root ]; then
    runuser -u "$OWNER" -- "$@"
  else
    "$@"
  fi
}

# dc_in <compose arguments...>: docker compose for the installed stack, as $OWNER, reading this shell's stdin.
# NEXUS_SECRETS_DIR is set only for the build (see infra/compose.yaml). The lowercase proxy reaches compose itself, not
# the containers: BuildKit asks the client for registry tokens (Docker Hub's anonymous one too), and the daemon proxy
# does not cover that. Compose and buildx read NO_PROXY before no_proxy, so the uppercase variables of challsmith.env
# stay out also where root runs compose itself, without sudo (Alpine).
dc_in() {
  (
    unset HTTP_PROXY HTTPS_PROXY NO_PROXY
    export NEXUS_SECRETS_DIR http_proxy https_proxy no_proxy
    as_owner docker compose --env-file "$ENVF" -f "$DEST/infra/compose.yaml" "$@"
  )
}

# dc <compose arguments...>: dc_in with stdin from /dev/null. `compose exec` reads stdin, and under sudo in a pipeline
# (`dc exec ... | awk`) reading the terminal from a background process group gets it stopped by SIGTTIN, which hung
# installs run from a terminal.
dc() {
  dc_in "$@" </dev/null
}

# fetch_verified <source url|path> <asset name> <checksums name> <local checksums file|""> <out file>
fetch_verified() {
  local src="$1" asset="$2" sums="$3" localsums="$4" out="$5" sf="$5.sums" want got insecure=
  # A company proxy that re-signs TLS fails curl's certificate check on the redirect to the release host.
  # GIT_SSL_NO_VERIFY=true is the setting for such a proxy, so only then curl skips the check (-k). The checksum
  # file then comes over the same kind of connection, so the check below only detects a damaged download.
  [ "${GIT_SSL_NO_VERIFY:-}" != true ] || insecure=1
  case "$src" in
    http://*|https://*)
      [ -z "$insecure" ] || printf '%s\n' "GIT_SSL_NO_VERIFY=true: downloading $asset without TLS certificate checks." >&2
      curl -fL ${insecure:+-k} --retry 3 -o "$out" "$src" || { printf '%s\n' "Download failed: $src" >&2; exit 1; }
      curl -fL ${insecure:+-k} --retry 3 -o "$sf" "${src%/*}/$sums" \
        || { printf '%s\n' "Checksum download failed: ${src%/*}/$sums" >&2; exit 1; }
      ;;
    *)
      [ -f "$src" ] || { printf '%s\n' "Local file not found: $src" >&2; exit 1; }
      cp "$src" "$out"
      if [ -n "$localsums" ]; then
        cp "$localsums" "$sf"
      else
        sf=
        printf '%s\n' "WARNING: no checksum file for local $asset, skipping checksum verification." >&2
      fi
      ;;
  esac
  if [ -n "$sf" ]; then
    want="$(awk -v f="$asset" '
      { name = $2; if (substr(name, 1, 2) == "./") name = substr(name, 3) }
      name == f { print $1 }
    ' "$sf")"
    # pulumi-docker publishes SHA-1 only
    if [ "${#want}" -eq 40 ]; then
      got="$(sha1sum "$out" | cut -d' ' -f1)"
    else
      got="$(sha256sum "$out" | cut -d' ' -f1)"
    fi
    if [ -z "$want" ] || [ "$want" != "$got" ]; then
      printf '%s\n' "Checksum mismatch for $asset (expected '${want:-none}', got $got), aborting." >&2
      exit 1
    fi
  fi
  chmod 644 "$out"
}

# warn_if_reachable_by_instances <url...>: challenge instances can reach 192.168.0.0/16, so a proxy or Nexus host there
# would be open to them. Python resolves the names the same way with glibc and musl (getent ahostsv4 is glibc only).
warn_if_reachable_by_instances() {
  local url host
  for url in "$@"; do
    [ -n "$url" ] || continue
    # through the environment: a command line is readable in /proc, and a proxy URL may carry a login. Python prints
    # the host name only, and only when one of its addresses is in 192.168.0.0/16.
    host="$(URL="$url" python3 -c '
import os, socket, urllib.parse
try:
    host = urllib.parse.urlsplit(os.environ["URL"]).hostname
    if host:
        addresses = [info[4][0] for info in socket.getaddrinfo(host, None, socket.AF_INET)]
        if any(address.startswith("192.168.") for address in addresses):
            print(host)
except (ValueError, OSError):
    pass
')"
    if [ -n "$host" ]; then
      printf '%s\n' "WARNING: $host is inside 192.168.0.0/16, which challenge instances can reach (docs/en/security.md)." >&2
    fi
  done
}
