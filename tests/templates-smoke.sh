#!/bin/sh
# Build and run every template service folder. Run on the dev VM as a docker-group user.
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
sfx=$$
fail=0
net=cs-smoke-$sfx
cleanup() {
  docker ps -aq --filter "label=cs-smoke=$sfx" | xargs -r docker rm -fv >/dev/null 2>&1
  docker volume ls -q --filter "label=cs-smoke=$sfx" | xargs -r docker volume rm -f >/dev/null 2>&1
  docker network rm "$net" >/dev/null 2>&1
  docker images -q --filter "label=cs-smoke=$sfx" | xargs -r docker rmi -f >/dev/null 2>&1
  rm -rf "$sec" "$ctxs"
}
sec=$(mktemp -d)
ctxs=$(mktemp -d)
trap cleanup EXIT INT TERM
docker network create "$net" >/dev/null

# Same build secrets as a publish: empty files unless NEXUS_* is set (credentials only from $NEXUS_CREDENTIALS)
python3 "$repo/backend/app/utils/nexus_util.py" "$sec" ${NEXUS_CREDENTIALS:+"$NEXUS_CREDENTIALS"} || exit 1
# The proxy build secrets, as a publish writes them; git_ssl_no_verify is only ever the exact word true
proxy="${HTTPS_PROXY:-${https_proxy:-}}"
case "$proxy" in *@*) proxy="" ;; esac # a proxy URL with a login is never given to a build
printf '%s' "$proxy" > "$sec/https_proxy"
printf '%s' "${NO_PROXY:-${no_proxy:-}}" > "$sec/no_proxy"
if [ "${GIT_SSL_NO_VERIFY:-}" = true ]; then
  printf 'true' > "$sec/git_ssl_no_verify"
else
  : > "$sec/git_ssl_no_verify"
fi

ok() { echo "PASS $1"; }
bad() { echo "FAIL $1"; fail=1; }
build() { # template service -> image name; the context is a copy with the template's shared/ as <ctx>/shared
  ctx=$ctxs/$1-$2
  rm -rf "$ctx"; mkdir -p "$ctxs"; cp -r "$repo/backend/templates/$1/$2" "$ctx"
  [ -d "$repo/backend/templates/$1/shared" ] && cp -r "$repo/backend/templates/$1/shared" "$ctx/shared"
  [ -n "${extra:-}" ] && [ -d "$ctx/shared/app" ] && eval "$extra"
  docker build -q --secret id=nexus_apk,src="$sec/nexus_apk" --secret id=pip_conf,src="$sec/pip_conf" \
    --secret id=npmrc,src="$sec/npmrc" --secret id=https_proxy,src="$sec/https_proxy" \
    --secret id=no_proxy,src="$sec/no_proxy" --secret id=git_ssl_no_verify,src="$sec/git_ssl_no_verify" \
    --label "cs-smoke=$sfx" -t "cs-smoke-$1-$2:$sfx" "$ctx" >/dev/null
}
run() { # name image [extra docker args]
  n=$1; i=$2; shift 2
  # the proxy variables mirror infra/scenarios/internal/scenario/env.go, the DNS mirrors ContainerDNS in instance_network.go
  docker run -d --label "cs-smoke=$sfx" --name "$n" --network "$net" --dns 127.0.0.1 --dns-opt timeout:1 --dns-opt attempts:1 \
    -e HTTP_PROXY= -e HTTPS_PROXY= -e ALL_PROXY= -e http_proxy= -e https_proxy= -e all_proxy= \
    -e NO_PROXY='*' -e no_proxy='*' "$@" "$i" >/dev/null
}
wait_for() { # tries cmd...
  tries=$1; shift
  while [ "$tries" -gt 0 ]; do "$@" >/dev/null 2>&1 && return 0; tries=$((tries - 1)); sleep 1; done
  return 1
}
probe() { docker run --rm --network "$net" --label "cs-smoke=$sfx" curlimages/curl:latest -fsS --max-time 3 "$@"; }

# no FLAG: container must exit non-zero
noflag() { # template service
  build "$1" "$2" || { bad "$1/$2 build"; return; }
  docker run --rm --label "cs-smoke=$sfx" "cs-smoke-$1-$2:$sfx" >/dev/null 2>&1 && bad "$1/$2 without FLAG exited 0" || ok "$1/$2 fails without FLAG"
}

