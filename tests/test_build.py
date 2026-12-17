from pathlib import Path

from tests.conftest import write
from zensical_publisher.build import parse_warnings, run_build

AUSGABE = (
    "Build started\n"
    "\x1b[33mWarning:\x1b[0m page does not exist\n"
    "   \x1b[38;5;246m╭─[\x1b[0m index.md:3:10 \x1b[38;5;246m]\x1b[0m\n"
    "   │\n"
    "Warning: image does not exist\n"
    "   ╭─[ grundlagen/seite.md:4:5 ]\n"
    "Warning: ohne Ort\n"
    "2 issues found\n"
)


def test_warnungen_mit_ort() -> None:
    assert [str(w) for w in parse_warnings(AUSGABE)] == [
        "index.md:3:10: page does not exist",
        "grundlagen/seite.md:4:5: image does not exist",
        "ohne Ort",
    ]


def projekt(tmp_path: Path, inhalt: str) -> Path:
    write(tmp_path / "zensical.toml", '[project]\nsite_name = "T"\n')
    write(tmp_path / "docs" / "index.md", inhalt)
    return tmp_path


def test_toter_link_ist_warnung(tmp_path: Path) -> None:
    result = run_build(projekt(tmp_path, "# A\n\n[kaputt](fehlt.md)\n"), strict=False)
    assert result.ok
    assert [w.location for w in result.warnings] == ["index.md:3:10"]
    assert (tmp_path / "site" / "index.html").is_file()


def test_strikt_bricht_ab(tmp_path: Path) -> None:
    result = run_build(projekt(tmp_path, "# A\n\n[kaputt](fehlt.md)\n"), strict=True)
    assert not result.ok
    assert result.warnings
