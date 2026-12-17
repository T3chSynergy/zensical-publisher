"""Konfiguration ``config.yaml`` laden und prüfen.

Relative Pfade gelten relativ zum Ordner der Konfigurationsdatei. Die Datei enthält
keine Geheimnisse. Aufbau und Regeln: docs/architecture.md.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$"
RESERVED_SLUGS = frozenset({"_releases", "_vorschau", "assets", "search"})
DEFAULT_IGNORE = (".obsidian", ".trash", ".git", "*.tmp", "~$*", "Thumbs.db", "desktop.ini")


class ConfigError(Exception):
    """Konfiguration fehlt, ist kein gültiges YAML oder verletzt eine Regel."""


class Mode(StrEnum):
    FOLDER = "folder"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ZensicalSettings(_Strict):
    defaults_file: Path | None = None
    """TOML-Datei mit Vorgaben für alle Websites (Abschnitt ``[project]`` wie zensical.toml)."""
    base_url: str | None = None
    """Adresse der IIS-Site; ``site_url`` einer Website ist ``base_url/slug/``."""


class PublishSettings(_Strict):
    root: Path
    """Wurzel der IIS-Site, darunter je Website ein Ordner ``<slug>``."""
    releases_dir: str = "_releases"
    keep_releases: Annotated[int, Field(ge=1, le=50)] = 3
    """Wie viele frühere Versionen je Website für ein Rollback liegen bleiben."""


class RuntimeSettings(_Strict):
    work_dir: Path = Path("work")
    """Arbeitsordner für Kopie der Quelle und Build (wird bei jedem Lauf neu befüllt)."""


class Defaults(_Strict):
    ignore: tuple[str, ...] = DEFAULT_IGNORE
    """Datei- und Ordnernamen (``*``, ``?``), die nicht mitveröffentlicht werden."""
    max_delete_ratio: Annotated[float, Field(ge=0, le=1)] = 0.3
    delete_guard_min_files: Annotated[int, Field(ge=0)] = 10
    strict: bool = False
    """``true``: Warnungen von Zensical (z. B. tote Links) verhindern die Veröffentlichung."""


class SiteEntry(_Strict):
    name: Annotated[str, Field(min_length=1)]
    """Titel der Website (``site_name``)."""
    path: Path
    """Quellordner auf dem Fileserver."""
    mode: Mode = Mode.FOLDER
    slug: Annotated[str, Field(pattern=SLUG_PATTERN)]
    """Ordner- und URL-Name der Website unter der IIS-Site."""
    description: str | None = None
    ignore: tuple[str, ...] | None = None
    max_delete_ratio: Annotated[float, Field(ge=0, le=1)] | None = None
    delete_guard_min_files: Annotated[int, Field(ge=0)] | None = None
    strict: bool | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _slug_not_reserved(self) -> Self:
        if self.slug in RESERVED_SLUGS:
            raise ValueError(f"slug '{self.slug}' ist reserviert")
        return self


class Config(_Strict):
    zensical: ZensicalSettings = ZensicalSettings()
    publish: PublishSettings
    runtime: RuntimeSettings = RuntimeSettings()
    defaults: Defaults = Defaults()
    sites: tuple[SiteEntry, ...] = ()

    @model_validator(mode="after")
    def _check_sites(self) -> Self:
        seen_slugs: dict[str, str] = {}
        seen_names: set[str] = set()
        for site in self.sites:
            if site.slug in seen_slugs:
                raise ValueError(
                    f"slug '{site.slug}' doppelt ('{seen_slugs[site.slug]}' und '{site.name}')"
                )
            seen_slugs[site.slug] = site.name
            if site.name.casefold() in seen_names:
                raise ValueError(f"name '{site.name}' doppelt")
            seen_names.add(site.name.casefold())
        if self.publish.releases_dir in seen_slugs:
            raise ValueError(f"slug '{self.publish.releases_dir}' ist der Ordner für Versionen")
        paths = [(s.name, _norm(s.path)) for s in self.sites]
        for i, (name_a, path_a) in enumerate(paths):
            for name_b, path_b in paths[i + 1 :]:
                if _overlaps(path_a, path_b):
                    raise ValueError(
                        f"Quellordner von '{name_a}' und '{name_b}' überschneiden sich"
                    )
        return self

    def site_value(self, site: SiteEntry, field: str) -> Any:
        """Wert eines Eintrags, sonst die Vorgabe aus ``defaults``."""
        value = getattr(site, field)
        return getattr(self.defaults, field) if value is None else value


def _norm(path: Path) -> str:
    return str(path).replace("\\", "/").rstrip("/").casefold() + "/"


def _overlaps(a: str, b: str) -> bool:
    return a.startswith(b) or b.startswith(a)


def _resolve(base: Path, path: Path) -> Path:
    return path if path.is_absolute() or str(path).startswith("\\\\") else base / path


def _format_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(Datei)"
        msg = re.sub(r"^Value error, ", "", err["msg"])
        lines.append(f"  {loc}: {msg}")
    return "\n".join(lines)


def parse_config(data: object, base_dir: Path) -> Config:
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("Die Konfiguration muss ein YAML-Objekt (Schlüssel: Wert) sein.")
    try:
        config = Config.model_validate(data)
    except ValidationError as exc:
        raise ConfigError("Konfiguration fehlerhaft:\n" + _format_error(exc)) from exc
    defaults_file = config.zensical.defaults_file
    return config.model_copy(
        update={
            "zensical": config.zensical.model_copy(
                update={
                    "defaults_file": _resolve(base_dir, defaults_file) if defaults_file else None
                }
            ),
            "publish": config.publish.model_copy(
                update={"root": _resolve(base_dir, config.publish.root)}
            ),
            "runtime": RuntimeSettings(work_dir=_resolve(base_dir, config.runtime.work_dir)),
            "sites": tuple(
                s.model_copy(update={"path": _resolve(base_dir, s.path)}) for s in config.sites
            ),
        }
    )


def load_config(path: Path) -> Config:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"Konfiguration nicht gefunden: {path}") from exc
    except OSError as exc:
        raise ConfigError(f"Konfiguration nicht lesbar: {path} ({exc})") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Konfiguration ist kein gültiges YAML: {exc}") from exc
    return parse_config(data, path.parent.resolve())
