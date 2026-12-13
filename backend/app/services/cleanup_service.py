from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.repositories import publish_batch_repository, publish_run_repository, setting_repository
from app.services import auth_service, image_cleanup_service
from app.services.errors import BadGateway, Conflict

CONFIRM = "CLEANUP"
GATE = 0x636C6E  # advisory lock shared by publish start and cleanup start
MARK = "cleanup_running"
STALE = timedelta(hours=1)  # a mark older than this is from a killed cleanup, not a running one
BUSY = "a publish is running; wait for it to finish before a cleanup or a scenario rebuild"


def refuse_if_publishing(db: Session) -> None:
    # a running bulk publish counts even between two items, when no publish run is running
    if publish_run_repository.any_running(db) or publish_batch_repository.any_running(db):
        raise Conflict(BUSY, code="publish_running")


def cleanup_running(db: Session) -> bool:
    """Call with the GATE lock held (lock_gate) for a race-free answer."""
    mark = setting_repository.get(db, MARK)
    return bool(mark) and datetime.now(UTC) - datetime.fromisoformat(mark["since"]) < STALE


def lock_gate(db: Session) -> None:
    setting_repository.lock_key(db, GATE)


def begin(db: Session) -> None:
    lock_gate(db)
    refuse_if_publishing(db)
    if cleanup_running(db):
        db.rollback()
        raise Conflict("a cleanup or a scenario rebuild is running", code="cleanup_running")
    setting_repository.put(db, MARK, {"since": datetime.now(UTC).isoformat()})
    db.commit()


def end(db: Session) -> None:
    db.rollback()
    setting_repository.delete(db, MARK)
    db.commit()


def reset_instances(cm, docker, log) -> tuple[int, int, int, int]:
    """Delete every chall-manager instance, then remove leftover challenge-* containers, volumes and networks."""
    instances = cm.list_instances()
    for cid, sid in instances:
        cm.delete_instance(cid, sid)
    log(f"deleted {len(instances)} instances")
    containers = docker.remove_containers("challenge-", log)
    volumes = docker.remove_volumes("challenge-", log)  # after the containers: a volume in use cannot be removed
    networks = docker.remove_networks("challenge-", log)
    log(f"removed {containers} containers, {networks} networks, {volumes} volumes")
    return len(instances), containers, networks, volumes


def run_cleanup(db: Session, cm, ctfd, docker, registry, log) -> dict:
    """Instances, leftover scenario containers/volumes/networks, trainee users, web sessions, then unused images, then the Nexus credentials file;
    stops at the first failure. Refused while a publish runs; publishes are refused while it runs."""
    try:
        begin(db)
    except Conflict:
        db.rollback()
        raise
    try:
        return _run(db, cm, ctfd, docker, registry, log)
    finally:
        end(db)


def _steps(db: Session, cm, ctfd, docker, registry, log) -> dict:
    try:
        instances, containers, networks, _ = reset_instances(cm, docker, log)
        trainees = [u["id"] for u in ctfd.list_users() if ctfd.get_user(u["id"])["type"] != "admin"]
        for uid in trainees:
            ctfd.delete_user(uid)
        log(f"deleted {len(trainees)} CTFd users")
    except Exception as e:
        log(f"failed: {e}")
        raise BadGateway(f"cleanup stopped: {e}", code="cleanup_failed")
    sessions = auth_service.clear_sessions(db)
    log(f"cleared {sessions} web sessions")
    refuse_if_publishing(db)  # cannot happen while the mark is set; checked again because deleting is final
    try:
        # planned only now: the instance containers are gone, so their images no longer count as in use
        images = image_cleanup_service.execute(image_cleanup_service.plan(docker, registry, ctfd, log), docker, registry, log)
        log(f"removed {images['images']} images and {images['registry_tags']} registry tags")
    except Exception as e:
        log(f"failed: {e}")
        raise BadGateway(f"cleanup stopped at unused images: {e}", code="cleanup_failed")
    return {"instances": instances, "containers": containers, "networks": networks, "users": len(trainees),
            "sessions": sessions, **images}


def _drop_credentials(log) -> str:
    try:
        Path(get_settings().secrets_dir, "nexus.credentials").unlink()
        nexus = "deleted"
    except FileNotFoundError:
        nexus = "absent"
    log(f"Nexus credentials: {nexus}")
    return nexus


def _run(db: Session, cm, ctfd, docker, registry, log) -> dict:
    """The credentials go even when a step fails: the exported VM image must never hold them."""
    try:
        out = _steps(db, cm, ctfd, docker, registry, log)
    except BaseException:
        try:
            _drop_credentials(log)
        except OSError as e:
            log(f"failed to delete the Nexus credentials: {e}")
        raise
    try:
        return {**out, "nexus_credentials": _drop_credentials(log)}
    except OSError as e:
        log(f"failed: {e}")
        raise BadGateway(f"cleanup stopped at the Nexus credentials: {e}", code="cleanup_failed")
