"""Ende-zu-Ende: Konfiguration → plan/run mit dem echten Zensical."""

import io
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.alerts import EventId, RecordingAlerter
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.runtime import LOCK_FILE, RunLock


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


def cli(*args: str, alerter: RecordingAlerter | None = None) -> tuple[int, str]:
    out = io.StringIO()
    code = main(list(args), out=out, alerter=alerter or RecordingAlerter())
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
    assert "Quelle unverändert" in text
    code, text = cli("--config", str(config), "run", "--force")
    assert code == ExitCode.OK, text
    assert "Website ist bereits aktuell" in text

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
    assert "1 Eintrag/Einträge" in text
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


def test_zugriffsregeln_und_alarme(config: Path, tmp_path: Path) -> None:
    config.write_text(
        config.read_text("utf-8") + "    read_groups: ['FIRMA\\Wissen-Vertrieb-Lesen']\n", "utf-8"
    )
    alerts = RecordingAlerter()
    code, text = cli("--config", str(config), "run", alerter=alerts)
    assert code == ExitCode.OK, text
    web = tmp_path / "web"
    assert 'roles="FIRMA\\Wissen-Vertrieb-Lesen"' in (web / "vertrieb" / "web.config").read_text(
        "utf-8"
    )
    assert "_releases" in (web / "_releases" / "web.config").read_text("utf-8")
    assert [a.event_id for a in alerts.alerts] == [EventId.RUN_OK]


def test_unterordner_modus(tmp_path: Path) -> None:
    for name in ["Anlage A", "Anlage B"]:
        write(tmp_path / "technik" / name / "index.md", f"# {name}\n")
    config = write(
        tmp_path / "config.yaml",
        "publish:\n  root: web\nsites:\n"
        "  - name: 'Technik – {subfolder}'\n    path: technik\n    mode: subfolders\n",
    )
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    assert (tmp_path / "web" / "anlage-a" / "index.html").is_file()
    assert (tmp_path / "web" / "anlage-b" / "index.html").is_file()
    code, text = cli("--config", str(config), "plan", "--site", "anlage-b")
    assert code == ExitCode.OK, text
    assert "[anlage-a]" not in text
    code, text = cli("--config", str(config), "validate")
    assert "→ Technik – Anlage A (anlage-a)" in text


def test_paralleler_lauf_wird_abgewiesen(config: Path, tmp_path: Path) -> None:
    alerts = RecordingAlerter()
    with RunLock(tmp_path / "state" / LOCK_FILE):
        code, text = cli("--config", str(config), "run", alerter=alerts)
    assert code == ExitCode.ABORTED
    assert "anderer Lauf" in text
    assert [a.event_id for a in alerts.alerts] == [EventId.RUN_ABORTED]
    assert not (tmp_path / "web").exists()


def test_fehlschlag_meldet_alarm(config: Path, source: Path) -> None:
    write(source / "index.md", "# Start\n\n[kaputt](fehlt.md)\n")
    config.write_text(config.read_text("utf-8") + "    strict: true\n", "utf-8")
    alerts = RecordingAlerter()
    code, _ = cli("--config", str(config), "run", alerter=alerts)
    assert code == ExitCode.PARTIAL_FAILURE
    assert [a.event_id for a in alerts.alerts] == [EventId.SITE_FAILED, EventId.RUN_FAILED]


def test_vorlage_mit_blog_baut_strikt(tmp_path: Path) -> None:
    """Die Vorlage selbst muss ohne Warnungen bauen (tote Links, Bilder ohne Text …)."""
    code, text = cli("new", str(tmp_path / "bereich"), "--name", "Vertrieb", "--blog")
    assert code == ExitCode.OK, text
    config = write(
        tmp_path / "config.yaml",
        "publish:\n  root: web\ndefaults:\n  strict: true\n"
        "sites:\n  - name: Vertrieb\n    path: bereich\n    slug: vertrieb\n",
    )
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    live = tmp_path / "web" / "vertrieb"
    assert (live / "hilfe" / "6-blog" / "index.html").is_file()
    assert (live / "blog" / "index.html").is_file()
    assert list((live / "blog").glob("20*/**/der-blog-ist-da/index.html"))
    hilfe = (live / "hilfe" / "5-dateien-und-listen" / "index.html").read_text("utf-8")
    assert "[listfiles: protokolle/*.pdf]" in hilfe


def test_mermaid_ohne_internet(tmp_path: Path) -> None:
    write(tmp_path / "mermaid.min.js", "window.mermaid = undefined;")
    write(tmp_path / "a" / "index.md", "# A\n\n```mermaid\ngraph LR\n  A --> B\n```\n")
    write(tmp_path / "b" / "index.md", "# B\n")
    config = write(
        tmp_path / "config.yaml",
        "zensical:\n  mermaid_js: mermaid.min.js\npublish:\n  root: web\nsites:\n"
        "  - {name: A, path: a, slug: a}\n  - {name: B, path: b, slug: b}\n",
    )
    code, text = cli("--config", str(config), "validate")
    assert code == ExitCode.OK, text
    assert "Internet" not in text
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    web = tmp_path / "web"
    assert (web / "a" / "_zensical-publisher" / "mermaid.min.js").is_file()
    assert "_zensical-publisher/mermaid.min.js" in (web / "a" / "index.html").read_text("utf-8")
    assert not (web / "b" / "_zensical-publisher").exists()


def test_validate_meldet_fehlende_mermaid_datei(config: Path, tmp_path: Path) -> None:
    code, text = cli("--config", str(config), "validate")
    assert "Mermaid wird aus dem Internet geladen" in text
    text_cfg = config.read_text("utf-8").replace("zensical:\n", "zensical:\n  mermaid_js: x.js\n")
    write(config, text_cfg)
    code, text = cli("--config", str(config), "validate")
    assert code == ExitCode.ABORTED
    assert "mermaid_js nicht gefunden" in text
