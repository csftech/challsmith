"""python -m app.cli.scenarios: rebuild and push the scenarios (same as POST /scenarios/rebuild)."""
import sys

from sqlalchemy.orm import Session

from app.clients import docker_client, registry_client
from app.core.config import get_settings
from app.core.db import get_engine
from app.services import scenario_service


def main() -> int:
    registry = None
    try:
        registry = registry_client.RegistryClient(get_settings().registry_url)
        with Session(get_engine()) as db:
            print(scenario_service.rebuild(db, docker_client.DockerOps(), registry, print))
    except Exception as e:
        print(f"scenario rebuild failed: {e}", file=sys.stderr)
        return 1
    finally:
        if registry is not None:
            registry.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
