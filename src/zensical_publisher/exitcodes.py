"""Exit-Codes für Aufgabenplanung und Portal (siehe docs/architecture.md)."""

from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    """Alles erfolgreich."""
    WARNINGS = 1
    """Lauf vollständig, aber mit Warnungen (z. B. tote Links, fehlende Bildbeschreibungen)."""
    PARTIAL_FAILURE = 2
    """Mindestens eine Website nicht veröffentlicht (Build-Fehler, Löschschutz, Ziel fehlt)."""
    ABORTED = 3
    """Lauf abgebrochen (Konfiguration fehlerhaft, Sperre, Abbruch im Portal)."""
