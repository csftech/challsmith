# No ctferio/ctfd tag combines CTFd 3.8.9 with ctfd-chall-manager v0.10.1 (latest bundle is 3.8.6-0.10.1), so bake the plugin in here.
FROM alpine/git:v2.47.2 AS plugin
# git clone is the only command that gets the company proxy. CLONE_* are not predefined proxy args
# (those reach every RUN in every stage), so the proxy is mapped onto the clone command alone.
# CLONE_* values are recorded in this stage's build cache metadata (never in the final image; the pre-release
# cleanup prunes the cache), so prefer a proxy URL without an embedded login.
ARG CLONE_HTTP_PROXY CLONE_HTTPS_PROXY CLONE_NO_PROXY GIT_SSL_NO_VERIFY
# git skips TLS checks whenever GIT_SSL_NO_VERIFY is set at all (even empty), so keep it only for "true"
RUN [ "$GIT_SSL_NO_VERIFY" = true ] || unset GIT_SSL_NO_VERIFY; \
    HTTP_PROXY="$CLONE_HTTP_PROXY" http_proxy="$CLONE_HTTP_PROXY" HTTPS_PROXY="$CLONE_HTTPS_PROXY" https_proxy="$CLONE_HTTPS_PROXY" \
    NO_PROXY="$CLONE_NO_PROXY" no_proxy="$CLONE_NO_PROXY" git clone --depth 1 --branch v0.10.1 https://github.com/ctfer-io/ctfd-chall-manager /plugin

FROM ctfd/ctfd:3.8.9
COPY --from=plugin --chown=ctfd:ctfd /plugin /opt/CTFd/CTFd/plugins/ctfd_chall_manager
# optional Nexus pip index (build secret, see infra/compose.yaml); pip ignores a missing file
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    if [ -f /opt/CTFd/CTFd/plugins/ctfd_chall_manager/requirements.txt ]; then \
      PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r /opt/CTFd/CTFd/plugins/ctfd_chall_manager/requirements.txt; fi
