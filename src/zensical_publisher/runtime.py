"""Sperre gegen parallele Läufe (Zeitplan und Knopfdruck gleichzeitig)."""

from __future__ import annotations

import os
from pathlib import Path
from types import TracebackType
from typing import IO, Self

LOCK_FILE = "zensical-publisher.lock"


class LockError(Exception):
    pass


class RunLock:
    """Betriebssystem-Sperre auf einer Datei.

    Stirbt der Prozess, gibt das Betriebssystem die Sperre frei; eine liegengebliebene
    Datei blockiert also keinen späteren Lauf (anders als die Zeitsperre des
    Vorgängerprojekts).
    """

    def __init__(self, file: Path) -> None:
        self.file = file
        self._fh: IO[bytes] | None = None

    def __enter__(self) -> Self:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        fh = self.file.open("a+b")
        try:
            if os.name == "nt":  # pragma: no cover - nur unter Windows
                import msvcrt  # noqa: PLC0415

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined,unused-ignore]
            else:
                import fcntl  # noqa: PLC0415

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined,unused-ignore]
        except OSError as exc:
            fh.close()
            raise LockError(
                f"Ein anderer Lauf ist noch aktiv (Sperrdatei {self.file} ist belegt)"
            ) from exc
        self._fh = fh
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None
