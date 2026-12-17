"""PowerShell-Dateien müssen UTF-8 mit BOM und CRLF sein.

Windows PowerShell 5.1 liest Skripte ohne BOM in der ANSI-Codepage, dann werden
Umlaute in Meldungen falsch angezeigt. Aufruf (von pre-commit): Dateinamen als Argumente.
Exit-Code 0 = alles in Ordnung, 1 = mindestens eine Datei falsch.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

BOM = b"\xef\xbb\xbf"


def problems(data: bytes) -> list[str]:
    found = []
    if not data.startswith(BOM):
        found.append("ohne UTF-8-BOM")
    if data.replace(b"\r\n", b"").count(b"\n"):
        found.append("Zeilenenden nicht CRLF")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    bad = 0
    for name in argv if argv is not None else sys.argv[1:]:
        for problem in problems(Path(name).read_bytes()):
            print(f"{name}: {problem}")
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
