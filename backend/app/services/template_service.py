from pathlib import Path

import yaml
from pydantic import BaseModel

from app.schemas import challenge_schema
from app.core.config import get_settings


class TemplateInfo(BaseModel):
    name: str
    description: str
    scenario: str


def _dir(name: str) -> Path:
    root = Path(get_settings().templates_dir)
    path = root / name
    # name comes from the request: only real child directories of the templates dir count
    if name not in {p.name for p in root.iterdir()} or not (path / "template.yml").is_file():
        raise KeyError(name)
    return path


def _spec(path: Path) -> dict:
    return yaml.safe_load((path / "template.yml").read_text(encoding="utf-8"))


def list_templates() -> list[TemplateInfo]:
    root = Path(get_settings().templates_dir)
    return [
        TemplateInfo(name=p.name, description=s["description"], scenario=s["scenario"])
        for p in sorted(root.iterdir())
        if (p / "template.yml").is_file()
        for s in [_spec(p)]
    ]


def instantiate(name: str, slug: str, title: str, flag_prefix: str, value: int,
                category: str) -> tuple[challenge_schema.ChallengeMeta, dict[str, bytes]]:
    path = _dir(name)
    spec = _spec(path)
    meta = challenge_schema.ChallengeMeta(
        slug=slug,
        name=title,
        category=category,
        value=value,
        template=name,
        scenario=spec["scenario"],
        flag=slug.replace("-", "_"),
        flag_prefix=flag_prefix,
        protocol=spec.get("protocol", "http"),
        instance=challenge_schema.InstanceSpec(**spec.get("instance", {})),
        services=[challenge_schema.ServiceSpec(**s) for s in spec["services"]],
    )
    files = {
        # a top-level shared/ is the challenge's shared folder, everything else is a service folder
        (rel if rel.startswith("shared/") else "services/" + rel): f.read_bytes()
        for f in sorted(path.rglob("*"))
        if f.is_file() and (rel := f.relative_to(path).as_posix()) != "template.yml"
    }
    return meta, files
