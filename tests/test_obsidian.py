from pathlib import Path

from tests.conftest import write
from zensical_publisher.obsidian import check_settings, convert, slugify

FILES = [
    "index.md",
    "grundlagen/seite.md",
    "grundlagen/Seite B.md",
    "grundlagen/assets/bild.png",
    "grundlagen/assets/merkblatt.pdf",
    "archiv/seite.md",
]


def conv(text: str, md: str = "grundlagen/seite.md") -> tuple[str, list[str]]:
    result = convert(text, md, FILES)
    return result.text, [str(f) for f in result.findings]


def test_callout_einfach_und_einklappbar() -> None:
    text, _ = conv(
        "Text davor\n> [!warning] Achtung\n> Zeile 1\n>\n> Zeile 2\nDanach\n"
        "\n> [!tip]- Zu\n> versteckt\n\n> [!info]+\n> offen\n"
    )
    assert text == (
        'Text davor\n\n!!! warning "Achtung"\n    Zeile 1\n\n    Zeile 2\n\nDanach\n'
        '\n??? tip "Zu"\n    versteckt\n\n???+ info\n    offen\n'
    )


def test_callout_verschachtelt_unbekannter_typ_und_anfuehrungszeichen() -> None:
    text, _ = conv('> [!Merke] Das "Wichtigste"\n> außen\n> > [!note]\n> > innen\n')
    assert text == (
        '!!! note "Das &quot;Wichtigste&quot;"\n    außen\n\n    !!! note\n        innen\n'
    )
    text, _ = conv("> [!Merke]\n> x\n")
    assert text == '!!! note "Merke"\n    x\n'


def test_gewoehnliches_zitat_und_code_bleiben() -> None:
    src = (
        "> nur ein Zitat\n\n```\n> [!note]\n![](a.pdf) [[seite]]\n```\n"
        "`[[seite]]` und `![](x.pdf)`\n"
    )
    text, findings = conv(src)
    assert text == src
    assert findings == []


def test_eingebettete_anhaenge_werden_links() -> None:
    text, findings = conv(
        "![](assets/merkblatt.pdf)\n![Merkblatt Eingang](<assets/mein antrag.docx>)\n"
        "![Diagramm](assets/bild.png)\n![](https://example.com/x.pdf)\n"
    )
    assert text == (
        "[merkblatt.pdf](assets/merkblatt.pdf)\n"
        "[Merkblatt Eingang](<assets/mein antrag.docx>)\n"
        "![Diagramm](assets/bild.png)\n![](https://example.com/x.pdf)\n"
    )
    assert findings == []


def test_bild_ohne_beschreibung_wird_gemeldet() -> None:
    _, findings = conv("Absatz\n\n![](assets/bild.png)\n")
    assert findings == ["grundlagen/seite.md:3: Bild ohne Beschreibungstext: assets/bild.png"]


def test_wikilinks() -> None:
    text, findings = conv(
        "[[Seite B]] [[index|Start]] [[seite#Übersicht Größe]] [[#Abschnitt]] "
        "[[archiv/seite]] [[gibtsnicht]] [[seite#^block1]]\n",
        md="grundlagen/seite.md",
    )
    assert text == (
        "[Seite B](Seite%20B.md) [Start](../index.md)"
        " [seite > Übersicht Größe](seite.md#ubersicht-groe)"
        " [Abschnitt](#abschnitt) [archiv/seite](../archiv/seite.md) gibtsnicht"
        " [seite > ^block1](seite.md)\n"
    )
    assert findings == ["grundlagen/seite.md:1: Wikilink-Ziel nicht gefunden: [[gibtsnicht]]"]


def test_wikilink_mehrdeutig() -> None:
    text, findings = conv("[[seite]]\n", md="index.md")
    assert text == "[seite](archiv/seite.md)\n"
    assert findings == ["index.md:1: Wikilink mehrdeutig, verwendet: archiv/seite.md"]


def test_wiki_einbettungen() -> None:
    text, findings = conv("![[bild.png|300]] ![[bild.png|Logo]] ![[merkblatt.pdf]] ![[Seite B]]\n")
    assert text == (
        "![](assets/bild.png) ![Logo](assets/bild.png) "
        "[merkblatt.pdf](assets/merkblatt.pdf) [Seite B](Seite%20B.md)\n"
    )
    assert findings == [
        "grundlagen/seite.md:1: Bild ohne Beschreibungstext: bild.png",
        "grundlagen/seite.md:1: Einbetten von Seiten wird nicht unterstützt, als Link dargestellt:"
        " Seite B",
    ]


def test_slugify_wie_zensical() -> None:
    assert slugify("Übersicht Größe & Maße") == "ubersicht-groe-mae"


def test_einstellungen(tmp_path: Path) -> None:
    assert check_settings(tmp_path) == []
    write(
        tmp_path / ".obsidian" / "app.json",
        '{"useMarkdownLinks": true, "newLinkFormat": "relative"}',
    )
    assert check_settings(tmp_path) == []
    write(tmp_path / ".obsidian" / "app.json", '{"newLinkFormat": "shortest"}')
    assert len(check_settings(tmp_path)) == 2
    write(tmp_path / ".obsidian" / "app.json", "kaputt")
    assert check_settings(tmp_path) == [".obsidian/app.json ist nicht lesbar"]
