import posixpath
import re
from bisect import bisect_left
from collections.abc import Iterable
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
SERVICE_RE = re.compile(r"^[a-z0-9-]+$")
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$")
RESERVED_SLUGS = {"order"}  # would collide with PUT /challenges/order
FLAG_PREFIX_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MEMORY_RE = re.compile(r"^\d+[mg]$")
MOUNT_PATH_RE = re.compile(r"^(/[A-Za-z0-9._-]+)+$")
MAX_PATH_BYTES = 1024
MAX_SEGMENT_BYTES = 255
MAX_DEPTH = 32
BAD_PATH_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")  # control and bidi characters


class ServiceSpec(BaseModel):
    name: str
    port: int | None = None
    entry: bool = False
    image: str | None = None
    env: dict[str, str] = {}
    shared: bool = False
    # "<service>:<absolute path>[:ro|:rw]"; read-only unless :rw ("ro" is the default, stored without the suffix)
    mount: str | None = None

    @model_validator(mode="after")
    def _shared(self):
        if self.shared and self.image:
            raise ValueError(f"service {self.name!r}: shared is only for services without image")
        return self

    @field_validator("image")
    @classmethod
    def _image(cls, v: str | None) -> str | None:
        if v is not None and not IMAGE_RE.fullmatch(v):
            raise ValueError(f"image {v!r} must match {IMAGE_RE.pattern}")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not SERVICE_RE.fullmatch(v):
            raise ValueError(f"service name {v!r} must match {SERVICE_RE.pattern}")
        return v

    @field_validator("mount")
    @classmethod
    def _mount(cls, v: str | None) -> str | None:
        if v is not None:
            parts = v.split(":")
            source = parts[0]
            path = parts[1] if len(parts) > 1 else ""
            mode = parts[2] if len(parts) == 3 else "ro"
            if (len(parts) not in (2, 3) or mode not in ("ro", "rw")
                    or not SERVICE_RE.fullmatch(source) or not MOUNT_PATH_RE.fullmatch(path)
                    or posixpath.normpath(path) != path or ".." in v):
                raise ValueError(f"mount {v!r} must be <service>:<clean absolute path>[:ro|:rw], e.g. php:/app"
                                 " (letters, digits, . _ - and /, no trailing /, no . segments, no ..)")
            if mode == "ro":
                return f"{source}:{path}"
        return v


class InstanceSpec(BaseModel):
    timeout: int = Field(600, gt=0)  # seconds an instance lives
    mana: int = Field(0, ge=0)  # 0 = free; only counts when CM_MANA_TOTAL > 0
    memory: str = "256m"
    cpus: str = "0.5"

    @field_validator("memory")
    @classmethod
    def _memory(cls, v: str) -> str:
        if not MEMORY_RE.fullmatch(v):
            raise ValueError(f"memory {v!r} must match {MEMORY_RE.pattern}")
        return v


class ChallengeMeta(BaseModel):
    # field order is the output order of challenge.yml
    slug: str
    name: str
    category: str
    tags: list[str] = []
    description: str = ""
    value: int = Field(gt=0)
    template: str | None = None
    scenario: Literal["single", "multi"]
    flag: str
    flag_prefix: str = "CTF"
    protocol: Literal["http", "tcp"] = "http"
    instance: InstanceSpec = InstanceSpec()
    services: list[ServiceSpec]
    visible: bool = True

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.fullmatch(v):
            raise ValueError(f"slug {v!r} must match {SLUG_RE.pattern}")
        return v

    @field_validator("flag_prefix")
    @classmethod
    def _flag_prefix(cls, v: str, info: ValidationInfo) -> str:
        if info.context and info.context.get("stored"):
            return v  # stored challenges predate the rule; the editor can still open and repair them
        if not FLAG_PREFIX_RE.fullmatch(v):
            raise ValueError(f"flag_prefix {v!r} must match {FLAG_PREFIX_RE.pattern}")
        return v

    @model_validator(mode="after")
    def _services(self):
        names = [s.name for s in self.services]
        if len(set(names)) != len(names):
            raise ValueError("services: names must be unique")
        entries = [s for s in self.services if s.entry]
        if len(entries) != 1 or entries[0].port is None:
            raise ValueError("services: exactly one entry service with a port is required")
        if self.scenario == "single" and (len(self.services) != 1 or self.services[0].image):
            raise ValueError("services: single scenario needs exactly one service built from a folder")
        by_name = {s.name: s for s in self.services}
        for s in self.services:
            if s.mount is None:
                continue
            source = s.mount.split(":", 1)[0]
            if self.scenario != "multi":
                raise ValueError(f"service {s.name!r}: mount needs the multi scenario")
            if source == s.name or source not in by_name:
                raise ValueError(f"service {s.name!r}: mount source {source!r} must be another service")
            if by_name[source].mount is not None:
                raise ValueError(f"service {s.name!r}: mount source {source!r} must not mount anything itself")
        return self


