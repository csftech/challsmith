import json
import os
import sys
import tempfile
from pathlib import Path

# Docker hands out 172.17 to 172.31 first and then starts on 192.168.0.0/16,
# which the host firewall lets instances reach. Keep the pools inside 172.16.0.0/12.
POOLS = [{"base": "172.16.0.0/12", "size": 24}]


def with_address_pools(config: dict) -> dict:
    return {**config, "default-address-pools": POOLS}


def update(path: Path) -> bool:
    old_text = path.read_text(encoding="utf-8") if path.exists() else "{}"
    new_text = json.dumps(with_address_pools(json.loads(old_text)), indent=2) + "\n"
    if path.exists() and old_text == new_text:
        return False
    # write beside the target so os.replace stays on one filesystem
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
        temp_file.write(new_text)
    os.chmod(temp_name, 0o644)
    os.replace(temp_name, path)
    return True


def main() -> int:
    path = Path(sys.argv[1])
    try:
        changed = update(path)
    except json.JSONDecodeError as error:
        print(f"{path} is not valid JSON: {error}", file=sys.stderr)
        return 2
    print("changed" if changed else "unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
