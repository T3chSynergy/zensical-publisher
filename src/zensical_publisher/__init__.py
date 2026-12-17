"""zensical-publisher: Markdown-Ordner vom Fileserver mit Zensical bauen und veröffentlichen."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("zensical-publisher")
except PackageNotFoundError:  # pragma: no cover - nur ohne Installation
    __version__ = "0.0.0"
