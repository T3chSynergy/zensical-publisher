import os
from pathlib import Path

import pytest

from tests.conftest import write
from zensical_publisher.runtime import LockError, RunLock
from zensical_publisher.state import SiteState, StateStore, fingerprint


def test_fingerabdruck(source: Path) -> None:
    ignore = (".obsidian", "*.tmp")
    first = fingerprint(source, ignore, "a")
    assert fingerprint(source, ignore, "a") == first
    assert fingerprint(source, ignore, "b") != first
    write(source / "notiz2.tmp", "ignoriert")
    write(source / ".obsidian" / "workspace.json", "{}")
    assert fingerprint(source, ignore, "a") == first
    seite = source / "grundlagen" / "seite.md"
    seite.write_text("# geändert\n", encoding="utf-8")
    os.utime(seite, ns=(1, 1))
    assert fingerprint(source, ignore, "a") != first


def test_zustand_speichern(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state")
    assert store.get("a") is None
    store.set("a", SiteState("fp", "r1"))
    assert StateStore(tmp_path / "state").get("a") == SiteState("fp", "r1")
    (tmp_path / "state" / "state.json").write_text("kaputt", encoding="utf-8")
    assert StateStore(tmp_path / "state").get("a") is None


@pytest.mark.skipif(os.name == "nt", reason="unter Windows per msvcrt, dort in der Abnahme")
def test_sperre(tmp_path: Path) -> None:
    lock = tmp_path / "x.lock"
    with RunLock(lock), pytest.raises(LockError, match="anderer Lauf"), RunLock(lock):
        pass
    with RunLock(lock):
        pass
