"""Portal-Datenbank: Schema, Bereiche, Warteschlange, Verlauf, Wächter."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from zensical_publisher import portal
from zensical_publisher.alerts import EventId, RecordingAlerter
from zensical_publisher.config import parse_config
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.watchdog import check_scheduler


def add_area(conn: sqlite3.Connection, name: str, path: str, **values: object) -> int:
    data: dict[str, object] = {"name": name, "path": path, "slug": name.lower()} | values
    for key in ("read_groups", "edit_groups", "exclude", "ignore"):
        if key in data and not isinstance(data[key], str):
            data[key] = json.dumps(data[key])
    data |= {"created_at": portal.now(), "updated_at": portal.now()}
    cols = ", ".join(data)
    cur = conn.execute(
        f"INSERT INTO areas ({cols}) VALUES ({', '.join('?' * len(data))})",  # noqa: S608
        tuple(data.values()),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


@pytest.fixture
def db(tmp_path: Path) -> Path:
    file = tmp_path / "portal.db"
    assert portal.init_db(file) == portal.SCHEMA_VERSION
    return file


def test_init_db_ist_wiederholbar_und_prueft_version(db: Path) -> None:
    portal.init_db(db)
    with portal.connect(db) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(portal.PortalError, match="Schema-Version 99"), portal.connect(db):
        pass
    with pytest.raises(portal.PortalError, match="neuer"):
        portal.init_db(db)


def test_connect_ohne_datei(tmp_path: Path) -> None:
    with pytest.raises(portal.PortalError, match="init-db"), portal.connect(tmp_path / "x.db"):
        pass


def test_bereiche_werden_einzeln_geprueft(db: Path, tmp_path: Path) -> None:
    q = (tmp_path / "quelle").as_posix()  # absolut, auch unter Windows
    config = parse_config(
        {
            "publish": {"root": "web"},
            "portal": {"database": str(db)},
            "sites": [{"name": "Vertrieb", "path": f"{q}/vertrieb", "slug": "vertrieb"}],
        },
        tmp_path,
    )
    with portal.connect(db) as conn:
        ok = add_area(
            conn, "Technik", f"{q}/technik", read_groups=["FIRMA\\Wissen-Technik-Lesen"],
            edit_groups=["FIRMA\\Wissen-Technik-Bearbeiten"], strict=1,
        )  # fmt: skip
        add_area(conn, "Doppelt", f"{q}/anders", slug="vertrieb")
        add_area(conn, "Innen", f"{q}/vertrieb/unter")
        add_area(conn, "Kaputt", f"{q}/kaputt", read_groups="[nicht json")
        add_area(conn, "Aus", f"{q}/aus", enabled=0)
        areas = portal.merge_areas(config, conn)
    assert [s.name for s in areas.config.sites] == ["Vertrieb", "Technik"]
    technik = areas.config.sites[1]
    assert technik.strict is True
    assert technik.edit_groups == ("FIRMA\\Wissen-Technik-Bearbeiten",)
    assert areas.ids == {"technik": ok}
    text = "\n".join(areas.errors)
    assert "slug 'vertrieb' doppelt" in text
    assert "überschneiden sich" in text
    assert "Daten nicht lesbar" in text
    assert "Aus" not in text


def test_warteschlange_fasst_gleiche_auftraege_zusammen(db: Path) -> None:
    with portal.connect(db) as conn:
        a = portal.enqueue(conn, site="vertrieb")
        b = portal.enqueue(conn, kind=portal.JobKind.PREVIEW, site="vertrieb")
        c = portal.enqueue(conn, site="vertrieb")
        conn.execute("UPDATE jobs SET force = 1 WHERE id = ?", (c,))
        job = portal.claim_next_job(conn)
        assert job is not None
        assert job.ids == (a, c)
        assert job.force is True
        assert portal.reset_stale_jobs(conn) == 2
        portal.finish_job(conn, job, portal.JobStatus.DONE, None, "fertig")
        rows = dict(conn.execute("SELECT id, status FROM jobs").fetchall())
    assert rows == {a: "aborted", b: "queued", c: "aborted"}


def test_abbruch_und_fortschritt(db: Path) -> None:
    with portal.connect(db) as conn:
        portal.enqueue(conn)
        job = portal.claim_next_job(conn)
    assert job is not None
    portal.set_job_progress(db, job, "vertrieb: Bauen")
    assert not portal.cancel_requested(db, job)
    with portal.connect(db) as conn:
        conn.execute("UPDATE jobs SET status = 'cancelling'")
        assert conn.execute("SELECT message FROM jobs").fetchone()[0] == "vertrieb: Bauen"
    assert portal.cancel_requested(db, job)
    with portal.connect(db) as conn:
        portal.finish_job(conn, job, portal.JobStatus.CANCELLED, None, "x" * 5000)
        status, message = conn.execute("SELECT status, message FROM jobs").fetchone()
    assert status == "cancelled"
    assert len(message) == 2000


def test_verlauf(db: Path) -> None:
    with portal.connect(db) as conn:
        area = add_area(conn, "Technik", "/quelle/technik")
        run_id = portal.start_run(conn, "run", "manual", None)
        portal.finish_run(
            conn,
            run_id,
            exit_code=1,
            summary="Lauf mit Warnungen",
            sites=[
                portal.SiteRecord("technik", "Technik", area, "veröffentlicht", warnings=("w",)),
                portal.SiteRecord("alt", "Alt", 999, "fehlgeschlagen"),
            ],
        )
        rows = conn.execute(
            "SELECT slug, area_id, warnings FROM run_sites ORDER BY slug"
        ).fetchall()
    assert [tuple(r) for r in rows] == [("alt", None, "[]"), ("technik", area, '["w"]')]


def test_waechter(db: Path, tmp_path: Path) -> None:
    config = parse_config({"publish": {"root": "web"}, "portal": {"database": str(db)}}, tmp_path)
    alerter = RecordingAlerter()
    now = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
    assert check_scheduler(config, alerter, now=now) == (ExitCode.OK, [])

    stamp = now.isoformat()
    with portal.connect(db) as conn:
        conn.execute(
            "INSERT INTO schedules (time, created_at, updated_at) VALUES ('06:00', ?, ?)",
            (stamp, stamp),
        )
    code, problems = check_scheduler(config, alerter, now=now)
    assert code == ExitCode.PARTIAL_FAILURE
    assert "noch nie gemeldet" in problems[0]

    with portal.connect(db) as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            (portal.HEARTBEAT_KEY, (now - timedelta(minutes=5)).isoformat()),
        )
        portal.enqueue(conn)
        conn.execute("UPDATE jobs SET requested_at = ?", ((now - timedelta(hours=1)).isoformat(),))
    code, problems = check_scheduler(config, alerter, now=now)
    assert len(problems) == 1
    assert "wartet seit" in problems[0]
    assert {a.event_id for a in alerter.alerts} == {EventId.SCHEDULER_PROBLEM}


def test_zeitplan_aus_der_aufgabenplanung(db: Path) -> None:
    with portal.connect(db) as conn:
        with pytest.raises(portal.PortalError, match="ungültig"):
            portal.ensure_full_schedule(conn, ["25:00"], enabled=True, user="admin")
        times = ["05:00", "13:30", "05:00"]
        assert portal.ensure_full_schedule(conn, times, enabled=False, user="a")
        assert not portal.ensure_full_schedule(conn, ["06:00"], enabled=True, user="a")
        rows = conn.execute(
            "SELECT time, weekdays, enabled FROM schedules WHERE area_id IS NULL ORDER BY time"
        ).fetchall()
        audit = conn.execute("SELECT COUNT(*) FROM audit WHERE action = 'schedule.create'")
        assert [tuple(r) for r in rows] == [("05:00", 127, 0), ("13:30", 127, 0)]
        assert audit.fetchone()[0] == 2
