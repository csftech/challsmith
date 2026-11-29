FROM alpine:3.24
# Uses the company Nexus when the publish provides the secret, the official source otherwise.
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- socat; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
COPY entrypoint.sh run.sh /app/
EXPOSE 9000
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
CMD ["socat", "TCP-LISTEN:9000,reuseaddr,fork", "EXEC:sh /app/run.sh"]
