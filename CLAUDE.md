# Hinweise für Claude

## Neutralität (wichtigste Regel)

Dieses Repository ist **öffentlich** und bleibt **neutral**. Es darf keinerlei
Hinweis auf die Organisation enthalten, die es einsetzt:

- keine Namen von Organisationen, Abteilungen oder Personen,
- keine echten Server-, Domänen-, Freigabe-, Gruppen- oder Kontonamen, keine
  IP-Adressen, URLs, Laufwerksbuchstaben oder Pfade aus dem Betrieb,
- keine Inhalte aus Logs, Fehlermeldungen, Screenshots oder Websites des Betriebs,
- keine Zugangsdaten, API-Keys, Kennwörter, Zertifikate oder Fingerabdrücke,
- keine E-Mail-Adressen oder sonstigen persönlichen Daten.

Das gilt für Code, Doku, Vorlagen, Beispielinhalte, Tests, Commit-Nachrichten,
PR-Texte und Kommentare. Beispiele nutzen Platzhalter (`FIRMA`, `fs01`, `web01`,
`firma.local`, `svc-publisher`, `Wissen-Vertrieb-Lesen`). Erlaubt sind der
Vorname des Maintainers und die GitHub-Konten der Mitwirkenden. Im Zweifel
nachfragen statt einchecken.

Wer Inhalte aus dem alten Projekt übernimmt, bereinigt jede Datei. Die
automatische Prüfung (`scripts/check_neutral.py`) sucht nach einer Begriffsliste,
die bewusst **nicht** im Repository liegt: lokal in `.neutral-terms.txt` (von Git
ignoriert), in GitHub Actions im Secret `NEUTRAL_TERMS`. Sie ersetzt nicht das
eigene Hinsehen.

## Projekt

Fachbereiche pflegen Markdown-Dateien (mit Obsidian) auf dem Fileserver.
zensical-publisher baut daraus mit [Zensical](https://zensical.org) statische
Websites und veröffentlicht sie im IIS. Vorbild für Aufbau und Arbeitsweise ist
[owui-folder-sync](https://github.com/T3chSynergy/owui-folder-sync).
Einstieg: [README.md](README.md), Konzept: [docs/architecture.md](docs/architecture.md).

| Teil | Ort | Technik |
| --- | --- | --- |
| Publisher (CLI) | `src/zensical_publisher/` | Python 3.14, uv, Zensical (exakt gepinnt) |
| Werkzeuge fürs Repo | `scripts/` | Python, nur Standardbibliothek |
| Portal | `portal/` | ASP.NET Core (.NET 10) im IIS ([docs/portal.md](docs/portal.md)) |
| Installation | `deploy/windows/` | Windows PowerShell 5.1 ([docs/betrieb-windows.md](docs/betrieb-windows.md)) |

## Arbeitsweise

- **Sprache:** Antworten, Doku, Commit-Nachrichten, PR-Texte und
  Bedienoberfläche auf Deutsch. Kurz und verständlich für Admins und Autoren.
- **Änderungen** immer über einen Pull Request mit der Vorlage aus
  `.github/pull_request_template.md`. Doku im selben PR anpassen, wenn sich
  Verhalten oder Konfiguration ändert.
- **Mergen nur, wenn der Maintainer es ausdrücklich sagt** und die CI auf dem
  aktuellen Stand grün ist.
- **Die Quelle ist heilig:** Der Publisher schreibt nie in die Quellordner der
  Autoren. Alles Erzeugte entsteht im Arbeitsordner.
- **Zensical ergänzen statt nachbauen:** Was Zensical selbst kann (Blog, Tags,
  Suche), wird nativ genutzt.

## Prüfungen vor jedem Push

```bash
uv run pytest -q
uv run mypy
uvx pre-commit run --all-files          # ruff, Markdown, YAML, gitleaks, Neutralität …
dotnet test portal/ZensicalPublisher.Portal.slnx -c Release   # wenn portal/ oder das Schema geändert
dotnet format portal/ZensicalPublisher.Portal.slnx --verify-no-changes
```

## Dateiformate

- PowerShell (`.ps1`, `.psm1`, `.psd1`): **UTF-8 mit BOM und CRLF**, sonst
  liest Windows PowerShell 5.1 Umlaute falsch.
- Alles andere: UTF-8 ohne BOM, LF (siehe `.editorconfig`).
