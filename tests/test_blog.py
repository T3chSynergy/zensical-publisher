from pathlib import Path
from typing import Any

from tests.conftest import write
from zensical_publisher.blog import (
    date_from_name,
    has_blog,
    plugin_config,
    prepare,
    split_front_matter,
    with_date,
)


def test_datum_aus_dateiname() -> None:
    assert date_from_name("2026-04-15-teamrunde.md") == "2026-04-15"
    assert date_from_name("2026-04-15.md") == "2026-04-15"
    assert date_from_name("2026-04-teamrunde.md") is None
    assert date_from_name("teamrunde.md") is None


def test_kopf_lesen_und_datum_setzen() -> None:
    assert split_front_matter("# Titel\n") == (None, "# Titel\n")
    meta, rest = split_front_matter("---\ntitle: A\n---\n# A\n")
    assert meta == {"title": "A"}
    assert rest == "# A\n"
    assert split_front_matter("---\n: [\n---\n")[0] == {}
    assert with_date("# A\n", "2026-04-15") == "---\ndate: 2026-04-15\n---\n\n# A\n"
    assert with_date("---\ntitle: A\n---\n# A\n", "2026-04-15") == (
        "---\ndate: 2026-04-15\ntitle: A\n---\n# A\n"
    )


def test_prepare_ergaenzt_datum_und_entfernt_beitrag_ohne(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    assert not has_blog(docs)
    write(docs / "blog" / "posts" / "2026-04-15-a.md", "# A\n")
    write(docs / "blog" / "posts" / "b.md", "---\ndate: 2026-03-01\n---\n# B\n")
    write(docs / "blog" / "posts" / "c.md", "# C\n")
    assert has_blog(docs)

    result = prepare(docs)

    assert (docs / "blog/posts/2026-04-15-a.md").read_text("utf-8").startswith("---\ndate: 2026")
    assert (docs / "blog/posts/b.md").read_text("utf-8").startswith("---\ndate: 2026-03-01")
    assert not (docs / "blog/posts/c.md").exists()
    assert result.removed == ["blog/posts/c.md"]
    assert "ohne Datum" in str(result.findings[0])


def test_blog_einstellungen_aus_vorgaben() -> None:
    defaults = {"project": {"site_name": "x", "plugins": {"blog": {"post_date_format": "long"}}}}
    rest, blog = plugin_config(defaults)
    assert rest == {"project": {"site_name": "x"}}
    assert blog == {"post_date_format": "long"}
    both: dict[str, Any] = {"project": {"plugins": {"blog": {}, "tags": {}}}}
    assert plugin_config(both) == ({"project": {"plugins": {"tags": {}}}}, {})
    assert plugin_config({"project": {}}) == ({"project": {}}, None)
