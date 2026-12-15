# Helpers of install.sh that do not depend on the operating system. Sourced, never run.
# POSIX sh only: install.sh runs under dash (Ubuntu) and busybox ash (Alpine).

# random_hex <bytes>: that many random bytes as lowercase hex
random_hex() {
  od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'
}

# env_value <file> <key>: the value of the first KEY= line; empty when the file or the line is missing
env_value() {
  [ -f "$1" ] || return 0
  sed -n "s/^$2=//p" "$1" | head -n 1
}

# set_env_value <file> <key> <value>: replaces the KEY= line, or appends one
set_env_value() {
  local file="$1" tmp rc=0
  tmp="$(mktemp "$file.XXXXXX")" || return 1
  # awk with ENVIRON writes the value verbatim (sed would expand & and choke on |), and cat keeps the file mode
  K="$2" V="$3" awk '
    index($0, ENVIRON["K"] "=") == 1 { print ENVIRON["K"] "=" ENVIRON["V"]; done = 1; next }
    { print }
    END { if (!done) print ENVIRON["K"] "=" ENVIRON["V"] }' "$file" > "$tmp" || rc=1
  [ "$rc" -ne 0 ] || cat "$tmp" > "$file" || rc=1
  rm -f "$tmp"
  return "$rc"
}

# fill_secret <new env file> <installed env file> <key> <random bytes>
# An installed non-empty value always wins. Without one, a value written in the new file stays and an empty
# one is generated. Prints the key when it generated a value.
fill_secret() {
  local new="$1" installed="$2" key="$3" old cur
  old="$(env_value "$installed" "$key")"
  cur="$(env_value "$new" "$key")"
  if [ -n "$old" ]; then
    [ -z "$cur" ] || [ "$cur" = "$old" ] || echo "WARNING: $key in challsmith.env differs from the installed value; ignored, keeping the installed one." >&2
    set_env_value "$new" "$key" "$old"
  elif [ -z "$cur" ]; then
    set_env_value "$new" "$key" "$(random_hex "$4")"
    echo "$key"
  fi
}

# copy_tree <source dir> <destination dir> <name>...
# Copies every file below the source, leaving out files and directories with one of the names (at any depth).
# Modes and times are kept. Files that exist only in the destination stay.
copy_tree() {
  local src="$1" dest="$2" skip="" name dir
  shift 2
  for name in "$@"; do
    skip="$skip -o -name $name"
  done
  skip="${skip# -o }"
  # shortcut: one file name per line and names without spaces or wildcards, which holds for this repository
  # directories first, with the mode of the source: tar would create them with whatever the umask allows
  (cd "$src" && find . \( $skip \) -prune -o -type d -print) | while read -r dir; do
    mkdir -p "$dest/$dir"
    chmod "$(stat -c %a "$src/$dir")" "$dest/$dir"
  done
  (cd "$src" && find . \( $skip \) -prune -o ! -type d -print | tar -cf - -T -) | (cd "$dest" && tar -xf -)
}

# render_template <file> <variable>...: the file with every ${VARIABLE} replaced by its exported value, verbatim
render_template() {
  local file="$1"
  shift
  NAMES="$*" awk '
    function fill(line, name,    mark, at, out) {
      mark = "${" name "}"
      out = ""
      while ((at = index(line, mark)) > 0) {
        out = out substr(line, 1, at - 1) ENVIRON[name]
        line = substr(line, at + length(mark))
      }
      return out line
    }
    BEGIN { count = split(ENVIRON["NAMES"], names, " ") }
    {
      line = $0
      for (i = 1; i <= count; i++) line = fill(line, names[i])
      print line
    }' "$file"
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
      [ -z "$insecure" ] || echo "GIT_SSL_NO_VERIFY=true: downloading $asset without TLS certificate checks." >&2
      curl -fL ${insecure:+-k} --retry 3 -o "$out" "$src" || { printf 'Download failed: %s\n' "$src" >&2; exit 1; }
      curl -fL ${insecure:+-k} --retry 3 -o "$sf" "${src%/*}/$sums" || { printf 'Checksum download failed: %s\n' "${src%/*}/$sums" >&2; exit 1; } ;;
    *)
      [ -f "$src" ] || { printf 'Local file not found: %s\n' "$src" >&2; exit 1; }
      cp "$src" "$out"
      if [ -n "$localsums" ]; then cp "$localsums" "$sf"; else sf=; echo "WARNING: no checksum file for local $asset, skipping checksum verification." >&2; fi ;;
  esac
  if [ -n "$sf" ]; then
    # sha*sum lists a name as "name" or "./name"; busybox awk refuses a / inside a bracket expression
    want="$(awk -v f="$asset" '{ name = $2; sub(/^\.\//, "", name) } name == f { print $1 }' "$sf")"
    case ${#want} in 40) got="$(sha1sum "$out" | cut -d' ' -f1)" ;; *) got="$(sha256sum "$out" | cut -d' ' -f1)" ;; esac  # pulumi-docker publishes SHA-1 only
    [ -n "$want" ] && [ "$want" = "$got" ] || { echo "Checksum mismatch for $asset (expected '${want:-none}', got $got), aborting." >&2; exit 1; }
  fi
  chmod 644 "$out"
}
