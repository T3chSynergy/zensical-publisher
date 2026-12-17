from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from tests.conftest import write
from zensical_publisher.access import (
    AccessError,
    prepare_releases,
    prepare_site,
    site_web_config,
    verify_site,
)
from zensical_publisher.config import Access

AUTH = "./system.webServer/security/authorization"


def test_lesegruppen() -> None:
    root = ET.fromstring(site_web_config([r"FIRMA\Wissen-Lesen", "FIRMA\\A&B"]))
    auth = root.find(AUTH)
    assert auth is not None
    assert auth[0].tag == "clear"
    assert auth[1].attrib == {"accessType": "Allow", "roles": "FIRMA\\Wissen-Lesen, FIRMA\\A&B"}
    hidden = root.find("./system.webServer/security/requestFiltering/hiddenSegments/add")
    assert hidden is not None
    assert hidden.attrib["segment"] == ".publisher-release.json"
    remove = root.find("./system.webServer/security/requestFiltering/hiddenSegments/remove")
    assert remove is not None
    assert remove.attrib["segment"] == ".publisher-release.json"


def test_ohne_gruppen_alle_angemeldeten() -> None:
    auth = ET.fromstring(site_web_config([])).find(AUTH)
    assert auth is not None
    assert auth[1].attrib == {"accessType": "Allow", "users": "*"}


def test_schreiben_und_pruefen(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(AccessError):
        verify_site(Access.WEBCONFIG, site)
    prepare_site(Access.WEBCONFIG, site, ["G"])
    verify_site(Access.WEBCONFIG, site)
    write(site / "web.config", "<configuration/>")
    with pytest.raises(AccessError, match="keine Leseregel"):
        verify_site(Access.WEBCONFIG, site)


def test_ohne_zugriffsregeln(tmp_path: Path) -> None:
    prepare_site(Access.NONE, tmp_path, ["G"])
    verify_site(Access.NONE, tmp_path)
    prepare_releases(Access.NONE, tmp_path / "_releases")
    assert not any(tmp_path.iterdir())


def test_versionen_gesperrt(tmp_path: Path) -> None:
    releases = tmp_path / "_releases"
    prepare_releases(Access.WEBCONFIG, releases)
    root = ET.parse(releases / "web.config").getroot()
    hidden = root.find("./system.webServer/security/requestFiltering/hiddenSegments/add")
    assert hidden is not None
    assert hidden.attrib["segment"] == "_releases"
    # Vorher entfernen: Steht der Eintrag schon auf Ebene der Site, wäre er sonst doppelt
    segments = root.find("./system.webServer/security/requestFiltering/hiddenSegments")
    assert segments is not None
    assert [e.tag for e in segments] == ["remove", "add"]
