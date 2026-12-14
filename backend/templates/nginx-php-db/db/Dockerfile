FROM mariadb:lts
COPY shared/db/ /docker-entrypoint-initdb.d/
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]