def dump_challenge_yml(meta: ChallengeMeta) -> bytes:
    d = meta.model_dump(mode="json")
    if d["template"] is None:
        del d["template"]
    for s in d["services"]:
        for key in ("port", "image"):
            if s[key] is None:
                del s[key]
        if not s["env"]:
            del s["env"]
        if not s["shared"]:
            del s["shared"]
        if s["mount"] is None:
            del s["mount"]
    return yaml.safe_dump(d, sort_keys=False, allow_unicode=True, default_flow_style=False).encode()


def parse_challenge_yml(data: bytes, *, stored: bool = False) -> ChallengeMeta:
    try:
        raw = yaml.safe_load(data)
    except yaml.YAMLError as e:
        raise ValueError(f"challenge.yml: invalid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise ValueError("challenge.yml: top level must be a mapping")
    return ChallengeMeta.model_validate(raw, context={"stored": stored})


def safe_relpath(path: str, *, limits: bool = True) -> str:
    """Structural checks and normalisation; `limits` adds the size and character limits (for paths being created)."""
    if not path or "\\" in path or "\0" in path or path.startswith("/"):
        raise ValueError(f"unsafe path: {path!r}")
    if ".." in path.split("/"):
        raise ValueError(f"unsafe path: {path!r}")
    norm = posixpath.normpath(path)
    if norm == ".":
        raise ValueError(f"unsafe path: {path!r}")
    segs = norm.split("/")
    if limits and (
        len(norm.encode()) > MAX_PATH_BYTES
        or len(segs) > MAX_DEPTH
        or any(len(g.encode()) > MAX_SEGMENT_BYTES for g in segs)
        or BAD_PATH_CHARS_RE.search(norm)
    ):
        raise ValueError(f"unsafe path: {path[:80]!r}")
    return norm


def path_clashes(paths: Iterable[str]) -> list[str]:
    """Sorted paths that are also a folder prefix of another path in the set."""
    ps = sorted(set(paths))
    out = []
    for p in ps:
        i = bisect_left(ps, p + "/")
        if i < len(ps) and ps[i].startswith(p + "/"):
            out.append(p)
    return out


def to_folder(meta: ChallengeMeta, files: dict[str, bytes]) -> dict[str, bytes]:
    folder = {safe_relpath(p, limits=False): b for p, b in files.items()}  # export never re-validates stored data
    if "challenge.yml" in folder:
        raise ValueError("files must not contain challenge.yml")
    folder["challenge.yml"] = dump_challenge_yml(meta)
    return folder


def from_folder(
    folder: dict[str, bytes], *, limits: bool = True, stored: bool = False
) -> tuple[ChallengeMeta, dict[str, bytes]]:
    if "challenge.yml" not in folder:
        raise ValueError("challenge.yml is missing")
    meta = parse_challenge_yml(folder["challenge.yml"], stored=stored)
    files = {safe_relpath(p, limits=limits): b for p, b in folder.items() if p != "challenge.yml"}
    if limits and (clashes := path_clashes(files)):
        raise ValueError(f"{clashes[0]!r} is both a file and a folder")
    return meta, files


class NewChallenge(BaseModel):
    slug: str
    template: str
    name: str
