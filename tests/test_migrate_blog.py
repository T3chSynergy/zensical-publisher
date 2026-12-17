import io
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.migrate_blog import MigrationError, migrate


@pytest.fixture
def alt(tmp_path: Path) -> Path:
    """Bereich mit Blog, wie ihn das Vorgängerprojekt aufbereitet hat."""
    src = tmp_path / "alt"
    write(
        src / "index.md",
        "# Start\n\n<!-- auto-blog-teasers:start -->\n| Datum | Titel |\n| --- | --- |\n"
        "| 2026-04-15 | [A](blog/2026-04/2026-04-15-a.md) |\n<!-- auto-blog-teasers:end -->\n\n"
        "Siehe [A](blog/2026-04/2026-04-15-a.md).\n",
    )
    write(src / "themen" / "seite.md", "# Seite\n\n{{ latest_teasers(12) }}\n")
    write(src / "blog" / "index.md", "# Blog-Archiv\n\n## Monatsarchive\n\n- [2026-04](2026-04/)\n")
    write(src / "blog" / "2026-04" / "index.md", "# 2026-04\n")
    write(src / "blog" / "2026-04" / "2026-04-15-a.md", "# A\n")
    write(src / "blog" / "2026-04.md", "# alt\n")
    write(src / "blog" / "posts" / "2026-04-15-a.md", "# A\n\nKurz.\n\n<!-- more -->\n\nLang.\n")
    write(src / "blog" / "posts" / "b.md", "---\ndate: 2026-03-01\n---\n# B\n")
    write(src / "blog" / "posts" / "ohne.md", "# Ohne\n")
    return src


def test_migration(alt: Path, tmp_path: Path) -> None:
    before = {p: p.read_bytes() for p in alt.rglob("*") if p.is_file()}
    neu = tmp_path / "neu"

    report = migrate(alt, neu)

    assert {p: p.read_bytes() for p in alt.rglob("*") if p.is_file()} == before
    assert not (neu / "blog" / "2026-04").exists()
    assert not (neu / "blog" / "2026-04.md").exists()
    assert (neu / "blog" / "index.md").read_text("utf-8") == "# Blog\n"
    index = (neu / "index.md").read_text("utf-8")
    assert "[Alle Beiträge im Blog](blog/index.md)" in index
    assert "Siehe [A](blog/posts/2026-04-15-a.md)." in index
    assert "auto-blog" not in index
    seite = (neu / "themen" / "seite.md").read_text("utf-8")
    assert "[Alle Beiträge im Blog](../blog/index.md)" in seite
    post = (neu / "blog" / "posts" / "2026-04-15-a.md").read_text("utf-8")
    assert post.startswith("---\ndate: 2026-04-15\n---\n")
    assert any("ohne.md" in w for w in report.warnings)
    assert any("<!-- more -->" in w for w in report.warnings)


def test_ohne_blog_oder_ziel_vorhanden(alt: Path, tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="Kein Blog"):
        migrate(tmp_path / "leer", tmp_path / "x")
    (tmp_path / "x").mkdir()
    with pytest.raises(MigrationError, match="gibt es schon"):
        migrate(alt, tmp_path / "x")


def test_cli(alt: Path, tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(["migrate-blog", str(alt), str(tmp_path / "neu")], out=out)
    assert code == ExitCode.WARNINGS
    assert "Teaser-Liste" in out.getvalue()