for spec in php:app:80 python-flask:app:5000 node-nextjs:app:3000; do
  t=${spec%%:*}; rest=${spec#*:}; s=${rest%%:*}; port=${rest#*:}
  n=cs-smoke-$t-$sfx
  if build "$t" "$s" && run "$n" "cs-smoke-$t-$s:$sfx" -e FLAG='CTF{smoke}'; then
    wait_for 60 probe "http://$n:$port/" && ok "$t responds" || { bad "$t responds"; docker logs "$n" 2>&1 | tail -5; }
    docker exec "$n" cat /flag.txt 2>/dev/null | grep -qx 'CTF{smoke}' && ok "$t flag.txt" || bad "$t flag.txt"
  else bad "$t build/run"; fi
  noflag "$t" "$s"
done
docker run --rm --label "cs-smoke=$sfx" --entrypoint sh "cs-smoke-node-nextjs-app:$sfx" -c 'test ! -e /root/.npm' && ok "node-nextjs image has no npm cache" || bad "node-nextjs image has no npm cache"

# tcp
n=cs-smoke-tcp-$sfx
if build tcp app && run "$n" "cs-smoke-tcp-app:$sfx" -e FLAG='CTF{smoke}'; then
  tcp_out() { [ -n "$(docker run --rm --network "$net" --label "cs-smoke=$sfx" alpine:latest sh -c "nc -w 3 $n 9000 </dev/null")" ]; }
  wait_for 30 tcp_out && ok "tcp output" || bad "tcp output"
else bad "tcp build/run"; fi
noflag tcp app

# nginx-php-db
extra='echo "body{}" > "$ctx/shared/app/smoke.css"; mkdir "$ctx/shared/app/sub"; echo "<?php echo \"two-\" . (1 + 1);" > "$ctx/shared/app/sub/two.php"'
if build nginx-php-db web && build nginx-php-db php && build nginx-php-db db; then
  db=cs-smoke-nx-db-$sfx
  docker run --rm --label "cs-smoke=$sfx" --entrypoint sh "cs-smoke-nginx-php-db-php:$sfx" -c '! command -v gcc' >/dev/null && ok "nginx-php-db php image has no build tools" || bad "nginx-php-db php image has no build tools"
  run "$db" "cs-smoke-nginx-php-db-db:$sfx" --network-alias db -e MARIADB_ROOT_PASSWORD=change-me -e MARIADB_DATABASE=app
  vol=cs-smoke-nx-vol-$sfx
  docker volume create --label "cs-smoke=$sfx" "$vol" >/dev/null
  # php first: Docker copies the php image's /app into the empty volume on its first mount
  run cs-smoke-nx-php-$sfx "cs-smoke-nginx-php-db-php:$sfx" --network-alias php -v "$vol:/app" -e FLAG='CTF{smoke}' -e DB_PASSWORD=change-me
  run cs-smoke-nx-web-$sfx "cs-smoke-nginx-php-db-web:$sfx" --network-alias web --mount "type=volume,src=$vol,dst=/app,readonly,volume-nocopy" -e FLAG='CTF{smoke}'
  wait_for 60 probe "http://web/" && ok "nginx-php-db responds 200" || { bad "nginx-php-db responds 200"; docker logs cs-smoke-nx-web-$sfx 2>&1 | tail -5; }
  probe -I http://web/smoke.css | grep -qi '^content-type: text/css' && ok "nginx-php-db serves css" || bad "nginx-php-db serves css"
  [ "$(probe http://web/sub/two.php)" = "two-2" ] && ok "nginx-php-db runs sub/two.php" || bad "nginx-php-db runs sub/two.php"
  for u in nope.php nope; do
    [ "$(docker run --rm --network "$net" --label "cs-smoke=$sfx" curlimages/curl:latest -s --max-time 3 -o /dev/null -w '%{http_code}' "http://web/$u")" = 404 ] && ok "nginx-php-db 404 /$u" || bad "nginx-php-db 404 /$u"
  done
  [ "$(docker run --rm --network "$net" --label "cs-smoke=$sfx" curlimages/curl:latest -s --max-time 3 -I http://web/sub | tr -d '' | grep -i '^location:' | cut -d' ' -f2)" = /sub/ ] && ok "nginx-php-db redirect keeps relative /sub/" || bad "nginx-php-db redirect keeps relative /sub/"
  [ -z "$(docker run --rm --label "cs-smoke=$sfx" --entrypoint sh "cs-smoke-nginx-php-db-web:$sfx" -c 'ls -A /app 2>/dev/null')" ] && ok "nginx-php-db web image has no site copy" || bad "nginx-php-db web image has no site copy"
  docker exec cs-smoke-nx-php-$sfx sh -c 'echo runtime-ok > /app/rt.txt'
  [ "$(probe http://web/rt.txt)" = runtime-ok ] && ok "nginx-php-db web sees files php writes at runtime" || bad "nginx-php-db web sees files php writes at runtime"
  docker exec cs-smoke-nx-web-$sfx touch /app/x >/dev/null 2>&1 && bad "nginx-php-db web mount is read-only" || ok "nginx-php-db web mount is read-only"
  healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$db" 2>/dev/null)" = healthy ]; }
  wait_for 180 healthy && ok "nginx-php-db db becomes healthy" || { bad "nginx-php-db db becomes healthy"; docker logs "$db" 2>&1 | tail -5; }
  tables() { docker exec "$db" mariadb -uroot -pchange-me app -e 'SHOW TABLES' | grep -qx notes; }
  tables && ok "nginx-php-db db has notes" || bad "nginx-php-db db has notes"
