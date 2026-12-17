import tomllib
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.config import parse_config
from zensical_publisher.siteconfig import (
    SiteConfigError,
    build_site_config,
    load_defaults,
    write_site_config,
)

DEFAULTS = """\
[project]
site_name = "wird überschrieben"
site_description = "Dokumentation für {name}"
copyright = "FIRMA"
docs_dir = "anders"
extra_css = ["stylesheets/{slug}.css"]

[project.theme]
language = "de"
font = false
"""


def test_vorgaben_eintrag_und_pfade(tmp_path: Path) -> None:
    write(tmp_path / "zensical.defaults.toml", DEFAULTS)
    cfg = parse_config(
        {
            "zensical": {
                "defaults_file": "zensical.defaults.toml",
                "base_url": "https://wissen.firma.local/",
            },
            "publish": {"root": "web"},
            "sites": [{"name": "Vertrieb", "path": "q", "slug": "vertrieb"}],
        },
        tmp_path,
    )
    data = build_site_config(
        cfg, load_defaults(cfg.zensical.defaults_file), name="Vertrieb", slug="vertrieb"
    )
    target = tmp_path / "zensical.toml"
    write_site_config(target, data)
    project = tomllib.loads(target.read_text(encoding="utf-8"))["project"]
    assert project["site_name"] == "Vertrieb"
    assert project["site_description"] == "Dokumentation für Vertrieb"
    assert project["site_url"] == "https://wissen.firma.local/vertrieb/"
    assert project["docs_dir"] == "docs"
    assert project["site_dir"] == "site"
    assert project["extra_css"] == ["stylesheets/vertrieb.css"]
    assert project["theme"] == {"language": "de", "font": False}


def test_beschreibung_aus_eintrag(tmp_path: Path) -> None:
    cfg = parse_config(
        {
            "publish": {"root": "web"},
            "sites": [{"name": "A", "path": "q", "slug": "a", "description": "Handbuch"}],
        },
        tmp_path,
    )
    project = build_site_config(cfg, {}, name="A", slug="a", description="Handbuch")["project"]
    assert project["site_description"] == "Handbuch"
    assert "site_url" not in project


def test_vorgabedatei_fehlerhaft(tmp_path: Path) -> None:
    with pytest.raises(SiteConfigError, match="nicht gefunden"):
        load_defaults(tmp_path / "fehlt.toml")
    with pytest.raises(SiteConfigError, match="TOML"):
        load_defaults(write(tmp_path / "x.toml", "[project\n"))
    with pytest.raises(SiteConfigError, match="Tabelle"):
        load_defaults(write(tmp_path / "y.toml", 'project = "x"\n'))


def test_beispielvorgaben_sind_gueltig() -> None:
    root = Path(__file__).resolve().parents[1]
    data = load_defaults(root / "zensical.defaults.example.toml")
    assert data["project"]["theme"]["font"] is False


def test_blog_plugin_nur_mit_blog(tmp_path: Path) -> None:
    config = parse_config({"publish": {"root": "web"}}, tmp_path)
    defaults = {"project": {"plugins": {"blog": {"post_date_format": "long"}}}}
    ohne = build_site_config(config, defaults, name="A", slug="a")
    assert "plugins" not in ohne["project"]
    mit = build_site_config(config, defaults, name="A", slug="a", blog=True)
    assert mit["project"]["plugins"] == {"blog": {"post_date_format": "long"}}
    assert build_site_config(config, {}, name="A", slug="a", blog=True)["project"]["plugins"] == {
        "blog": {}
    }


def test_skripte_vor_vorgaben(tmp_path: Path) -> None:
    config = parse_config({"publish": {"root": "web"}}, tmp_path)
    defaults = {"project": {"extra_javascript": ["eigen.js"]}}
    data = build_site_config(config, defaults, name="A", slug="a", scripts=("m.js",))
    assert data["project"]["extra_javascript"] == ["m.js", "eigen.js"]
