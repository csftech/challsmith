#!/bin/sh
# Tests the helpers of infra/install/lib.sh in a temporary directory. No root and no network needed.
# Run it with the shell to test: sh tests/install-lib-test.sh
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)" || exit 1
trap 'rm -rf "$work"' EXIT
failed=0
. "$repo/infra/install/lib.sh"

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    echo "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

# random_hex
value="$(random_hex 16)"
check "random_hex 16 gives 32 characters" "32" "${#value}"
check "random_hex gives lowercase hex only" "" "$(printf '%s' "$value" | tr -d '0-9a-f')"
check "random_hex 32 gives 64 characters" "64" "$(random_hex 32 | wc -c | tr -d ' ')"
if [ "$value" = "$(random_hex 16)" ]; then echo "FAIL: two random values are equal"; failed=1; fi

# env_value and set_env_value
env="$work/a.env"
printf 'A=1\nB=\nC=x=y\n# A=9\n' > "$env"
chmod 600 "$env"
check "env_value reads a value" "1" "$(env_value "$env" A)"
check "env_value keeps what follows the first =" "x=y" "$(env_value "$env" C)"
check "env_value of an empty value" "" "$(env_value "$env" B)"
check "env_value of a missing key" "" "$(env_value "$env" Z)"
check "env_value of a missing file" "" "$(env_value "$work/none.env" A)"
set_env_value "$env" B 'p&q|r\s$t "u"'
check "set_env_value writes the value verbatim" 'p&q|r\s$t "u"' "$(env_value "$env" B)"
set_env_value "$env" D new
check "set_env_value appends a missing key" "new" "$(env_value "$env" D)"
check "set_env_value keeps the other lines" "A=1|C=x=y|# A=9" "$(grep -v -e '^B=' -e '^D=' "$env" | tr '\n' '|' | sed 's/|$//')"
check "set_env_value keeps the file mode" "600" "$(stat -c %a "$env")"
check "set_env_value leaves no temporary file" "a.env" "$(ls "$work")"

# fill_secret
new="$work/new.env"; installed="$work/installed.env"
printf 'KEPT=\nCHOSEN=mine\nEMPTY=\nCLASH=other\n' > "$new"
printf 'KEPT=old-secret\nCLASH=installed\n' > "$installed"
check "an installed value wins over an empty one: nothing printed" "" "$(fill_secret "$new" "$installed" KEPT 16)"
check "an installed value wins over an empty one" "old-secret" "$(env_value "$new" KEPT)"
check "a value written by the user stays" "" "$(fill_secret "$new" "$installed" CHOSEN 16)"
check "a value written by the user stays: value" "mine" "$(env_value "$new" CHOSEN)"
check "an empty value is generated: the key is printed" "EMPTY" "$(fill_secret "$new" "$installed" EMPTY 16)"
check "an empty value is generated: 32 hex characters" "32" "$(env_value "$new" EMPTY | tr -d '\n' | wc -c | tr -d ' ')"
warning="$(fill_secret "$new" "$installed" CLASH 16 2>&1)"
check "a different installed value wins" "installed" "$(env_value "$new" CLASH)"
check "a different installed value is announced" "1" "$(printf '%s\n' "$warning" | grep -c 'WARNING: CLASH in challsmith.env differs')"
check "the first install generates" "EMPTY" "$(printf 'EMPTY=\n' > "$new"; fill_secret "$new" "$work/none.env" EMPTY 32)"

# copy_tree
src="$work/src"; dest="$work/dest"
mkdir -p "$src/app/.git" "$src/app/deep" "$src/node_modules/pkg" "$src/app/__pycache__" "$dest/app"
echo code > "$src/app/main.py"
echo deep > "$src/app/deep/file"
echo run > "$src/run.sh"; chmod 755 "$src/run.sh"
echo secret > "$src/.env"; echo secret > "$src/app/.env"; echo secret > "$src/challsmith.env"
echo example > "$src/challsmith.env.example"
echo git > "$src/app/.git/config"; echo dep > "$src/node_modules/pkg/index.js"; echo cache > "$src/app/__pycache__/x.pyc"
echo stays > "$dest/app/only-here"
echo old > "$dest/app/main.py"
mkdir "$src/empty"; chmod 755 "$src/empty"; chmod 750 "$src/app/deep"
# under a tight umask first: only root's tar ignores it for files, but directories must not depend on it
(umask 077; copy_tree "$src" "$dest" .git .env challsmith.env node_modules __pycache__)
check "copy_tree gives directories the mode of the source, whatever the umask" "750 755" "$(stat -c %a "$dest/app/deep" "$dest/empty" | tr '\n' ' ' | sed 's/ $//')"
check "copy_tree copies the files and skips the names" \
  "./app/deep/file ./app/main.py ./app/only-here ./challsmith.env.example ./run.sh" \
  "$(cd "$dest" && find . ! -type d | sort | tr '\n' ' ' | sed 's/ $//')"
check "copy_tree overwrites" "code" "$(cat "$dest/app/main.py")"
rm -f "$dest/run.sh"
(umask 022; copy_tree "$src" "$dest" .git .env challsmith.env node_modules __pycache__)
check "copy_tree keeps the mode" "755" "$(stat -c %a "$dest/run.sh")"

# render_template
template="$work/t.tmpl"
printf 'name: ${NAME}\nmail: ${MAIL} and ${MAIL}\nkeep: ${OTHER} $NAME\n' > "$template"
check "render_template replaces verbatim, every time, and only the names it was given" \
  'name: a&b\c|d$e "q"|mail: x@y and x@y|keep: ${OTHER} $NAME' \
  "$(NAME='a&b\c|d$e "q"' MAIL='x@y' OTHER=no render_template "$template" NAME MAIL | tr '\n' '|' | sed 's/|$//')"
check "render_template does not expand a value again" 'name: ${NAME}${MAIL}' \
  "$(NAME='${NAME}${MAIL}' MAIL=z render_template "$template" NAME | head -n 1)"

if [ "$failed" -eq 0 ]; then
  echo "install lib test: PASS"
else
  exit 1
fi
