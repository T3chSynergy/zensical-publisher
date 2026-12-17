import json
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher import publish as pub
from zensical_publisher.publish import (
    MARKER,
    PublishError,
    compare,
    delete_guard,
    publish,
    read_marker,
)


def build(tmp_path: Path, name: str, pages: dict[str, str]) -> Path:
    site = tmp_path / "builds" / name
    for rel, text in pages.items():
        write(site / rel, text)
    return site


def do_publish(new_site: Path, root: Path, release: str, keep: int = 3) -> pub.PublishResult:
    return publish(
        new_site,
        root=root,
        slug="vertrieb",
        releases_dir="_releases",
        keep_releases=keep,
        release_id=release,
    )


def test_erste_und_zweite_veroeffentlichung(tmp_path: Path) -> None:
    root = tmp_path / "web"
    v1 = build(tmp_path, "v1", {"index.html": "eins", "a/index.html": "A"})
    r1 = do_publish(v1, root, "2026-12-17_060000")
    live = root / "vertrieb"
    assert r1.method == "switch"
    assert r1.previous_release is None
    assert (live / "index.html").read_text(encoding="utf-8") == "eins"
    assert read_marker(live)["release"] == "2026-12-17_060000"

    v2 = build(tmp_path, "v2", {"index.html": "zwei"})
    r2 = do_publish(v2, root, "2026-12-18_060000")
    assert r2.previous_release == "2026-12-17_060000"
    assert (live / "index.html").read_text(encoding="utf-8") == "zwei"
    assert not (live / "a").exists()
    archiv = root / "_releases" / "vertrieb" / "2026-12-17_060000"
    assert (archiv / "a" / "index.html").is_file()
    assert not list((root / "_releases" / "vertrieb").glob("*.neu"))


def test_alte_versionen_werden_aufgeraeumt(tmp_path: Path) -> None:
    root = tmp_path / "web"
    for day in range(1, 6):
        site = build(tmp_path, f"v{day}", {"index.html": str(day)})
        do_publish(site, root, f"2026-12-0{day}_060000", keep=2)
    releases = sorted(p.name for p in (root / "_releases" / "vertrieb").iterdir())
    assert releases == ["2026-12-03_060000", "2026-12-04_060000"]
    assert read_marker(root / "vertrieb")["release"] == "2026-12-05_060000"


def test_rueckfall_auf_spiegeln(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "web"
    do_publish(build(tmp_path, "v1", {"index.html": "eins", "alt.html": "x"}), root, "r1")
    live = root / "vertrieb"
    original = Path.rename

    def gesperrt(self: Path, target: Path) -> Path:
        if self == live:
            raise PermissionError("Datei wird verwendet")
        return original(self, target)

    monkeypatch.setattr(Path, "rename", gesperrt)
    result = do_publish(
        build(tmp_path, "v2", {"index.html": "zwei", "neu/index.html": "n"}), root, "r2"
    )
    assert result.method == "mirror"
    assert (live / "index.html").read_text(encoding="utf-8") == "zwei"
    assert (live / "neu" / "index.html").is_file()
    assert not (live / "alt.html").exists()
    assert json.loads((live / MARKER).read_text(encoding="utf-8"))["release"] == "r2"


def test_zweites_umbenennen_scheitert_alte_version_bleibt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "web"
    do_publish(build(tmp_path, "v1", {"index.html": "eins"}), root, "r1")
    original = Path.rename

    def scheitert(self: Path, target: Path) -> Path:
        if self.name.endswith(".neu"):
            raise PermissionError("Zugriff verweigert")
        return original(self, target)

    monkeypatch.setattr(Path, "rename", scheitert)
    with pytest.raises(PublishError, match="alte Version bleibt"):
        do_publish(build(tmp_path, "v2", {"index.html": "zwei"}), root, "r2")
    assert (root / "vertrieb" / "index.html").read_text(encoding="utf-8") == "eins"


def test_ohne_index_wird_nicht_veroeffentlicht(tmp_path: Path) -> None:
    with pytest.raises(PublishError, match=r"index\.html"):
        do_publish(build(tmp_path, "v1", {"a.html": "x"}), tmp_path / "web", "r1")
    assert not (tmp_path / "web" / "vertrieb").exists()


def test_vergleich_und_loeschschutz(tmp_path: Path) -> None:
    alt = {f"s{i}/index.html": str(i) for i in range(20)} | {"index.html": "start"}
    live = build(tmp_path, "live", alt)
    write(live / MARKER, "{}")

    neu = build(tmp_path, "neu", alt | {"s0/index.html": "geändert", "extra.css": "x"})
    diff = compare(neu, live)
    assert diff.summary() == "1 neu, 1 geändert, 0 entfernt, 20 unverändert"
    assert delete_guard(diff, 0.3, 10) is None

    halb = build(tmp_path, "halb", {k: v for k, v in alt.items() if not k.startswith("s1")})
    diff = compare(halb, live)
    assert len(diff.removed_pages()) == 11
    assert delete_guard(diff, 0.3, 10) is not None
    assert delete_guard(diff, 0.6, 10) is None
    assert delete_guard(diff, 0.3, 12) is None


def test_vergleich_ohne_live(tmp_path: Path) -> None:
    diff = compare(build(tmp_path, "neu", {"index.html": "x"}), tmp_path / "fehlt")
    assert not diff.live_exists
    assert diff.summary().startswith("neu")
