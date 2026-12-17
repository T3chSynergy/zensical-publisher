from pathlib import Path

from tests.conftest import write
from zensical_publisher.mermaid import install, uses_mermaid, version_key


def test_erkennt_diagramme(tmp_path: Path) -> None:
    write(tmp_path / "a.md", "# A\n\n```python\nx\n```\n")
    assert not uses_mermaid(tmp_path)
    write(tmp_path / "sub" / "b.md", "# B\n\n> ```mermaid\n> graph LR\n> ```\n")
    assert uses_mermaid(tmp_path)


def test_kopiert_bibliothek(tmp_path: Path) -> None:
    script = write(tmp_path / "mermaid.min.js", "window.mermaid = {};")
    rel = install(tmp_path / "docs", script)
    assert rel == "_zensical-publisher/mermaid.min.js"
    assert (tmp_path / "docs" / rel).read_text("utf-8") == "window.mermaid = {};"
    assert version_key(None) == ""
    assert version_key(tmp_path / "fehlt.js") == "fehlt"
    assert version_key(script).startswith("20|")
