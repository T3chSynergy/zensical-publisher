"""Fertige Website veröffentlichen: Versionsordner, Umschalten, Rollback-Vorrat, Löschschutz.

Aufbau unter ``publish.root``::

    <slug>/                         ausgelieferte Website (IIS)
    <releases_dir>/<slug>/<id>/     frühere Versionen (für Rollback)
    <releases_dir>/<slug>/<id>.neu/ neue Version während des Kopierens

Umgeschaltet wird durch zwei Umbenennungen. Lässt sich die ausgelieferte Website nicht
umbenennen (z. B. Datei gesperrt), wird sie stattdessen gespiegelt (mit Warnung).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MARKER = ".publisher-release.json"
NEW_SUFFIX = ".neu"


class PublishError(Exception):
    """Veröffentlichen fehlgeschlagen; die ausgelieferte Website ist unverändert."""


@dataclass
class Diff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    unchanged: int = 0
    live_exists: bool = False
    pages_kept: int = 0
    """Seiten (``.html``), die es live gibt und weiterhin gibt."""

    def removed_pages(self) -> list[str]:
        return [p for p in self.removed if p.endswith(".html")]

    def summary(self) -> str:
        if not self.live_exists:
            return "neu (bisher nicht veröffentlicht)"
        return (
            f"{len(self.added)} neu, {len(self.changed)} geändert, "
            f"{len(self.removed)} entfernt, {self.unchanged} unverändert"
        )


@dataclass
class PublishResult:
    release_id: str
    method: str
    """``switch`` (Umbenennen) oder ``mirror`` (Spiegeln, Rückfall)."""
    previous_release: str | None = None
    pruned: list[str] = field(default_factory=list)


def _files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): p
        for p in root.rglob("*")
        if p.is_file() and p.name != MARKER
    }


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compare(new_site: Path, live: Path) -> Diff:
    """Vergleicht den neuen Build mit der ausgelieferten Website (Inhalt per SHA-256)."""
    new, old = _files(new_site), _files(live)
    diff = Diff(live_exists=live.is_dir())
    for rel, path in sorted(new.items()):
        if rel not in old:
            diff.added.append(rel)
        elif path.stat().st_size != old[rel].stat().st_size or _digest(path) != _digest(old[rel]):
            diff.changed.append(rel)
        else:
            diff.unchanged += 1
    diff.removed = sorted(set(old) - set(new))
    diff.pages_kept = sum(1 for rel in old if rel.endswith(".html") and rel in new)
    return diff


def delete_guard(diff: Diff, max_ratio: float, min_files: int) -> str | None:
    """Grund, warum nicht veröffentlicht werden darf, sonst ``None``."""
    removed = len(diff.removed_pages())
    live_pages = removed + diff.pages_kept
    if removed == 0 or live_pages == 0 or removed < min_files:
        return None
    ratio = removed / live_pages
    if ratio > max_ratio:
        return (
            f"Löschschutz: {removed} von {live_pages} Seiten ({ratio:.0%}) würden entfernt "
            f"(Grenze {max_ratio:.0%}). Mit --allow-mass-delete trotzdem veröffentlichen."
        )
    return None


def new_release_id(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")


def read_marker(site_dir: Path) -> dict[str, str]:
    try:
        data = json.loads((site_dir / MARKER).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _unique(path: Path) -> Path:
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name}-{n}")
        n += 1
    return candidate


def _mirror(source: Path, target: Path) -> None:
    """Spiegelt ``source`` nach ``target``: kopieren und überzählige Einträge entfernen."""
    for src in sorted(source.rglob("*")):
        dst = target / src.relative_to(source)
        if src.is_dir():
            if dst.exists() and not dst.is_dir():
                dst.unlink()
            dst.mkdir(parents=True, exist_ok=True)
        else:
            if dst.is_dir():
                shutil.rmtree(dst)
            shutil.copy2(src, dst)
    for dst in sorted(target.rglob("*"), reverse=True):
        if not (source / dst.relative_to(target)).exists():
            if dst.is_dir() and not dst.is_symlink():
                shutil.rmtree(dst)
            else:
                dst.unlink()


def _prune(releases: Path, keep: int, current_new: Path) -> list[str]:
    pruned = []
    entries = sorted((p for p in releases.iterdir() if p.is_dir()), key=lambda p: p.name)
    leftovers = [p for p in entries if p.name.endswith(NEW_SUFFIX) and p != current_new]
    old = [p for p in entries if not p.name.endswith(NEW_SUFFIX)]
    for path in leftovers + old[: max(0, len(old) - keep)]:
        shutil.rmtree(path, ignore_errors=True)
        pruned.append(path.name)
    return pruned


def publish(  # noqa: PLR0913 - alle Parameter außer new_site sind benannt
    new_site: Path,
    *,
    root: Path,
    slug: str,
    releases_dir: str,
    keep_releases: int,
    release_id: str,
    meta: dict[str, str] | None = None,
) -> PublishResult:
    """Kopiert ``new_site`` in einen Versionsordner und schaltet ``root/slug`` darauf um."""
    if not (new_site / "index.html").is_file():
        raise PublishError(f"Build unvollständig, index.html fehlt: {new_site}")
    releases = root / releases_dir / slug
    live = root / slug
    staging = _unique(releases / f"{release_id}{NEW_SUFFIX}")
    try:
        releases.mkdir(parents=True, exist_ok=True)
        shutil.copytree(new_site, staging)
        marker = {"release": release_id, "published": datetime.now().isoformat(timespec="seconds")}
        (staging / MARKER).write_text(json.dumps(marker | (meta or {}), indent=2), "utf-8")
        if len(_files(staging)) != len(_files(new_site)):
            raise PublishError("Kopie unvollständig (Anzahl Dateien weicht ab)")
    except (OSError, PublishError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise PublishError(f"Kopieren in den Versionsordner fehlgeschlagen: {exc}") from exc

    result = PublishResult(release_id=release_id, method="switch")
    if not live.exists():
        try:
            staging.rename(live)
        except OSError as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise PublishError(f"Website konnte nicht angelegt werden: {exc}") from exc
    else:
        previous = read_marker(live).get("release") or f"vor-{release_id}"
        result.previous_release = previous
        archived = _unique(releases / previous)
        try:
            live.rename(archived)
        except OSError:
            # Rückfall: gesperrte Datei o. Ä. → spiegeln statt umschalten
            try:
                _mirror(staging, live)
            except OSError as exc:
                raise PublishError(
                    f"Umschalten und Spiegeln fehlgeschlagen, Website evtl. gemischt: {exc}"
                ) from exc
            result.method = "mirror"
            shutil.rmtree(staging, ignore_errors=True)
        else:
            try:
                staging.rename(live)
            except OSError as exc:
                archived.rename(live)  # alte Version zurück
                shutil.rmtree(staging, ignore_errors=True)
                raise PublishError(
                    f"Umschalten fehlgeschlagen, alte Version bleibt: {exc}"
                ) from exc

    result.pruned = _prune(releases, keep_releases, staging)
    return result


@dataclass(frozen=True)
class Release:
    id: str
    published: str | None
    live: bool


def list_releases(root: Path, releases_dir: str, slug: str) -> list[Release]:
    """Ausgelieferte und frühere Versionen einer Website, neueste zuerst."""
    live = root / slug
    found = []
    if live.is_dir():
        marker = read_marker(live)
        found.append(Release(marker.get("release", "?"), marker.get("published"), live=True))
    releases = root / releases_dir / slug
    if releases.is_dir():
        for path in sorted(releases.iterdir(), key=lambda p: p.name, reverse=True):
            if path.is_dir() and not path.name.endswith(NEW_SUFFIX):
                marker = read_marker(path)
                found.append(Release(path.name, marker.get("published"), live=False))
    return found


@dataclass(frozen=True)
class RollbackResult:
    release_id: str
    previous_release: str


def rollback(
    *,
    root: Path,
    slug: str,
    releases_dir: str,
    release_id: str | None = None,
    prepare: Callable[[Path], None] | None = None,
) -> RollbackResult:
    """Schaltet ``root/slug`` auf eine frühere Version zurück (zwei Umbenennungen).

    Ohne ``release_id`` die neueste frühere Version. Die bisher ausgelieferte Version
    wandert in den Versionsordner und steht damit selbst für ein Zurückschalten bereit.
    ``prepare`` bekommt den Ordner der früheren Version vor dem Umschalten (z. B. um die
    Zugriffsregel auf den heutigen Stand zu bringen).
    """
    live = root / slug
    releases = root / releases_dir / slug
    candidates = [r for r in list_releases(root, releases_dir, slug) if not r.live]
    if not candidates:
        raise PublishError(f"Keine frühere Version von '{slug}' vorhanden")
    if release_id is None:
        chosen = candidates[0].id
    elif release_id in {r.id for r in candidates}:
        chosen = release_id
    else:
        known = ", ".join(r.id for r in candidates)
        raise PublishError(
            f"Version '{release_id}' von '{slug}' gibt es nicht (vorhanden: {known})"
        )
    source = releases / chosen
    if not (source / "index.html").is_file():
        raise PublishError(f"Version '{chosen}' ist unvollständig (index.html fehlt)")
    if prepare is not None:
        prepare(source)
    if not live.exists():
        source.rename(live)
        return RollbackResult(chosen, "")
    current = read_marker(live).get("release") or f"vor-{chosen}"
    archived = _unique(releases / current)
    try:
        live.rename(archived)
    except OSError as exc:
        raise PublishError(
            f"Zurückschalten nicht möglich (Datei gesperrt?), Website unverändert: {exc}"
        ) from exc
    try:
        source.rename(live)
    except OSError as exc:
        archived.rename(live)
        raise PublishError(f"Zurückschalten fehlgeschlagen, Website unverändert: {exc}") from exc
    return RollbackResult(chosen, archived.name)


def replace_dir(new: Path, target: Path) -> None:
    """Ersetzt ``target`` durch eine Kopie von ``new`` (für die Vorschau, ohne Versionen)."""
    staging = _unique(target.with_name(target.name + NEW_SUFFIX))
    old = target.with_name(target.name + ".alt")
    shutil.rmtree(old, ignore_errors=True)
    try:
        shutil.copytree(new, staging)
        if target.exists():
            target.rename(old)
        staging.rename(target)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)
        if old.exists() and not target.exists():
            old.rename(target)
        raise
    shutil.rmtree(old, ignore_errors=True)
