from pathlib import Path

from scripts.check_ps_encoding import BOM, main, problems


def test_problems() -> None:
    assert problems(BOM + b"a\r\nb\r\n") == []
    assert problems(b"a\r\n") == ["ohne UTF-8-BOM"]
    assert problems(BOM + b"a\nb\r\n") == ["Zeilenenden nicht CRLF"]


def test_skripte_im_repo_sind_korrekt() -> None:
    files = [str(p) for p in Path("deploy/windows").glob("*.ps*1")]
    assert files
    assert main(files) == 0
