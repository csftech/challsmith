FROM mongo:8
COPY shared/db/ /docker-entrypoint-initdb.d/
COPY healthcheck.sh /usr/local/bin/healthcheck.sh
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["bash", "/usr/local/bin/healthcheck.sh"]
