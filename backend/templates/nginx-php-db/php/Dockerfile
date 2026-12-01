FROM php:8.6-fpm-alpine
RUN docker-php-ext-install pdo_mysql mysqli \
 && printf '[www]\nclear_env = no\n' > /usr/local/etc/php-fpm.d/zz-env.conf
COPY entrypoint.sh /entrypoint.sh
COPY shared/app/ /app/
ENTRYPOINT ["sh", "/entrypoint.sh"]
CMD ["php-fpm"]