else bad "nginx-php-db build"; fi
extra=
noflag nginx-php-db php

# nginx-php-mongo, as a ported Lab whose composer.json autoloads its own lib/ folder with a classmap
classmap_site() {
  mkdir "$ctx/shared/app/lib"
  echo '<?php class SmokeGreeting { const TEXT = "classmap-ok"; }' > "$ctx/shared/app/lib/SmokeGreeting.php"
  echo '<?php require __DIR__ . "/vendor/autoload.php"; echo SmokeGreeting::TEXT;' > "$ctx/shared/app/classmap.php"
  echo '{"http-basic": {}}' > "$ctx/shared/app/auth.json" # composer's token file, must never be served
  sed -i 's|^{$|{ "autoload": { "classmap": ["lib/"] },|' "$ctx/shared/app/composer.json"
}
extra=classmap_site
# both templates use the aliases web, php and db on one network: stop the nginx-php-db containers first
docker rm -fv cs-smoke-nx-web-$sfx cs-smoke-nx-php-$sfx cs-smoke-nx-db-$sfx >/dev/null 2>&1
if build nginx-php-mongo web && build nginx-php-mongo php && build nginx-php-mongo db; then
  db=cs-smoke-nm-db-$sfx
  run "$db" "cs-smoke-nginx-php-mongo-db:$sfx" --network-alias db \
    -e MONGO_INITDB_ROOT_USERNAME=root -e MONGO_INITDB_ROOT_PASSWORD=change-me -e MONGO_INITDB_DATABASE=app
  vol=cs-smoke-nm-vol-$sfx
  docker volume create --label "cs-smoke=$sfx" "$vol" >/dev/null
  # php first: Docker copies the php image's /app into the empty volume on its first mount
  run cs-smoke-nm-php-$sfx "cs-smoke-nginx-php-mongo-php:$sfx" --network-alias php -v "$vol:/app" -e FLAG='CTF{smoke}' -e DB_PASSWORD=change-me
  run cs-smoke-nm-web-$sfx "cs-smoke-nginx-php-mongo-web:$sfx" --network-alias web --mount "type=volume,src=$vol,dst=/app,readonly,volume-nocopy" -e FLAG='CTF{smoke}'
  healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$db" 2>/dev/null)" = healthy ]; }
  wait_for 180 healthy && ok "nginx-php-mongo db becomes healthy" || { bad "nginx-php-mongo db becomes healthy"; docker logs "$db" 2>&1 | tail -5; }
  home() { docker run --rm --network "$net" --label "cs-smoke=$sfx" curlimages/curl:latest -fs --max-time 5 http://web/; }
  wait_for 30 home && ok "nginx-php-mongo home responds 200" || bad "nginx-php-mongo home responds 200"
  body=$(home)
  case $body in
    *'Replace this note with your challenge data.'*) ok "nginx-php-mongo home shows the note" ;;
    *) bad "nginx-php-mongo home shows the note"; echo "body: $body"; docker logs cs-smoke-nm-php-$sfx 2>&1 | tail -5 ;;
  esac
  [ "$(probe http://web/classmap.php)" = classmap-ok ] && ok "nginx-php-mongo classmap autoload" || bad "nginx-php-mongo classmap autoload"
  for u in vendor/autoload.php vendor/composer/installed.json composer.json auth.json; do
    code=$(docker run --rm --network "$net" --label "cs-smoke=$sfx" curlimages/curl:latest -s --max-time 3 -o /dev/null -w '%{http_code}' "http://web/$u")
    [ "$code" = 404 ] && ok "nginx-php-mongo 404 /$u" || bad "nginx-php-mongo 404 /$u (got $code)"
  done
  docker exec cs-smoke-nm-php-$sfx cat /flag.txt 2>/dev/null | grep -qx 'CTF{smoke}' && ok "nginx-php-mongo flag.txt" || bad "nginx-php-mongo flag.txt"
else bad "nginx-php-mongo build"; fi
extra=
noflag nginx-php-mongo php

[ "$fail" -eq 0 ] && echo "ALL PASS" || echo "SOME FAILED"
exit $fail
