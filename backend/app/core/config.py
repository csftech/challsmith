import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

NEXUS_VARS = ("NEXUS_APK_URL", "NEXUS_PYPI_URL", "NEXUS_NPM_URL", "NEXUS_GOPROXY", "NEXUS_GOSUMDB")


@dataclass(frozen=True)
class Settings:
    database_url: str
    web_admin_user: str
    web_admin_password: str
    ctfd_url: str
    ctfd_admin_name: str
    ctfd_admin_password: str
    chall_manager_url: str
    registry_prefix: str
    registry_url: str
    cleanup_keep_images: str
    scenario_single: str
    scenario_multi: str
    templates_dir: str
    data_dir: str
    git_ssl_no_verify: str  # only the exact value "true" turns TLS checks off, in challenge builds
    nexus_env: dict[str, str]
    secrets_dir: str
    scenarios_dir: str
    network_dir: str

    # company proxy, read from files of the secrets folder each time, so a new value needs no restart: the Git
    # sync and the docker CLI of a build; https and no_proxy also go, as BuildKit secrets, to the challenge
    # build steps that mount them
    def _read_secret(self, name: str) -> str:
        try:
            return (Path(self.secrets_dir) / name).read_text().strip()
        except FileNotFoundError:
            return ""

    @property
    def upstream_http_proxy(self) -> str:
        return self._read_secret("upstream_http_proxy")

    @property
    def upstream_https_proxy(self) -> str:
        return self._read_secret("upstream_https_proxy")

    @property
    def upstream_no_proxy(self) -> str:
        return self._read_secret("upstream_no_proxy")

    @property
    def proxy_env(self) -> dict[str, str]:
        return {"http_proxy": self.upstream_http_proxy, "https_proxy": self.upstream_https_proxy,
                "no_proxy": self.upstream_no_proxy}


@lru_cache
def get_settings() -> Settings:
    e = os.environ.get
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        web_admin_user=e("WEB_ADMIN_USER", "admin"),
        web_admin_password=e("WEB_ADMIN_PASSWORD", ""),
        ctfd_url=e("CTFD_URL", "http://ctfd:8000"),
        ctfd_admin_name=e("CTFD_ADMIN_NAME", ""),
        ctfd_admin_password=e("CTFD_ADMIN_PASSWORD", ""),
        chall_manager_url=e("CHALL_MANAGER_URL", "http://chall-manager:8080"),
        registry_prefix=e("REGISTRY_PREFIX", "localhost:5000/challsmith"),
        registry_url=e("REGISTRY_URL", "http://registry:5000"),
        cleanup_keep_images=e("CLEANUP_KEEP_IMAGES", "csftech/php-ext:*,golang:1.27-alpine"),
        scenario_single=e("SCENARIO_SINGLE", "registry:5000/challsmith/scenarios/single:v1"),
        scenario_multi=e("SCENARIO_MULTI", "registry:5000/challsmith/scenarios/multi:v1"),
        templates_dir=e("TEMPLATES_DIR", "/app/templates"),
        data_dir=e("DATA_DIR", "/var/lib/challsmith"),
        git_ssl_no_verify=e("UPSTREAM_GIT_SSL_NO_VERIFY", ""),
        nexus_env={k: os.environ[k] for k in NEXUS_VARS if os.environ.get(k)},
        secrets_dir=e("SECRETS_DIR", "/run/challsmith-secrets"),
        scenarios_dir=e("SCENARIOS_DIR", "/app/scenarios"),
        network_dir=e("NETWORK_DIR", "/etc/challsmith/net"),
    )
