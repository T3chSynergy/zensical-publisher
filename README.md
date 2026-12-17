# zensical-publisher

Markdown-Ordner vom Fileserver mit [Zensical](https://zensical.org) zu
statischen Websites bauen und im IIS veröffentlichen, zeitgesteuert oder auf
Knopfdruck.

> **Status:** Gerüst. Konzept und Fahrplan stehen in
> [docs/architecture.md](docs/architecture.md); die Funktionen entstehen
> Schritt für Schritt in eigenen Pull Requests.

## Worum geht es?

- **Autoren arbeiten auf dem Fileserver.** Sie pflegen Markdown-Dateien,
  Bilder und Anhänge (PDF, Word …) in ihrem Bereichsordner, am liebsten mit
  [Obsidian](https://obsidian.md). Der Publisher schreibt dort nie etwas hinein.
- **Je Bereich eine Website.** Ein Ordner wird eine Website, oder jeder
  Unterordner der ersten Ebene wird eine eigene.
- **Sicher veröffentlichen.** Gebaut wird in einem Arbeitsordner. Erst wenn der
  Build gelungen und geprüft ist, wird umgeschaltet; die vorige Version bleibt
  für ein Rollback liegen.
- **Lesegruppen je Bereich.** Der Zugriff wird über eine erzeugte `web.config`
  (IIS-URL-Autorisierung) geregelt, nicht über Ordnerrechte von Hand.

```text
Fileserver (SMB)                 zensical-publisher                 IIS-Site "wissen"
\\fs01\Wissen\Vertrieb   ──►  einlesen, Obsidian übersetzen,  ──►  /vertrieb/
\\fs01\Wissen\Technik\*  ──►  Dateilisten, zensical build,    ──►  /technik-a/, /technik-b/
                              prüfen, umschalten
```

## Entwicklung

Voraussetzungen: Python 3.14 und [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # virtuelle Umgebung inkl. Entwicklungswerkzeugen anlegen
uv run zensical-publisher info
uv run pytest                # Tests, inkl. Probebau einer Beispiel-Website
uv run mypy                  # Typprüfung
uv run ruff check .          # Linter
uv run ruff format .         # Formatierung
uvx pre-commit install       # Prüfungen vor jedem Commit
```

### Neutralitätsprüfung

Das Repository ist öffentlich und enthält keine Hinweise auf die Organisation,
die es einsetzt (siehe [CLAUDE.md](CLAUDE.md)). `scripts/check_neutral.py` sucht
nach verbotenen Begriffen aus einer Liste, die nicht im Repository liegt:

- lokal: `.neutral-terms.txt` im Repository-Ordner (von Git ignoriert), eine
  Zeile je Begriff,
- in GitHub Actions: Secret `NEUTRAL_TERMS` mit demselben Inhalt.

Treffer werden nur mit Datei, Zeile und Nummer des Begriffs gemeldet, nie im
Klartext.

## Lizenz

[MIT](LICENSE)
