"""Turn off Firefox's network change detection on this VM, through the enterprise policy file.

Starting an instance creates Docker networks and interfaces on the VM. Firefox takes that for a change of network
and closes every connection that then gets no data for 5 seconds, so CTFd's launch request, which waits without
data until the instance is up, is cut and the page shows no link. The VM's own network never changes, so the
detection is not needed here. Other policies and preferences in the file are kept.
"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

PREFERENCE = "network.notify.changed"
SETTING = {"Value": False, "Status": "locked"}


def with_preference(config) -> dict:
    policies = config.get("policies", {}) if isinstance(config, dict) else None
    preferences = policies.get("Preferences", {}) if isinstance(policies, dict) else None
    if not isinstance(preferences, dict):
        raise ValueError('expected {"policies": {"Preferences": {...}}}')
    return {**config, "policies": {**policies, "Preferences": {**preferences, PREFERENCE: SETTING}}}


def update(path: Path) -> bool:
    old_text = path.read_text(encoding="utf-8") if path.exists() else "{}"
    new_text = json.dumps(with_preference(json.loads(old_text)), indent=2) + "\n"
    if path.exists() and old_text == new_text:
        return False
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    # write beside the target so os.replace stays on one filesystem
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
        temp_file.write(new_text)
    os.chmod(temp_name, mode)
    os.replace(temp_name, path)
    return True


def main() -> int:
    path = Path(sys.argv[1])
    try:
        changed = update(path)
    except json.JSONDecodeError as error:
        print(f"{path} is not valid JSON: {error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"{path} was left unchanged: {error}", file=sys.stderr)
        return 2
    print("changed" if changed else "unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
