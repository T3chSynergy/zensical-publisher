"""Ende-zu-Ende mit dem echten Zensical: Aufträge, Vorschau, Rollback, Verlauf."""

import io
from pathlib import Path

import pytest

from tests.conftest import write
from tests.test_portal import add_area
from zensical_publisher import portal
from zensical_publisher.alerts import EventId, RecordingAlerter
from zensical_publisher.cli import main
from zensical_publisher.config import load_config
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.publish import read_marker
from zensical_publisher.runner import Options, Runner, Status


def cli(*args: str, alerter: RecordingAlerter | None = None) -> tuple[int, str]:
    out = io.StringIO()
    code = main(list(args), out=out, alerter=alerter or RecordingAlerter())
    return code, out.getvalue()


@pytest.fixture
def setup(tmp_path: Path, source: Path) -> tuple[Path, Path]:
    """Konfiguration mit Portal; der Bereich 'Vertrieb' kommt aus der Datenbank."""
    config = write(
        tmp_path / "config.yaml",
        """\
zensical:
  base_url: https://wissen.firma.local
publish:
  root: web
portal:
  database: portal.db
  preview_groups: ["FIRMA\\\\Wissen-Admins"]
""",
    )
    code, text = cli("--config", str(config), "portal", "init-db")
    assert code == ExitCode.OK, text
    db = tmp_path / "portal.db"
    with portal.connect(db) as conn:
        add_area(
            conn, "Vertrieb", source.as_posix(), read_groups=["FIRMA\\Wissen-Vertrieb-Lesen"],
            edit_groups=["FIRMA\\Wissen-Vertrieb-Bearbeiten"],
        )  # fmt: skip
    return config, db


def jobs(db: Path) -> list[tuple[str, str, str | None]]:
    with portal.connect(db) as conn:
        rows = conn.execute("SELECT kind, status, message FROM jobs ORDER BY id").fetchall()
    return [tuple(r) for r in rows]


def test_auftraege_veroeffentlichen_und_verlauf(
    setup: tuple[Path, Path], tmp_path: Path, source: Path
) -> None:
    config, db = setup
    code, text = cli("--config", str(config), "validate")
    assert code == ExitCode.OK, text
    assert "1 Bereich" in text

    with portal.connect(db) as conn:
        area = conn.execute("SELECT id FROM areas").fetchone()[0]
        portal.enqueue(conn, area_id=area, requested_by="FIRMA\\anna")
        portal.enqueue(conn, area_id=area, requested_by="FIRMA\\ben")
    code, text = cli("--config", str(config), "run", "--queued")
    assert code == ExitCode.OK, text
    live = tmp_path / "web" / "vertrieb"
    assert (live / "index.html").is_file()
    assert "Wissen-Vertrieb-Lesen" in (live / "web.config").read_text("utf-8")
    assert [(k, s) for k, s, _ in jobs(db)] == [("run", "done"), ("run", "done")]

    with portal.connect(db) as conn:
        run = conn.execute("SELECT kind, trigger, exit_code FROM runs").fetchone()
        site = conn.execute("SELECT slug, area_id, status, added FROM run_sites").fetchone()
    assert tuple(run) == ("run", "manual", 0)
    assert site["slug"] == "vertrieb"
    assert site["area_id"] == area
    assert site["status"] == "veröffentlicht"

    # Auch ein Lauf von der Kommandozeile (Aufgabenplanung) kommt in den Verlauf.
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    with portal.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs WHERE trigger = 'cli'").fetchone()[0] == 1


def test_bereich_geloescht_oder_ausgeschaltet(setup: tuple[Path, Path]) -> None:
    config, db = setup
    with portal.connect(db) as conn:
        area = conn.execute("SELECT id FROM areas").fetchone()[0]
        portal.enqueue(conn, area_id=area)
        conn.execute("UPDATE areas SET enabled = 0")
        portal.enqueue(conn, kind=portal.JobKind.ROLLBACK)
    code, text = cli("--config", str(config), "run", "--queued")
    assert code == ExitCode.ABORTED, text
    assert [s for _, s, _ in jobs(db)] == ["aborted", "aborted"]
    assert "ausgeschaltet" in (jobs(db)[0][2] or "")
    assert "Rollback braucht eine Website" in (jobs(db)[1][2] or "")


