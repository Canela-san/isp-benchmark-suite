"""``config.toml``: the person's choices (docs/plano/05-arquitetura.md, 5.6).

Readable and editable by hand; the app's settings screen writes it. Unknown keys are kept as they
are, missing ones take the defaults below.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ispbench import paths

PROVIDERS = ("cloudflare", "ndt7", "none")


@dataclass(frozen=True, slots=True)
class Config:
    language: str = "pt_BR"
    theme: str = "system"
    provider: str = "cloudflare"
    ndt7_consent: bool = False
    """M-Lab publishes each NDT7 result with the IP address of whoever ran it."""
    trim_route_hops: int = 2
    """Public hops removed from routes in exports: the first ones can point to the region."""


def config_path() -> Path:
    return paths.config_dir() / "config.toml"


def load(path: Path | None = None) -> Config:
    target = path or config_path()
    try:
        data: dict[str, Any] = tomllib.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except OSError, tomllib.TOMLDecodeError, UnicodeDecodeError:
        return Config()
    general = data.get("general", {})
    throughput = data.get("throughput", {})
    export = data.get("export", {})
    provider = str(throughput.get("provider", "cloudflare"))
    return Config(
        language=str(general.get("language", "pt_BR")),
        theme=str(general.get("theme", "system")),
        provider=provider if provider in PROVIDERS else "cloudflare",
        ndt7_consent=bool(throughput.get("ndt7_consent", False)),
        trim_route_hops=max(0, int(export.get("trim_route_hops", 2))),
    )
