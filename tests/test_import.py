"""Bereiche der Vorgängerlösung übernehmen (``import``)."""

import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import write
from zensical_publisher import legacy_import, portal
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode


@pytest.fixture
def legacy(tmp_path: Path) -> Path:
    """Arbeitsordner der alten Lösung: projects/<projekt>/ mit sync.config.json."""
    ws = tmp_path / "alt"
    quelle = tmp_path / "quelle"
    web = tmp_path / "web"
    write(quelle / "vertrieb" / "index.md", "# Vertrieb\n")
    write(quelle / "vertrieb" / "blog" / "posts" / "2025-01-a.md", "# A\n")
    write(quelle / "einkauf" / "index.md", "# Einkauf\n")

    def project(name: str, sync: dict[str, object], toml: str | None = None) -> None:
        write(ws / "projects" / name / "sync.config.json", json.dumps(sync))
        if toml is not None:
            write(ws / "projects" / name / "zensical.toml", toml)

    project(
        "001_vertrieb",
        {"source_docs": str(quelle / "vertrieb"), "deploy_site_target": [str(web / "Vertrieb")]},
        '[project]\nsite_name = "Vertrieb"\nsite_description = "Alles zum Verkauf"\nnav = []\n',
    )
    project(
        "002_einkauf",
        {
            "source_docs": str(quelle / "einkauf"),
            "deploy_site_target": str(web / "Ein_kauf"),
            "enable_bulk_sync_and_build": False,
        },
    )
    project("003_kaputt", {"source_docs": "fehlt", "deploy_site_target": str(web / "kaputt")})
    write(ws / "projects" / "004_ohne" / "zensical.toml", "")  # kein sync.config.json
    config = tmp_path / "config.yaml"
    config.write_text(
        f"publish:\n  root: {web}\nportal:\n  database: {tmp_path / 'portal.db'}\n",
        encoding="utf-8",
    )
    portal.init_db(tmp_path / "portal.db")
    return tmp_path


def plan_of(file: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(file.read_text(encoding="utf-8"))
    return {a["project"]: a for a in data["areas"]}


def test_plan_aus_den_projektordnern(legacy: Path) -> None:
    out = io.StringIO()
    plan = legacy / "bereiche.json"
    args = ["--config", str(legacy / "config.yaml"), "import", str(legacy / "alt" / "projects")]
    assert main([*args, "--plan", str(plan)], out=out) == ExitCode.WARNINGS
    areas = plan_of(plan)
    assert set(areas) == {"001_vertrieb", "002_einkauf", "003_kaputt"}

    vertrieb = areas["001_vertrieb"]
    assert vertrieb["name"] == "Vertrieb"
    assert vertrieb["slug"] == "vertrieb"  # Ordner "Vertrieb": IIS ignoriert Groß/klein
    assert vertrieb["description"] == "Alles zum Verkauf"
    assert vertrieb["status"] == legacy_import.NEW
    notes = " ".join(vertrieb["notes"])
    assert "migrate-blog" in notes
    assert "nav" in notes

    einkauf = areas["002_einkauf"]
    assert einkauf["name"] == "002_einkauf"
    assert einkauf["slug"] == "ein-kauf"
    assert any("Adresse ändert sich" in n for n in einkauf["notes"])
    assert any("Gesamtlauf" in n for n in einkauf["notes"])

    kaputt = areas["003_kaputt"]
    assert kaputt["status"] == legacy_import.PROBLEM
    assert "[Problem] 003_kaputt" in out.getvalue()


def test_apply_legt_bereiche_ausgeschaltet_an(legacy: Path) -> None:
    plan = legacy / "bereiche.json"
    cfg = ["--config", str(legacy / "config.yaml"), "import"]
    main([*cfg, str(legacy / "alt" / "projects"), "--plan", str(plan)], out=io.StringIO())
    data = json.loads(plan.read_text(encoding="utf-8"))
    for area in data["areas"]:
        if area["project"] == "001_vertrieb":
            area["read_groups"] = ["FIRMA\\Wissen-Vertrieb-Lesen"]
    plan.write_text(json.dumps(data), encoding="utf-8")

    out = io.StringIO()
    assert main([*cfg, "--apply", str(plan)], out=out) == ExitCode.OK
    assert "2 Bereich(e)" in out.getvalue()
    with portal.connect(legacy / "portal.db") as conn:
        rows = conn.execute("SELECT name, slug, read_groups, enabled FROM areas ORDER BY id")
        assert [tuple(r) for r in rows] == [
            ("Vertrieb", "vertrieb", '["FIRMA\\\\Wissen-Vertrieb-Lesen"]', 0),
            ("002_einkauf", "ein-kauf", "[]", 0),
        ]
        assert conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 2

    # Erneut: alles ist schon da
    out = io.StringIO()
    main([*cfg, str(legacy / "alt" / "projects"), "--plan", str(plan)], out=out)
    assert "0 neu, 2 vorhanden, 1 mit Problem" in out.getvalue()


def test_apply_ist_alles_oder_nichts(legacy: Path) -> None:
    plan = legacy / "bereiche.json"
    cfg = ["--config", str(legacy / "config.yaml"), "import"]
    main([*cfg, str(legacy / "alt" / "projects"), "--plan", str(plan)], out=io.StringIO())
    data = json.loads(plan.read_text(encoding="utf-8"))
    data["areas"][1]["slug"] = "_releases"
    plan.write_text(json.dumps(data), encoding="utf-8")
    out = io.StringIO()
    assert main([*cfg, "--apply", str(plan)], out=out) == ExitCode.ABORTED
    assert "Nichts übernommen" in out.getvalue()
    with portal.connect(legacy / "portal.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM areas").fetchone()[0] == 0


def test_kein_plan(legacy: Path, tmp_path: Path) -> None:
    write(tmp_path / "falsch.json", "{}")
    out = io.StringIO()
    cfg = ["--config", str(legacy / "config.yaml"), "import"]
    assert main([*cfg, "--apply", str(tmp_path / "falsch.json")], out=out) == ExitCode.ABORTED
    assert "kein Plan" in out.getvalue()
