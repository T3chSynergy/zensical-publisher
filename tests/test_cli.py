import io

import pytest

from zensical_publisher import __version__
from zensical_publisher.cli import main
from zensical_publisher.exitcodes import ExitCode


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_info_nennt_zensical() -> None:
    out = io.StringIO()
    assert main(["info"], out=out) == ExitCode.OK
    text = out.getvalue()
    assert "zensical-publisher" in text
    assert "Zensical 0." in text


def test_ohne_befehl_hilfe_und_abbruch() -> None:
    out = io.StringIO()
    assert main([], out=out) == ExitCode.ABORTED
    assert "BEFEHL" in out.getvalue()