def test_vorschau_nur_fuer_bearbeiter(setup: tuple[Path, Path], tmp_path: Path) -> None:
    config, db = setup
    with portal.connect(db) as conn:
        portal.enqueue(conn, kind=portal.JobKind.PREVIEW, site="vertrieb")
    code, text = cli("--config", str(config), "run", "--queued")
    assert code == ExitCode.OK, text
    preview = tmp_path / "web" / "_vorschau" / "vertrieb"
    assert (preview / "index.html").is_file()
    rule = (preview / "web.config").read_text("utf-8")
    assert "Wissen-Vertrieb-Bearbeiten, FIRMA\\Wissen-Admins" in rule
    assert "Wissen-Vertrieb-Lesen" not in rule
    assert "<clear />" in (tmp_path / "web" / "_vorschau" / "web.config").read_text("utf-8")
    assert "https://wissen.firma.local/_vorschau/vertrieb/" in (jobs(db)[0][2] or "")
    assert not (tmp_path / "web" / "vertrieb").exists()  # nichts veröffentlicht

    # erneute Vorschau ersetzt die alte vollständig
    write(preview / "alt.txt", "weg")
    code, text = cli("--config", str(config), "preview", "--site", "Vertrieb")
    assert code == ExitCode.OK, text
    assert not (preview / "alt.txt").exists()
    assert not list((tmp_path / "web" / "_vorschau").glob("vertrieb.*"))


def test_vorschau_ohne_bearbeitergruppen(tmp_path: Path, source: Path) -> None:
    config = write(
        tmp_path / "config.yaml",
        f"publish:\n  root: web\nsites:\n  - name: V\n    path: {source.as_posix()}\n    slug: v\n",
    )
    code, text = cli("--config", str(config), "preview", "--site", "v")
    assert code == ExitCode.PARTIAL_FAILURE
    assert "keine Bearbeitergruppen" in text


def test_rollback(setup: tuple[Path, Path], tmp_path: Path, source: Path) -> None:
    config, db = setup
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    live = tmp_path / "web" / "vertrieb"
    first = read_marker(live)["release"]
    write(source / "neu.md", "# Neu\n")
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    assert (live / "neu" / "index.html").is_file()

    code, text = cli("--config", str(config), "releases", "--site", "vertrieb")
    assert code == ExitCode.OK
    assert "online" in text
    assert "vorrätig" in text

    # Lesegruppe inzwischen geändert: das Zurückschalten übernimmt die heutige Regel
    with portal.connect(db) as conn:
        conn.execute("UPDATE areas SET read_groups = '[\"FIRMA\\\\\\\\Wissen-Neu\"]'")
    with portal.connect(db) as conn:
        portal.enqueue(conn, kind=portal.JobKind.ROLLBACK, site="vertrieb")
    code, text = cli("--config", str(config), "run", "--queued")
    assert code == ExitCode.OK, text
    assert not (live / "neu").exists()
    assert read_marker(live)["release"] == first
    assert "Wissen-Neu" in (live / "web.config").read_text("utf-8")
    assert jobs(db)[-1][1] == "done"

    # Quelle unverändert → der nächste Lauf lässt die zurückgeschaltete Version stehen
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    assert "Quelle unverändert" in text
    assert read_marker(live)["release"] == first

    # Quelle geändert → wieder neu gebaut
    write(source / "neu2.md", "# Neu 2\n")
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.OK, text
    assert (live / "neu2" / "index.html").is_file()

    code, text = cli("--config", str(config), "rollback", "--site", "vertrieb", "--release", "x")
    assert code == ExitCode.PARTIAL_FAILURE
    assert "gibt es nicht" in text


def test_abbruch_zwischen_websites(tmp_path: Path, source: Path) -> None:
    config = load_config(
        write(
            tmp_path / "config.yaml",
            f"publish:\n  root: web\nsites:\n  - name: V\n    path: {source.as_posix()}\n"
            "    slug: v\n",
        )
    )
    runner = Runner(config, Options(), io.StringIO(), cancel=lambda: True)
    assert runner.run() == []
    assert runner.cancelled


def test_fehlerhafter_bereich_wird_gemeldet(setup: tuple[Path, Path]) -> None:
    config, db = setup
    with portal.connect(db) as conn:
        add_area(conn, "Kaputt", "/irgendwo", slug="Gross")
    alerter = RecordingAlerter()
    code, text = cli("--config", str(config), "plan", alerter=alerter)
    assert "Bereich 'Kaputt'" in text
    assert EventId.SITE_INVALID in {a.event_id for a in alerter.alerts}
    assert str(Status.PLANNED) in text
    assert code == ExitCode.PARTIAL_FAILURE


def test_portal_db_fehlt(tmp_path: Path) -> None:
    config = write(
        tmp_path / "config.yaml", "publish:\n  root: web\nportal:\n  database: fehlt.db\n"
    )
    code, text = cli("--config", str(config), "run")
    assert code == ExitCode.ABORTED
    assert "init-db" in text
    code, text = cli("--config", str(config), "portal", "check-scheduler")
    assert code == ExitCode.ABORTED
    assert "nicht lesbar" in text
