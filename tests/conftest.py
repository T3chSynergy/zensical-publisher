from pathlib import Path

import pytest


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Kleiner Quellordner wie von Autoren gepflegt (Obsidian-Ordner inklusive)."""
    src = tmp_path / "quelle"
    write(src / "index.md", "# Start\n\n[Unterseite](grundlagen/seite.md)\n")
    write(src / "grundlagen" / "seite.md", "# Seite\n\nÄußerst schön.\n")
    write(src / "grundlagen" / "anhang.pdf", "%PDF-1.4 Beispiel")
    write(src / ".obsidian" / "app.json", '{"useMarkdownLinks": true, "newLinkFormat": "relative"}')
    write(src / "notiz.tmp", "Zwischenstand")
    return src
