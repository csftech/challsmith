FROM php:8.6-fpm-alpine
# Install .phpize-deps first, so docker-php-ext-install does not reach for the official source itself
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- --virtual .phpize-deps $PHPIZE_DEPS; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi \
 && docker-php-ext-install pdo_mysql mysqli \
 && apk del --no-network .phpize-deps \
 && printf '[www]\nclear_env = no\n' > /usr/local/etc/php-fpm.d/zz-env.conf
COPY entrypoint.sh /entrypoint.sh
COPY shared/app/ /app/
ENTRYPOINT ["sh", "/entrypoint.sh"]
CMD ["php-fpm"]
