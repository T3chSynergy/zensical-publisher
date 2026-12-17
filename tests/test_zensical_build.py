"""Probebau: Die gepinnte Zensical-Version baut eine kleine Website.

Der Test sichert ab, dass ein Zensical-Update (Dependabot) nicht unbemerkt bricht.
"""

import subprocess
import sys
from pathlib import Path

ZENSICAL_TOML = """\
[project]
site_name = "Beispiel"
language = "de"

[project.theme]
font = false
"""


def test_zensical_baut_beispielseite(tmp_path: Path) -> None:
    (tmp_path / "zensical.toml").write_text(ZENSICAL_TOML, encoding="utf-8")
    docs = tmp_path / "docs"
    (docs / "unterordner").mkdir(parents=True)
    (docs / "index.md").write_text("# Start\n\nÄußerst schön.\n", encoding="utf-8")
    (docs / "unterordner" / "seite.md").write_text("# Seite\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "zensical", "build", "--clean"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    site = tmp_path / "site"
    assert (site / "index.html").is_file()
    assert (site / "unterordner" / "seite" / "index.html").is_file()
    assert "Äußerst schön." in (site / "index.html").read_text(encoding="utf-8")
