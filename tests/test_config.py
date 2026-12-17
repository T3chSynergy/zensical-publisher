from pathlib import Path

import pytest

from zensical_publisher.config import ConfigError, load_config, parse_config


def base(**site: object) -> dict[str, object]:
    entry = {"name": "Vertrieb", "path": "quelle", "slug": "vertrieb"} | site
    return {"publish": {"root": "web"}, "sites": [entry]}


def test_minimal_und_relative_pfade(tmp_path: Path) -> None:
    cfg = parse_config(base(), tmp_path)
    assert cfg.publish.root == tmp_path / "web"
    assert cfg.runtime.work_dir == tmp_path / "work"
    assert cfg.sites[0].path == tmp_path / "quelle"
    assert cfg.publish.keep_releases == 3


def test_unc_pfad_bleibt(tmp_path: Path) -> None:
    cfg = parse_config(base(path=r"\\fs01\Wissen\Vertrieb"), tmp_path)
    assert str(cfg.sites[0].path) == r"\\fs01\Wissen\Vertrieb"


def test_vorgaben_und_ueberschreiben(tmp_path: Path) -> None:
    cfg = parse_config(base(strict=True), tmp_path)
    site = cfg.sites[0]
    assert cfg.site_value(site, "strict") is True
    assert cfg.site_value(site, "max_delete_ratio") == 0.3
    assert ".obsidian" in cfg.site_value(site, "ignore")


@pytest.mark.parametrize(
    ("data", "fehler"),
    [
        (base(slug="Vertrieb"), "slug"),
        (base(slug="_releases"), "slug"),
        (base(slug="assets"), "reserviert"),
        (base(farbe="blau"), "farbe"),
        (base(mode="ordner"), "mode"),
        (base(mode="subfolders"), "subfolder"),
        (base(exclude=["x"]), "exclude"),
        (base(read_groups=["A, B"]), "read_groups"),
        ({"sites": []}, "publish"),
    ],
)
def test_ungueltige_eintraege(tmp_path: Path, data: dict[str, object], fehler: str) -> None:
    with pytest.raises(ConfigError, match=fehler):
        parse_config(data, tmp_path)


def test_doppelter_slug_und_name(tmp_path: Path) -> None:
    data = base()
    data["sites"] = [
        {"name": "A", "path": "a", "slug": "x"},
        {"name": "B", "path": "b", "slug": "x"},
    ]
    with pytest.raises(ConfigError, match="doppelt"):
        parse_config(data, tmp_path)
    data["sites"] = [
        {"name": "A", "path": "a", "slug": "x"},
        {"name": "a", "path": "b", "slug": "y"},
    ]
    with pytest.raises(ConfigError, match="doppelt"):
        parse_config(data, tmp_path)


def test_ueberschneidende_quellordner(tmp_path: Path) -> None:
    data = base()
    data["sites"] = [
        {"name": "A", "path": r"\\fs01\Wissen", "slug": "a"},
        {"name": "B", "path": r"\\FS01\wissen\Technik", "slug": "b"},
    ]
    with pytest.raises(ConfigError, match="überschneiden"):
        parse_config(data, tmp_path)
    data["sites"] = [
        {"name": "A", "path": r"\\fs01\Wissen\Tech", "slug": "a"},
        {"name": "B", "path": r"\\fs01\Wissen\Technik", "slug": "b"},
    ]
    assert len(parse_config(data, tmp_path).sites) == 2


def test_datei_fehlt_oder_kaputt(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="nicht gefunden"):
        load_config(tmp_path / "fehlt.yaml")
    kaputt = tmp_path / "config.yaml"
    kaputt.write_text("sites: [\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML"):
        load_config(kaputt)
    kaputt.write_text("- liste\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML-Objekt"):
        load_config(kaputt)


def test_beispielkonfiguration_ist_gueltig() -> None:
    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root / "config.example.yaml")
    assert [s.slug for s in cfg.sites] == ["vertrieb", "technik-{subfolder}"]
    assert cfg.zensical.defaults_file == root / "zensical.defaults.toml"


def test_unterordner_eintrag(tmp_path: Path) -> None:
    data = base(name="Technik – {subfolder}", mode="subfolders", exclude=["_Archiv"])
    del data["sites"][0]["slug"]  # type: ignore[index]
    site = parse_config(data, tmp_path).sites[0]
    assert site.slug_template() == "{subfolder}"
    with pytest.raises(ConfigError, match="slug braucht"):
        parse_config(base(name="T {subfolder}", mode="subfolders", slug="technik"), tmp_path)
    cfg = parse_config(
        base(name="T {subfolder}", mode="subfolders", slug="t-{subfolder}"), tmp_path
    )
    assert cfg.sites[0].slug_template() == "t-{subfolder}"
