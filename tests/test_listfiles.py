from zensical_publisher.listfiles import (
    expand,
    expand_braces,
    find_entries,
    intro_line,
    parse_spec,
    tree_lines,
)

FILES = [
    "index.md",
    "sibling/sibling.pdf",
    "topic/assets/hidden.png",
    "topic/index.md",
    "topic/local.pdf",
    "topic/nested/nested.docx",
    "topic/Protokoll 2026.pdf",
]


def rels(md: str, glob: str) -> list[str]:
    entries = find_entries(md, FILES, parse_spec(glob))
    assert entries is not None
    return [e.rel for e in entries]


def test_wie_im_vorgaengerprojekt() -> None:
    # Fälle aus zensical.listfiles.Tests.ps1 des alten Projekts
    spec = "{*,**/*} | exclude={index.md,**/index.md} | exclude={assets/**,**/assets/**}"
    assert rels("topic/index.md", spec) == ["local.pdf", "nested/nested.docx", "Protokoll 2026.pdf"]
    assert rels("topic/index.md", "../sibling/{*,**/*}") == ["../sibling/sibling.pdf"]
    entries = find_entries("topic/index.md", FILES, parse_spec(spec))
    assert entries is not None
    assert tree_lines([e for e in entries if "Protokoll" not in e.name], desc=False) == [
        "- [local.pdf](local.pdf)",
        "- **nested/**",
        "    - [nested.docx](nested/nested.docx)",
    ]


def test_sortierung_und_typen() -> None:
    assert rels("topic/index.md", "*.{PDF,docx}") == ["local.pdf", "Protokoll 2026.pdf"]
    assert rels("topic/index.md", "*.pdf | sort=absteigend") == ["Protokoll 2026.pdf", "local.pdf"]
    assert rels("index.md", "topic/*.pdf") == ["topic/local.pdf", "topic/Protokoll 2026.pdf"]


def test_bereich_wird_nicht_verlassen() -> None:
    assert find_entries("topic/index.md", FILES, parse_spec("../../*")) is None
    assert find_entries("index.md", FILES, parse_spec("/etc/*")) is None
    assert find_entries("index.md", FILES, parse_spec(r"C:\daten\*")) is None
    # ** im Glob darf nicht in Nachbarordner greifen
    assert rels("topic/index.md", "**") == [
        "assets/hidden.png",
        "index.md",
        "local.pdf",
        "nested/nested.docx",
        "Protokoll 2026.pdf",
    ]


def test_klammern_und_einleitung() -> None:
    assert sorted(expand_braces("{a,b}/*.{x,y}")) == ["a/*.x", "a/*.y", "b/*.x", "b/*.y"]
    assert intro_line("protokolle/*.PDF") == "Dateien in `protokolle` vom Typ `.pdf`:"
    assert intro_line("p/*.{pdf, docx}") == "Dateien in `p` vom Typ `.pdf`, `.docx`:"
    assert intro_line("{*,**/*}") == "Dateien passend zu `{*,**/*}`:"


def test_ersetzen_im_text() -> None:
    text = "# Topic\n\n[listfiles: *.pdf]\n\nEnde\n"
    out = expand(text, "topic/index.md", FILES)
    assert out.findings == []
    assert "- [Protokoll 2026.pdf](Protokoll%202026.pdf)" in out.text
    assert "[listfiles:" not in out.text
    assert out.text.endswith("<!-- auto-listfiles:end -->\n\nEnde\n")


def test_alter_erzeugter_block_wird_erneuert() -> None:
    alt = (
        "[listfiles: *.pdf]\n<!-- auto-listfiles:spec *.pdf -->\n<!-- auto-listfiles:start -->\n"
        "- [weg.pdf](weg.pdf)\n<!-- auto-listfiles:end -->\nText\n"
        "<!-- auto-listfiles:pattern *.docx -->\n<!-- auto-listfiles:start -->\n"
        "- alt\n<!-- auto-listfiles:end -->\n"
    )
    out = expand(alt, "topic/index.md", FILES).text
    assert "weg.pdf" not in out
    assert "- alt" not in out
    assert out.count("<!-- auto-listfiles:start -->") == 2
    assert "Keine Dateien gefunden." in out


def test_ungueltiger_pfad_wird_gemeldet() -> None:
    out = expand("a\n\n[listfiles: ../../*]\n", "topic/index.md", FILES)
    assert [str(f) for f in out.findings] == [
        "topic/index.md:3: listfiles: Pfad verlässt den Bereich: ../../*"
    ]
    assert "Keine Dateien gefunden." in out.text


def test_code_bloecke_bleiben_unveraendert() -> None:
    text = "```markdown\n[listfiles: topic/*.pdf]\n```\n\n[listfiles: topic/*.pdf]\n"
    result = expand(text, "index.md", FILES)
    assert result.text.startswith("```markdown\n[listfiles: topic/*.pdf]\n```\n")
    assert "local.pdf" in result.text
    assert result.text.count("[listfiles:") == 1


def test_fundstelle_nach_code_block() -> None:
    text = "~~~\nx\n~~~\n[listfiles: ../../*.pdf]\n"
    assert expand(text, "index.md", FILES).findings[0].line == 4
