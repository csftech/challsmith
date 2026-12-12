import json
import logging
import tempfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.clients import ctfd_client, docker_client
from app.clients.ctfd_client import CtfdNotFound
from app.core.config import get_settings
from app.utils import hash_util, nexus_util, proxy_secret_util
from app.schemas import challenge_schema
from app.repositories import challenge_repository, publish_run_repository
from app.services import challenge_service, cleanup_service
from app.services.errors import BadRequest, Conflict, NotFound

logger = logging.getLogger(__name__)


def mirror_ref(image: str, prefix: str) -> str:
    """Where an official image is copied to. Images already on the local registry are used as is."""
    if image.startswith(prefix.split("/")[0] + "/"):
        return image
    if "@" in image:
        raise BadRequest(f"image {image!r}: digest references are not supported, use a tag", code="digest_reference")
    if ":" not in image.rsplit("/", 1)[-1]:
        image += ":latest"
    return f"{prefix}/mirror/{image}"


def build_additional(meta: challenge_schema.ChallengeMeta, images: dict[str, str]) -> tuple[str, dict[str, str]]:
    s = get_settings()

    def image_of(svc: challenge_schema.ServiceSpec) -> str:
        return images.get(svc.name) or mirror_ref(svc.image, s.registry_prefix)

    common = {"flag": meta.flag, "flag_prefix": meta.flag_prefix, "protocol": meta.protocol,
              "memory": meta.instance.memory, "cpus": meta.instance.cpus}
    if meta.scenario == "single":
        svc = meta.services[0]
        add = {"image": image_of(svc), **({"port": str(svc.port)} if svc.port else {}), **common}
        return s.scenario_single, add
    services = []
    for svc in meta.services:
        d: dict = {"name": svc.name, "image": image_of(svc)}
        if svc.port:
            d["port"] = svc.port
        if svc.entry:
            d["entry"] = True
        if svc.env:
            d["env"] = svc.env
        if svc.mount:
            source, path, *mode = svc.mount.split(":")
            d["mount"] = {"from": source, "path": path}
            if mode == ["rw"]:
                d["mount"]["rw"] = True
        services.append(d)
    return s.scenario_multi, {"services": json.dumps(services), **common}


def ctfd_payload(meta: challenge_schema.ChallengeMeta, scenario_ref: str, additional: dict[str, str], position: int) -> dict:
    return {
        "name": meta.name, "category": meta.category, "description": meta.description,
        "type": "dynamic_iac", "function": "linear", "initial": meta.value, "minimum": meta.value, "decay": 0,
        "state": "visible" if meta.visible else "hidden", "scenario": scenario_ref, "additional": additional,
        "mana_cost": meta.instance.mana, "timeout": meta.instance.timeout, "position": position,
    }


def start_run(db: Session, slug: str) -> int:
    # the gate lock orders this against a cleanup start; the row lock makes "one running run per challenge" race-safe
    cleanup_service.lock_gate(db)
    if cleanup_service.cleanup_running(db):
        db.rollback()
        raise Conflict("a cleanup or a scenario rebuild is running; publish again when it has finished", code="cleanup_running")
    ch = challenge_repository.get_by_slug_for_update(db, slug)
    if ch is None:
        raise NotFound("challenge not found")
    if publish_run_repository.get_running(db, ch) is not None:
        raise Conflict("a publish is already running for this challenge", code="publish_running")
    run = publish_run_repository.add_running(db, ch)
    db.commit()
    return run.id


def get_run(db: Session, run_id: int) -> dict:
    run = publish_run_repository.get(db, run_id)
    if run is None:
        raise NotFound("publish run not found", code="publish_run_not_found")
    return {"status": run.status, "log": run.log, "created_at": run.created_at, "finished_at": run.finished_at}


def fail_interrupted(db: Session) -> None:
    publish_run_repository.fail_running(db, "api restarted, publish interrupted\n")
    db.commit()


