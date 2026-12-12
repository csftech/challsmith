FROM composer:2 AS composer

FROM csftech/php-ext:8.6-fpm-alpine AS vendor
COPY --from=composer /usr/bin/composer /usr/local/bin/composer
# git for composer's GitHub repositories: the company Nexus when the publish provides it, the official source otherwise
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- git; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
WORKDIR /app
COPY shared/app/composer.json shared/app/composer.lock* ./
# GitHub through the company proxy when the publish provides it. git skips TLS checks whenever
# GIT_SSL_NO_VERIFY is set at all (even empty), so keep it only for "true".
RUN --mount=type=secret,id=https_proxy,env=https_proxy,required=false \
    --mount=type=secret,id=no_proxy,env=no_proxy,required=false \
    --mount=type=secret,id=git_ssl_no_verify,env=GIT_SSL_NO_VERIFY,required=false \
    [ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY; \
    COMPOSER_ALLOW_SUPERUSER=1 composer install --no-dev --no-interaction --no-progress --prefer-source --no-autoloader \
    && find vendor -name .git -type d -prune -exec rm -rf {} +
# The install above sees only composer.json and composer.lock, so it reruns (and goes online) only when
# they change. A classmap autoload scans the site's own files, so the autoloader is written here, on a
# copy of the whole site, offline. An uploaded vendor/ gives way to the one just installed.
COPY shared/app/ /site/
WORKDIR /site
RUN --network=none \
    rm -rf vendor && cp -a /app/vendor vendor \
    && COMPOSER_ALLOW_SUPERUSER=1 composer dump-autoload --no-dev --optimize --no-interaction

FROM csftech/php-ext:8.6-fpm-alpine
RUN printf '[www]\nclear_env = no\n' > /usr/local/etc/php-fpm.d/zz-env.conf
COPY entrypoint.sh /entrypoint.sh
COPY shared/app/ /app/
COPY --from=vendor /site/vendor/ /app/vendor/
ENTRYPOINT ["sh", "/entrypoint.sh"]
CMD ["php-fpm"]
