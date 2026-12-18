"""Parallelbetrieb: alten und neuen Stand vergleichen (``compare``)."""

import io
import json
from pathlib import Path

from tests.conftest import write
from zensical_publisher.cli import main
from zensical_publisher.compare import broken_links
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.publish import MARKER


def site(root: Path, files: dict[str, str], marker: bool = True) -> Path:
    for rel, text in files.items():
        write(root / rel, text)
    if marker:
        write(root / MARKER, "{}")
    return root


def test_verweise(tmp_path: Path) -> None:
    root = site(
        tmp_path / "s",
        {
            "index.html": (
                '<a href="seite/">ok</a><a href="fehlt/">kaputt</a><a href="https://x.test/">ext</a>'
                '<a href="#oben">anker</a><img src="bild.png"><a href="Anhang%20A.pdf">pdf</a>'
                '<a href="../../raus.html">raus</a><link href="assets/x.css" rel="stylesheet">'
            ),
            "seite/index.html": '<a href="../index.html">zurück</a><a href="../nichts.pdf">x</a>',
            "bild.png": "",
            "Anhang A.pdf": "",
            "assets/x.css": "",
        },
    )
    assert broken_links(root) == [
        "index.html: fehlt/",
        "index.html: ../../raus.html",
        "seite/index.html: ../nichts.pdf",
    ]


def test_compare_mit_plan_und_alter_wurzel(tmp_path: Path) -> None:
    alt = tmp_path / "alt"
    neu = tmp_path / "neu"
    page = '<a href="seite/">x</a>'
    site(
        alt / "Vertrieb",
        {
            "index.html": page,
            "seite/index.html": "",
            "doku/a.pdf": "",
            "doku/b.docx": "",
            "assets/alt.js": "",
        },
        marker=False,
    )
    site(
        neu / "vertrieb",
        {
            "index.html": page,
            "seite/index.html": "",
            "doku/a.pdf": "",
            "assets/neu.js": "",
            "web.config": "",
        },
    )
    site(alt / "Ein_kauf", {"index.html": ""}, marker=False)
    site(neu / "ein-kauf", {"index.html": ""})
    site(neu / "offen", {"index.html": ""})
    site(neu / "_releases" / "x", {"index.html": ""})
    plan = tmp_path / "bereiche.json"
    plan.write_text(
        json.dumps(
            {"version": 1, "areas": [{"slug": "ein-kauf", "old_target": str(alt / "Ein_kauf")}]}
        ),
        encoding="utf-8",
    )
    config = tmp_path / "config.yaml"
    config.write_text(f"publish:\n  root: {neu}\n", encoding="utf-8")

    out = io.StringIO()
    args = ["--config", str(config), "compare", "--old-root", str(alt), "--plan", str(plan)]
    assert main(args, out=out) == ExitCode.WARNINGS
    text = out.getvalue()
    assert "[OK] ein-kauf: Seiten alt 1 / neu 1" in text
    assert "[prüfen] offen: kein alter Ordner gefunden" in text
    assert "[prüfen] vertrieb: Seiten alt 2 / neu 2, Anhänge alt 2 / neu 1" in text
    assert "Anhang fehlt im neuen Stand: doku/b.docx" in text
    assert "_releases" not in text
    assert "3 Website(s), 2 zu prüfen" in text

    out = io.StringIO()
    args = ["--config", str(config), "compare", "--plan", str(plan), "--site", "ein-kauf"]
    assert main(args, out=out) == ExitCode.OK


def test_compare_braucht_alten_stand(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(f"publish:\n  root: {tmp_path}\n", encoding="utf-8")
    out = io.StringIO()
    assert main(["--config", str(config), "compare"], out=out) == ExitCode.ABORTED
    assert "--old-root" in out.getvalue()
