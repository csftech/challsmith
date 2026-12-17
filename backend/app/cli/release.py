"""python -m app.cli.release (--git URL [--branch main] [--dir challenges] | --archive -): what release.sh runs on
Alpine, which has no web app. Makes CTFd match a Git repository, or a backup archive read from stdin: imports every
challenge of it, its version winning wherever the two differ, and deletes the challenges it does not have; publishes
every challenge; runs the pre-release cleanup (same as POST /cleanup) once all of them are published; then prints a
summary, with the end of the log of each failed publish above it. A private repository takes its login from
CHALLSMITH_GIT_USER and CHALLSMITH_GIT_TOKEN. Exit code: 0 when everything is published and cleaned up, 1 otherwise, 2
for bad arguments."""
import argparse
import os
import sys

from sqlalchemy.orm import Session

from app.clients import chall_manager_client, ctfd_client, docker_client, registry_client
from app.core.config import get_settings
from app.core.db import get_engine
from app.services import network_service, release_service, sync_service


def _say(line: str) -> None:
    # compose exec gives Python a pipe, which it would otherwise fill before anything shows
    print(line, flush=True)


def _arguments(argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m app.cli.release")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--git", metavar="URL", help="import the challenges of this Git repository")
    source.add_argument("--archive", metavar="-", choices=["-"], help="import the backup archive read from stdin")
    ap.add_argument("--branch", help="the branch of --git (default: main)")
    ap.add_argument("--dir", help="the folder of the challenges in --git (default: challenges)")
    args = ap.parse_args(argv)
    if args.git is None and (args.branch is not None or args.dir is not None):
        ap.error("--branch and --dir go with --git")
    # the defaults only now, so that the check above sees what was given
    if args.branch is None:
        args.branch = "main"
    if args.dir is None:
        args.dir = "challenges"
    return args


def _challenges(count: int) -> str:
    return "1 challenge" if count == 1 else f"{count} challenges"


def _logs(result: dict) -> list[str]:
    """The end of the publish log of each challenge that failed to publish, a paragraph each."""
    lines = []
    for item in result["published"] or []:
        if item["log"]:
            lines.append(f"The end of the publish log of {item['slug']}:")
            lines += [f"    {line}" for line in item["log"]]
            lines.append("")
    return lines


def _problems(result: dict) -> list[str]:
    """The lines above the summary: each challenge that stopped the release with its reason, then why a step stopped."""
    lines = []
    if result["invalid"]:
        lines.append("Invalid challenges, so nothing was imported:")
        lines += [f"  {slug}: {reason}" for slug, reason in sorted(result["invalid"].items())]
    failed = [item for item in result["published"] or [] if item["status"] not in release_service.PUBLISHED]
    if failed:
        lines.append("Challenges that were not published:")
        lines += [f"  {item['slug']}: {item['note'] or item['status']}" for item in failed]
    if result["error"]:
        lines.append(result["error"])
    return lines


def _summary(result: dict) -> list[str]:
    items = result["published"]
    if result["invalid"]:
        imported = "nothing (invalid challenges above)"
        removed = "nothing"
    else:
        imported = _challenges(len(result["imported"]))
        removed = "failed" if result["removed"] is None else _challenges(len(result["removed"]))
    if items is None:
        # skipped when an earlier step stopped the release, failed when publishing itself stopped
        published = "skipped" if result["invalid"] or result["removed"] is None else "failed"
    else:
        done = sum(item["status"] in release_service.PUBLISHED for item in items)
        published = f"{done} of {len(items)}"
    if result["cleanup"] is not None:
        cleanup = "done"
    elif items is not None and result["error"]:
        cleanup = "failed"  # publishing ended, so the error is the cleanup's
    else:
        cleanup = "skipped"
    host_ip = network_service.get_network()["host_ip"]
    rows = [
        ("source", result["source"]),
        ("imported", imported),
        ("removed", removed),
        ("published", published),
        ("cleanup", cleanup),
        ("CTFd", f"http://{host_ip or '<VM-IP>'}:8000"),
        ("result", "OK" if result["cleanup"] is not None else "FAILED"),
    ]
    return ["Summary", *(f"  {name:<10} {value}" for name, value in rows)]


def main(argv=None) -> int:
    args = _arguments(argv)
    # out of the environment, which the commands the release starts (docker's among them) would inherit; GitRepo gives
    # them to git itself
    user = os.environ.pop("CHALLSMITH_GIT_USER", "")
    token = os.environ.pop("CHALLSMITH_GIT_TOKEN", "") or None
    s = get_settings()
    cm = registry = None
    try:
        with Session(get_engine()) as db:
            if args.git is not None:
                imported = release_service.import_git(db, args.git, args.branch, args.dir, user, token)
            else:
                imported = release_service.import_archive(db, sys.stdin.buffer.read(sync_service.MAX_UPLOAD + 1))
        cm = chall_manager_client.ChallManager(s.chall_manager_url)
        registry = registry_client.RegistryClient(s.registry_url)
        ctfd = ctfd_client.CtfdClient(s.ctfd_url, s.ctfd_admin_name, s.ctfd_admin_password)
        result = release_service.release(lambda: Session(get_engine()), imported, docker_client.DockerOps(), ctfd, cm,
                                         registry, _say)
    except KeyboardInterrupt:
        print("release interrupted", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"release failed: {e}", file=sys.stderr)
        return 1
    finally:
        for c in (cm, registry):
            if c is not None:
                c.close()
    _say("")
    for line in _logs(result) + _problems(result) + _summary(result):
        _say(line)
    return 0 if result["cleanup"] is not None else 1


if __name__ == "__main__":
    sys.exit(main())
