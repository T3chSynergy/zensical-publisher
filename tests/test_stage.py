import hashlib
import os
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.config import DEFAULT_IGNORE
from zensical_publisher.stage import StageError, is_ignored, stage


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(p.relative_to(root).as_posix().encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def test_kopiert_gefiltert_und_quelle_bleibt_unberuehrt(source: Path, tmp_path: Path) -> None:
    before = tree_hash(source)
    target = tmp_path / "work" / "docs"
    write(target / "alt.md", "von früher")
    result = stage(source, target, DEFAULT_IGNORE)
    files = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert files == ["grundlagen/anhang.pdf", "grundlagen/seite.md", "index.md"]
    assert result.files == 3
    assert tree_hash(source) == before


@pytest.mark.parametrize(
    ("name", "ignoriert"),
    [(".Obsidian", True), ("~$Antrag.docx", True), ("THUMBS.DB", True), ("seite.md", False)],
)
def test_muster_ohne_gross_klein(name: str, ignoriert: bool) -> None:
    assert is_ignored(name, DEFAULT_IGNORE) is ignoriert


@pytest.mark.skipif(os.name == "nt", reason="Symlinks brauchen unter Windows Sonderrechte")
def test_verknuepfungen_werden_nicht_verfolgt(source: Path, tmp_path: Path) -> None:
    geheim = write(tmp_path / "geheim" / "intern.md", "nicht veröffentlichen")
    (source / "link-ordner").symlink_to(geheim.parent, target_is_directory=True)
    (source / "link.md").symlink_to(geheim)
    result = stage(source, tmp_path / "work", ())
    assert sorted(result.skipped_links) == ["link-ordner", "link.md"]
    assert not any("intern" in p.name for p in (tmp_path / "work").rglob("*"))


def test_quelle_fehlt_oder_leer(tmp_path: Path) -> None:
    with pytest.raises(StageError, match="nicht erreichbar"):
        stage(tmp_path / "fehlt", tmp_path / "work", ())
    write(tmp_path / "leer" / ".obsidian" / "app.json", "{}")
    with pytest.raises(StageError, match="leer"):
        stage(tmp_path / "leer", tmp_path / "work", DEFAULT_IGNORE)


def test_web_config_der_autoren_wird_nicht_uebernommen(source: Path, tmp_path: Path) -> None:
    write(source / "grundlagen" / "Web.Config", "<configuration/>")
    result = stage(source, tmp_path / "work", ())
    assert result.blocked == ["grundlagen/Web.Config"]
    assert not (tmp_path / "work" / "grundlagen" / "Web.Config").exists()
