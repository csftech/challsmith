import functools
from collections.abc import Callable

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.clients import chall_manager_client, ctfd_client, docker_client, registry_client
from app.core.config import get_settings
from app.core.db import get_session
from app.models import WebSession
from app.services import auth_service
from app.services.errors import Unauthorized


def require_session(
    authorization: str | None = Header(None),
    db: Session = Depends(get_session),
) -> WebSession:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized()
    row = auth_service.validate_session(db, token)
    if row is None:
        raise Unauthorized()
    return row


def get_docker_ops() -> docker_client.DockerOps:
    return docker_client.DockerOps()


@functools.lru_cache  # one logged-in session per process: CTFd throttles logins
def get_ctfd_client() -> ctfd_client.CtfdClient:
    s = get_settings()
    return ctfd_client.CtfdClient(s.ctfd_url, s.ctfd_admin_name, s.ctfd_admin_password)


def get_chall_manager():
    cm = chall_manager_client.ChallManager(get_settings().chall_manager_url)
    try:
        yield cm
    finally:
        cm.close()


def get_registry_client():
    registry = registry_client.RegistryClient(get_settings().registry_url)
    try:
        yield registry
    finally:
        registry.close()


def get_registry_factory() -> Callable[[], registry_client.RegistryClient]:
    """For background work that outlives the request, so it opens and closes its own client."""
    return lambda: registry_client.RegistryClient(get_settings().registry_url)
