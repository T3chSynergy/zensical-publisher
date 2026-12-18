# zensical-publisher

Markdown-Ordner vom Fileserver mit [Zensical](https://zensical.org) zu
statischen Websites bauen und im IIS veröffentlichen, zeitgesteuert oder auf
Knopfdruck.

> **Status:** Alle Schritte des Fahrplans fertig (1–8). Schritte 1–6: Websites bauen
> und sicher veröffentlichen (`folder` und `subfolders`), mit Dateilisten, Obsidian-Übersetzung, Blog,
> Lesegruppen, Fingerabdruck, Sperre, Logs und Alarmen; neue Bereiche aus einer
> Vorlage anlegen; Installation unter Windows mit IIS
> ([docs/betrieb-windows.md](docs/betrieb-windows.md)). Schritt 7 fertig: Portal im
> IIS für Bereiche, Läufe, Vorschau, Rollback und Zeitpläne
> ([docs/portal.md](docs/portal.md)). Schritt 8: Umstieg von der Vorgängerlösung mit
> Import, Parallelbetrieb und Umschalten ([docs/umstieg.md](docs/umstieg.md)).
> Konzept und Fahrplan stehen in [docs/architecture.md](docs/architecture.md).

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

## Benutzung

```bash
cp config.example.yaml config.yaml                      # anpassen
cp zensical.defaults.example.toml zensical.defaults.toml
zensical-publisher --config config.yaml validate        # prüfen, nichts bauen
zensical-publisher --config config.yaml plan            # bauen und Änderungen zeigen
zensical-publisher --config config.yaml run             # bauen und veröffentlichen
zensical-publisher new \\fs01\wissen\vertrieb --name Vertrieb   # neuer Bereich
```

| Befehl | Zweck |
| --- | --- |
| `validate` | Konfiguration prüfen und zusammenfassen; zeigt die Websites aus `subfolders` und meldet nicht erreichbare Quellordner |
| `plan [--site NAME]` | Bauen und mit der veröffentlichten Website vergleichen, ohne etwas zu ändern |
| `run [--site NAME] [--allow-mass-delete] [--force]` | Bauen und veröffentlichen (Versionsordner und Umschalten); unveränderte Quellen werden übersprungen, außer mit `--force` |
| `preview --site NAME` | Vorschau unter `/_vorschau/<slug>/` bauen; sichtbar nur für `edit_groups` und `portal.preview_groups` |
| `rollback --site NAME [--release ID]` | Website auf eine frühere Version zurückschalten (Vorgabe: die vorige); bleibt online, bis sich die Quelle ändert |
| `releases --site SLUG` | Ausgelieferte und vorrätige Versionen einer Website |
| `run --queued [--wait MINUTEN]` | Aufträge aus dem Portal abarbeiten (veröffentlichen, Vorschau, Rollback) |
| `portal init-db` | Portal-Datenbank anlegen oder auf den Stand bringen |
| `portal ensure-schedule --time HH:MM` | tägliche Zeitpläne für alle Websites anlegen, falls es keine gibt (Umzug aus der Aufgabenplanung) |
| `portal check-scheduler` | Wächter: meldet (Ereignis 2010), wenn die Zeitsteuerung des Portals steht oder Aufträge liegen bleiben |
| `new ZIEL --name NAME [--blog]` | Neuen Bereich aus der Vorlage anlegen (Startseite, Hilfeseiten für Autoren, Obsidian-Einstellungen); schreibt nur in einen neuen oder leeren Ordner und zeigt den Eintrag für `config.yaml` |
| `import PROJEKTE --plan DATEI` | Bereiche der Vorgängerlösung lesen und einen Plan (JSON) schreiben ([docs/umstieg.md](docs/umstieg.md)) |
| `import --apply DATEI` | geprüften Plan übernehmen: Bereiche ausgeschaltet im Portal anlegen |
| `compare --old-root ORDNER [--plan DATEI]` | Parallelbetrieb: Seiten, Anhänge und Verweise des neuen Stands mit dem alten vergleichen |
| `migrate-blog QUELLE ZIEL` | Blog aus dem Vorgängerprojekt aufs Blog-Plugin von Zensical umstellen; das Ergebnis entsteht als Kopie in `ZIEL`, die Quelle bleibt unverändert |
| `info` | Versionen von zensical-publisher, Zensical und Python |

Ohne `--config` liest das Tool die Datei aus der Umgebungsvariable
`ZENSICAL_PUBLISHER_CONFIG`, sonst `C:\ProgramData\zensical-publisher\config.yaml`
(unter Windows) bzw. `config.yaml` im aktuellen Ordner.

Exit-Codes: 0 = alles in Ordnung, 1 = Warnungen (z. B. tote Links), 2 = mindestens
eine Website nicht veröffentlicht (Build-Fehler, Löschschutz, Quelle fehlt),
3 = Lauf abgebrochen (z. B. Konfiguration fehlerhaft oder ein anderer Lauf aktiv).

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
