import os
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.config import Config, parse_config
from zensical_publisher.discovery import discover, slugify


def config(tmp_path: Path, **entry: object) -> Config:
    site = {"name": "Technik – {subfolder}", "path": "technik", "mode": "subfolders"} | entry
    return parse_config({"publish": {"root": "web"}, "sites": [site]}, tmp_path)


def test_slugify() -> None:
    assert slugify("Anlage Ä/Süd (2026)") == "anlage-ae-sued-2026"
    assert slugify("  --Groß--  ") == "gross"


def test_unterordner_werden_websites(tmp_path: Path) -> None:
    for name in ["Anlage A", "Anlage B", "_Archiv", ".obsidian"]:
        write(tmp_path / "technik" / name / "index.md", "# x")
    write(tmp_path / "technik" / "datei.md", "# keine Website")
    cfg = config(tmp_path, exclude=["_arch*"])
    targets, problems = discover(cfg, list(cfg.sites))
    assert [(t.name, t.slug) for t in targets] == [
        ("Technik – Anlage A", "anlage-a"),
        ("Technik – Anlage B", "anlage-b"),
    ]
    assert problems == []


def test_slug_vorlage_und_doppelte(tmp_path: Path) -> None:
    for name in ["Ä-Team", "Ae Team", "B"]:
        write(tmp_path / "technik" / name / "index.md", "# x")
    cfg = config(tmp_path, slug="tech-{subfolder}")
    targets, problems = discover(cfg, list(cfg.sites))
    assert [t.slug for t in targets] == ["tech-b"]
    assert sorted(p.label for p in problems) == ["Technik – Ae Team", "Technik – Ä-Team"]
    assert all("doppelt" in p.message for p in problems)


@pytest.mark.skipif(os.name == "nt", reason="Symlinks brauchen unter Windows Sonderrechte")
def test_verknuepfte_unterordner_werden_ignoriert(tmp_path: Path) -> None:
    write(tmp_path / "anderswo" / "index.md", "# x")
    (tmp_path / "technik").mkdir()
    (tmp_path / "technik" / "link").symlink_to(tmp_path / "anderswo", target_is_directory=True)
    cfg = config(tmp_path)
    assert discover(cfg, list(cfg.sites)) == ([], [])


def test_quelle_nicht_erreichbar(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    targets, problems = discover(cfg, list(cfg.sites))
    assert targets == []
    assert "nicht erreichbar" in problems[0].message
