"""Ende-zu-Ende: Konfiguration → plan/run mit dem echten Zensical."""

import io
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode


@pytest.fixture
def config(tmp_path: Path, source: Path) -> Path:
    return write(
        tmp_path / "config.yaml",
        f"""\
zensical:
  base_url: https://wissen.firma.local
publish:
  root: web
sites:
  - name: Vertrieb
    path: {source.as_posix()}
    slug: vertrieb
""",
    )


def cli(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    code = main(list(args), out=out)
    return code, out.getvalue()


def test_plan_veroeffentlicht_nichts(config: Path, tmp_path: Path) -> None:
    code, text = cli("--config", str(config), "plan")
    assert code == ExitCode.OK, text
    assert "bereit (nicht veröffentlicht)" in text
    assert not (tmp_path / "web").exists()


def test_run_und_erneuter_lauf(config: Path, tmp_path: Path, source: Path) -> None:
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    live = tmp_path / "web" / "vertrieb"
    assert "Äußerst schön." in (live / "grundlagen" / "seite" / "index.html").read_text("utf-8")
    assert (live / "grundlagen" / "anhang.pdf").is_file()
    assert not (live / ".obsidian").exists()
    assert not list(live.rglob("*.md"))

    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    assert "unverändert" in text

    write(source / "neu.md", "# Neu\n")
    code, text = cli("--config", str(config), "run", "--site", "Vertrieb")
    assert code == ExitCode.OK, text
    assert (live / "neu" / "index.html").is_file()
    assert len(list((tmp_path / "web" / "_releases" / "vertrieb").iterdir())) == 1


def test_warnungen_und_strikt(config: Path, source: Path) -> None:
    write(source / "index.md", "# Start\n\n[kaputt](fehlt.md)\n")
    code, text = cli("--config", str(config), "plan")
    assert code == ExitCode.WARNINGS
    assert "Warnung: index.md:3:1" in text

    config.write_text(config.read_text("utf-8") + "    strict: true\n", "utf-8")
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.PARTIAL_FAILURE
    assert "strikter Modus" in text


def test_loeschschutz(config: Path, source: Path, tmp_path: Path) -> None:
    for i in range(12):
        write(source / f"seite{i}.md", f"# Seite {i}\n")
    assert cli("--config", str(config), "run")[0] == ExitCode.OK
    for i in range(12):
        (source / f"seite{i}.md").unlink()
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.PARTIAL_FAILURE
    assert "Löschschutz" in text
    assert (tmp_path / "web" / "vertrieb" / "seite0" / "index.html").is_file()
    code, _ = cli("--config", str(config), "run", "--allow-mass-delete")
    assert code == ExitCode.OK
    assert not (tmp_path / "web" / "vertrieb" / "seite0").exists()


def test_quelle_fehlt(config: Path, source: Path) -> None:
    for p in sorted(source.rglob("*"), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    source.rmdir()
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.PARTIAL_FAILURE
    assert "nicht erreichbar" in text


def test_validate_und_fehler(config: Path, tmp_path: Path) -> None:
    code, text = cli("--config", str(config), "validate")
    assert code == ExitCode.OK
    assert "1 Website(s)" in text
    code, text = cli("--config", str(config), "plan", "--site", "gibtsnicht")
    assert code == ExitCode.ABORTED
    assert "nicht konfiguriert" in text
    code, text = cli("--config", str(tmp_path / "fehlt.yaml"), "validate")
    assert code == ExitCode.ABORTED


def test_obsidian_und_dateilisten(config: Path, source: Path, tmp_path: Path) -> None:
    seite = source / "grundlagen" / "seite.md"
    original = (
        "# Seite\n\n> [!warning] Achtung\n> Wichtig\n\n![](anhang.pdf)\n\n"
        "[[index|Zur Startseite]]\n\n[listfiles: *.pdf]\n"
    )
    seite.write_text(original, encoding="utf-8")
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    html = (tmp_path / "web" / "vertrieb" / "grundlagen" / "seite" / "index.html").read_text(
        "utf-8"
    )
    assert 'class="admonition warning"' in html
    assert ">Zur Startseite</a>" in html
    assert html.count('href="../anhang.pdf"') == 2  # Anhang-Link und Dateiliste
    assert seite.read_text(encoding="utf-8") == original  # Quelle unverändert
