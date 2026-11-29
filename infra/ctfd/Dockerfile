# No ctferio/ctfd tag combines CTFd 3.8.9 with ctfd-chall-manager v0.10.1 (latest bundle is 3.8.6-0.10.1), so bake the plugin in here.
FROM alpine/git:v2.47.2 AS plugin
# the only RUN that gets the company proxy; these ARGs stay in this stage, not in the final image
ARG HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy GIT_SSL_NO_VERIFY
# git skips TLS checks whenever GIT_SSL_NO_VERIFY is set at all (even empty), so keep it only for "true"
RUN [ "$GIT_SSL_NO_VERIFY" = true ] || unset GIT_SSL_NO_VERIFY; \
    git clone --depth 1 --branch v0.10.1 https://github.com/ctfer-io/ctfd-chall-manager /plugin

FROM ctfd/ctfd:3.8.9
COPY --from=plugin --chown=ctfd:ctfd /plugin /opt/CTFd/CTFd/plugins/ctfd_chall_manager
# optional Nexus pip index (build secret, see infra/compose.yaml); pip ignores a missing file
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    if [ -f /opt/CTFd/CTFd/plugins/ctfd_chall_manager/requirements.txt ]; then \
      PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r /opt/CTFd/CTFd/plugins/ctfd_chall_manager/requirements.txt; fi
