import io
from datetime import date
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.obsidian import check_settings
from zensical_publisher.scaffold import ScaffoldError, create_area, template_files


def test_vorlage_ist_vollstaendig() -> None:
    names = [rel for rel, _ in template_files()]
    assert "index.md" in names
    assert ".obsidian/app.json" in names
    assert "hilfe/6-blog.md" in names


def test_neuer_bereich(tmp_path: Path) -> None:
    target = tmp_path / "Vertrieb Süd"
    created = create_area(target, "Vertrieb Süd")
    assert created.slug == "vertrieb-sued"
    assert (target / "index.md").read_text("utf-8").startswith("# Vertrieb Süd\n")
    assert check_settings(target) == []
    assert not (target / "blog").exists()
    # {name} wird nur in index.md ersetzt, Beispiele mit {pdf,docx} bleiben
    assert "{pdf,docx}" in (target / "hilfe" / "5-dateien-und-listen.md").read_text("utf-8")


def test_neuer_bereich_mit_blog(tmp_path: Path) -> None:
    create_area(tmp_path / "b", "B", blog=True, today=date(2026, 4, 15))
    assert (tmp_path / "b" / "blog" / "index.md").is_file()
    assert (tmp_path / "b" / "blog" / "posts" / "2026-04-15-der-blog-ist-da.md").is_file()


def test_ueberschreibt_nichts(tmp_path: Path) -> None:
    write(tmp_path / "voll" / "x.md", "# X\n")
    with pytest.raises(ScaffoldError, match="nicht leer"):
        create_area(tmp_path / "voll", "X")
    (tmp_path / "leer").mkdir()
    create_area(tmp_path / "leer", "Leer")


def test_cli_new(tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(["new", str(tmp_path / "neu"), "--name", "Neu"], out=out)
    assert code == ExitCode.OK
    assert "slug: neu" in out.getvalue()
    out = io.StringIO()
    assert main(["new", str(tmp_path / "neu"), "--name", "Neu"], out=out) == ExitCode.ABORTED
    assert "Fehler:" in out.getvalue()
