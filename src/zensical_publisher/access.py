"""Zugriffsregeln für die IIS-Site erzeugen (austauschbarer Baustein).

``webconfig``: In jede Website kommt eine ``web.config`` mit IIS-URL-Autorisierung. Sie
gilt für die Website und alles darunter und wechselt beim Umschalten zusammen mit dem
Inhalt. Voraussetzungen am IIS (einmalig): Rollendienst „URL-Autorisierung“,
Windows-Authentifizierung an, anonyme Authentifizierung aus, und in der Wurzel der Site
keine Regel, die allen Lesen erlaubt. Fehlt die Datei in einer Website, ist sie damit
gesperrt statt offen.

Eine spätere Umsetzung für NTFS-Rechte bekäme dieselbe Schnittstelle
(``prepare_site``/``verify_site``/``prepare_releases``).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

from zensical_publisher.config import Access
from zensical_publisher.publish import MARKER

WEB_CONFIG = "web.config"
HEADER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<!-- Erzeugt von zensical-publisher. Änderungen hier gehen beim nächsten Lauf verloren. -->\n"
)


class AccessError(Exception):
    """Zugriffsregel fehlt oder ist ungültig; die Website wird nicht umgeschaltet."""


def site_web_config(read_groups: Sequence[str]) -> str:
    if read_groups:
        allow = f'        <add accessType="Allow" roles={quoteattr(", ".join(read_groups))} />'
    else:
        allow = '        <add accessType="Allow" users="*" />'
    return (
        HEADER + "<configuration>\n"
        "  <system.webServer>\n"
        "    <security>\n"
        "      <authorization>\n"
        "        <clear />\n"
        f"{allow}\n"
        "      </authorization>\n"
        "      <requestFiltering>\n"
        "        <hiddenSegments>\n"
        f"          <remove segment={quoteattr(MARKER)} />\n"
        f"          <add segment={quoteattr(MARKER)} />\n"
        "        </hiddenSegments>\n"
        "      </requestFiltering>\n"
        "    </security>\n"
        "  </system.webServer>\n"
        "</configuration>\n"
    )


def releases_web_config(releases_dir: str) -> str:
    """Sperrt den Ordner mit den früheren Versionen.

    Über ``hiddenSegments`` statt einer Deny-Regel: Die ``web.config`` in den Versionen
    leert mit ``<clear />`` geerbte Autorisierungsregeln, aber keine ``hiddenSegments``.
    ``<remove>`` vor ``<add>``: Steht derselbe Eintrag schon auf Ebene der Site
    (``Install-ZpIisSite.ps1``), wäre ein doppelter Eintrag ein Fehler 500.
    """
    return (
        HEADER + "<!-- Frühere Versionen sind für niemanden abrufbar (HTTP 404). -->\n"
        "<configuration>\n"
        "  <system.webServer>\n"
        "    <security>\n"
        "      <requestFiltering>\n"
        "        <hiddenSegments>\n"
        f"          <remove segment={quoteattr(releases_dir)} />\n"
        f"          <add segment={quoteattr(releases_dir)} />\n"
        "        </hiddenSegments>\n"
        "      </requestFiltering>\n"
        "    </security>\n"
        "  </system.webServer>\n"
        "</configuration>\n"
    )


def previews_web_config() -> str:
    """Sperrt den Ordner der Vorschauen; jede Vorschau gibt nur ihre Bearbeiter frei."""
    return (
        HEADER + "<!-- Nur über die web.config der einzelnen Vorschau abrufbar. -->\n"
        "<configuration>\n"
        "  <system.webServer>\n"
        "    <security>\n"
        "      <authorization>\n"
        "        <clear />\n"
        "      </authorization>\n"
        "    </security>\n"
        "  </system.webServer>\n"
        "</configuration>\n"
    )


def prepare_site(mode: Access, site_dir: Path, read_groups: Sequence[str]) -> None:
    """Schreibt die Zugriffsregel in den fertigen Build (vor Vergleich und Veröffentlichen)."""
    if mode is Access.WEBCONFIG:
        (site_dir / WEB_CONFIG).write_text(site_web_config(read_groups), encoding="utf-8")


def _allowed(path: Path) -> list[ET.Element]:
    try:
        root = ET.parse(path).getroot()  # noqa: S314 - selbst erzeugte Datei
    except (OSError, ET.ParseError) as exc:
        raise AccessError(f"{WEB_CONFIG} fehlt oder ist ungültig: {exc}") from exc
    return root.findall("./system.webServer/security/authorization/add[@accessType='Allow']")


def verify_site(mode: Access, site_dir: Path) -> None:
    """Prüft vor dem Umschalten, dass die Zugriffsregel vorhanden und gültig ist."""
    if mode is not Access.WEBCONFIG:
        return
    if not _allowed(site_dir / WEB_CONFIG):
        raise AccessError(f"{WEB_CONFIG} enthält keine Leseregel")


def _write_if_changed(target: Path, wanted: str) -> None:
    try:
        current = target.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current != wanted:
        target.write_text(wanted, encoding="utf-8")


def prepare_releases(mode: Access, releases_root: Path) -> None:
    """Sperrt den Ordner mit den früheren Versionen für alle Besucher."""
    if mode is not Access.WEBCONFIG:
        return
    releases_root.mkdir(parents=True, exist_ok=True)
    _write_if_changed(releases_root / WEB_CONFIG, releases_web_config(releases_root.name))


def prepare_previews(mode: Access, previews_root: Path) -> None:
    """Sperrt den Ordner der Vorschauen für alle, die keine eigene Regel freigibt."""
    if mode is not Access.WEBCONFIG:
        return
    previews_root.mkdir(parents=True, exist_ok=True)
    _write_if_changed(previews_root / WEB_CONFIG, previews_web_config())