def _write_context(dest: Path, files: dict[str, bytes], service: str, shared: bool = False) -> None:
    prefix = f"services/{service}/"
    if shared:
        clash = sorted(p for p in files if p == f"{prefix}shared" or p.startswith(f"{prefix}shared/"))
        if clash:
            raise ValueError("service shared folder conflicts with the challenge shared folder: " + ", ".join(clash))
        for path, content in files.items():
            if path.startswith("shared/"):
                (dest / path).parent.mkdir(parents=True, exist_ok=True)
                (dest / path).write_bytes(content)
    for path, content in files.items():
        if path.startswith(prefix):
            target = dest / path[len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    # explicit modes: the image must not depend on the api's umask (php-fpm/nginx run as other users)
    dest.chmod(0o755)
    for p in dest.rglob("*"):
        p.chmod(0o755 if p.is_dir() else 0o644)


def run_publish(
    db_factory: Callable[[], Session],
    run_id: int,
    slug: str,
    docker: docker_client.DockerOps,
    ctfd: ctfd_client.CtfdClient,
) -> None:
    masked: list[str] = []  # credential values (raw, URL-quoted, basic-auth) to hide from the run log

    def log(line: str) -> None:
        for secret in masked:
            line = line.replace(secret, "***")
        # shortcut: one commit per line keeps the poller current, batch if build logs get huge
        with db_factory() as s:
            publish_run_repository.append_log(s, run_id, line)
            s.commit()

    def finish(status: str | None, ch_values: dict | None = None) -> None:
        with db_factory() as s:
            if ch_values:
                challenge_repository.update_by_slug(s, slug, ch_values)
            if status:
                publish_run_repository.set_status(s, run_id, status)
            s.commit()

    try:
        with db_factory() as s:  # snapshot: later edits do not affect this run
            ch, meta, files = challenge_service.load_challenge(s, slug)
            snapshot_hash, ctfd_id = challenge_service.current_hash(s, ch), ch.ctfd_id
        settings = get_settings()
        prefix = settings.registry_prefix
        creds = None
        if settings.nexus_env:  # a bad credentials file must not fail a publish that does not use Nexus
            creds = nexus_util.read_credentials(Path(settings.secrets_dir) / "nexus.credentials")  # ValueError never holds secrets
            if creds is None:
                log("note: no Nexus credentials found, using the Nexus URLs without authentication")
            else:
                # the user name stays: masking a short one like "dev" would garble paths such as /dev/null
                forms = {creds[1], quote(creds[1], safe=""), nexus_util.basic_auth(creds)}
                masked.extend(forms)
        proxy_forms = proxy_secret_util.login_forms(settings.upstream_http_proxy)
        proxy_forms |= proxy_secret_util.login_forms(settings.upstream_https_proxy)
        masked.extend(proxy_forms)
        # one pass over both groups: a shorter form must not break up a longer one that contains it
        masked.sort(key=len, reverse=True)
        if proxy_secret_util.has_login(settings.upstream_https_proxy):
            log("proxy URL has a login: challenge builds get no proxy and connect directly")
        images: dict[str, str] = {}
        for svc in meta.services:
            if svc.image:
                dst = mirror_ref(svc.image, prefix)
                if dst != svc.image:
                    log(f"mirroring {svc.image} to {dst}")
                    docker.pull(svc.image, log)
                    docker.tag(svc.image, dst, log)
                    docker.push(dst, log)
                continue
            tag = f"{prefix}/{slug}-{svc.name}:{hash_util.service_hash(files, svc.name, svc.shared)[:12]}"
            log(f"building {tag}")
            with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as sec:
                _write_context(Path(tmp), files, svc.name, svc.shared)
                secrets = nexus_util.write_secrets(Path(sec), settings.nexus_env, creds)
                secrets |= proxy_secret_util.write_secrets(
                    Path(sec), settings.upstream_https_proxy, settings.upstream_no_proxy, settings.git_ssl_no_verify)
                docker.build(Path(tmp), tag, log, secrets, settings.proxy_env)
            docker.push(tag, log)
            images[svc.name] = tag
        scenario_ref, additional = build_additional(meta, images)
        with db_factory() as s:  # re-read: the author may have reordered during the build
            position = challenge_repository.get_by_slug(s, slug).position
        payload = ctfd_payload(meta, scenario_ref, additional, position)
        if ctfd_id is not None:
            log(f"updating CTFd challenge {ctfd_id}")
            try:
                ctfd.update_challenge(ctfd_id, {k: v for k, v in payload.items() if k != "type"})
            except CtfdNotFound:
                log("CTFd challenge is gone, creating a new one")
                ctfd_id = None
        if ctfd_id is None:
            log("creating CTFd challenge")
            ctfd_id = ctfd.create_challenge(payload)
            finish(None, {"ctfd_id": ctfd_id})  # track it now so a later failure cannot orphan it
        ctfd.set_tags(ctfd_id, meta.tags)
        log(f"published as CTFd challenge {ctfd_id}")
        finish("succeeded", {"ctfd_id": ctfd_id, "published_hash": snapshot_hash})
        try:  # the publish already succeeded: a failed position push must not turn it into a failed run
            with db_factory() as s:
                failed = challenge_service.push_positions(s, ctfd)
            if failed:
                raise RuntimeError("CTFd refused the position of: " + ", ".join(failed))
        except Exception as e:
            logger.warning("could not push CTFd positions: %s", e)
            log(f"warning: could not push CTFd positions: {e}")
    except Exception as e:
        log(f"FAILED: {getattr(e, 'detail', None) or e}")
        finish("failed")
