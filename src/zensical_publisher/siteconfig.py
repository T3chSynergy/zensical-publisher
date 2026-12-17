"""``zensical.toml`` für eine Website aus Vorgaben und Eintrag erzeugen.

Reihenfolge: Vorgabedatei (``zensical.defaults_file``) → Werte aus dem Eintrag. Die Pfade
``docs_dir`` und ``site_dir`` setzt immer der Publisher. In Zeichenketten der Vorgaben
werden ``{name}`` und ``{slug}`` ersetzt. Das Blog-Plugin läuft nur in Bereichen mit Blog
(siehe ``blog.py``).
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import tomli_w

from zensical_publisher import blog as blog_plugin
from zensical_publisher.config import Config


class SiteConfigError(Exception):
    """Vorgabedatei fehlt oder ist kein gültiges TOML."""


def load_defaults(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError as exc:
        raise SiteConfigError(f"Vorgabedatei nicht gefunden: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise SiteConfigError(f"Vorgabedatei ist kein gültiges TOML: {path} ({exc})") from exc
    project = data.get("project", {})
    if not isinstance(project, dict):
        raise SiteConfigError(f"[project] in {path} muss eine Tabelle sein")
    return data


def _substitute(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        for key, replacement in mapping.items():
            value = value.replace("{" + key + "}", replacement)
        return value
    if isinstance(value, list):
        return [_substitute(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _substitute(v, mapping) for k, v in value.items()}
    return value


def site_url(base_url: str | None, slug: str) -> str | None:
    if not base_url:
        return None
    return f"{base_url.rstrip('/')}/{slug}/"


def build_site_config(  # noqa: PLR0913 - alles nach * sind benannte Angaben je Website
    config: Config,
    defaults: dict[str, Any],
    *,
    name: str,
    slug: str,
    description: str | None = None,
    blog: bool = False,
    scripts: tuple[str, ...] = (),
    url_path: str | None = None,
) -> dict[str, Any]:
    """``url_path``: Pfad unter ``base_url``, falls nicht der slug (z. B. für die Vorschau)."""
    without_blog, blog_settings = blog_plugin.plugin_config(defaults)
    data: dict[str, Any] = dict(_substitute(without_blog, {"name": name, "slug": slug}))
    project: dict[str, Any] = dict(data.get("project", {}))
    if blog:
        plugins = dict(project.get("plugins", {}))
        plugins["blog"] = blog_settings or {}
        project["plugins"] = plugins
    if scripts:
        project["extra_javascript"] = [*scripts, *project.get("extra_javascript", [])]
    project["site_name"] = name
    if description is not None:
        project["site_description"] = description
    if url := site_url(config.zensical.base_url, url_path or slug):
        project["site_url"] = url
    project["docs_dir"] = "docs"
    project["site_dir"] = "site"
    data["project"] = project
    return data


def write_site_config(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        "# Erzeugt von zensical-publisher. Änderungen hier gehen beim nächsten Lauf verloren.\n"
        + tomli_w.dumps(data),
        encoding="utf-8",
    )
