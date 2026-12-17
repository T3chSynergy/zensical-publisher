import subprocess
from pathlib import Path

import pytest
from scripts import check_neutral


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)  # noqa: S607


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    (tmp_path / "ok.md").write_text("Beispiel mit fs01 und firma.local\n", encoding="utf-8")
    (tmp_path / "doku.md").write_text("Zeile 1\nHier steht Musterstadt drin\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    return tmp_path


def test_parse_terms_ignoriert_kommentare_und_leerzeilen() -> None:
    assert check_neutral.parse_terms("# Kommentar\n\nMusterstadt  # Ort\n  ABC \n") == [
        "musterstadt",
        "abc",
    ]


def test_ohne_liste_wird_uebersprungen(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(check_neutral.TERMS_ENV, raising=False)
    assert check_neutral.main(["--root", str(repo)]) == 0
    assert "übersprungen" in capsys.readouterr().out


def test_treffer_ohne_klartext(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(check_neutral.TERMS_ENV, "nichtvorhanden\nmusterSTADT")
    assert check_neutral.main(["--root", str(repo)]) == 1
    err = capsys.readouterr().err
    assert "doku.md:2: verbotener Begriff Nr. 2" in err
    assert "musterstadt" not in err.casefold()


def test_liste_aus_lokaler_datei(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(check_neutral.TERMS_ENV, raising=False)
    (repo / check_neutral.TERMS_FILE).write_text("Musterstadt\n", encoding="utf-8")
    assert check_neutral.main(["--root", str(repo)]) == 1


def test_dateiname_wird_geprueft(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(check_neutral.TERMS_ENV, "geheimprojekt")
    (repo / "geheimprojekt.md").write_text("harmlos\n", encoding="utf-8")
    git(repo, "add", ".")
    assert check_neutral.main(["--root", str(repo)]) == 1


def test_commit_nachrichten(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "Basis")
    (repo / "neu.md").write_text("harmlos\n", encoding="utf-8")
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-qm",
        "Fix für Musterstadt",
    )
    monkeypatch.setenv(check_neutral.TERMS_ENV, "musterstadt")
    (repo / "doku.md").write_text("bereinigt\n", encoding="utf-8")
    git(repo, "add", ".")
    assert check_neutral.main(["--root", str(repo)]) == 0
    assert check_neutral.main(["--root", str(repo), "--commits", "HEAD~1..HEAD"]) == 1
