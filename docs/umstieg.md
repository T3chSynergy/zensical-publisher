# Umstieg von der Vorgängerlösung

Die Vorgängerlösung baut jeden Bereich aus einem eigenen Projektordner
(`sync.config.json` mit Quellordner und Zielordner, dazu `zensical.toml`) und
kopiert das Ergebnis in die IIS-Site. Den Zugriff regeln dort NTFS-Rechte auf den
Zielordnern. Der Umstieg läuft in drei Teilen:

1. **Import** der Bereiche ins Portal, mit Vorschlägen für die Gruppen (dieser Abschnitt).
2. **Parallelbetrieb** in einem Unterpfad der bestehenden Site und Vergleich (folgt).
3. **Umschalten** auf die alten Adressen, mit Rückweg (folgt).

## Import

Auf dem Publisher-Server, als Admin. Der Import ändert nichts an der alten Lösung,
an Quellen oder Rechten.

```powershell
$zp = 'C:\Program Files\zensical-publisher\venv\Scripts\zensical-publisher.exe'

# 1. Plan aus den alten Projektordnern
& $zp import '\\fs01\alt\projects' --plan C:\Temp\bereiche.json

# 2. Gruppen aus den NTFS-Rechten vorschlagen
.\Get-ZpLegacyGroups.ps1 -Plan C:\Temp\bereiche.json -ExcludeAccount 'FIRMA\svc-alt'

# 3. Plan prüfen und anpassen (Name, slug, Gruppen), dann übernehmen
& $zp import --apply C:\Temp\bereiche.json
```

**Plan:** Je Projektordner ein Eintrag mit Name (`site_name` aus `zensical.toml`,
sonst der Ordnername), Quellordner, slug, bisherigem Zielordner, Gruppen, Status
und Hinweisen. Relative Pfade in `sync.config.json` gelten ab dem Arbeitsordner der
alten Lösung (Vorgabe: der Ordner über `projects`, sonst `--workspace`).

| Status | Bedeutung |
| --- | --- |
| `neu` | wird mit `--apply` angelegt |
| `vorhanden` | Name, slug oder Quellordner gibt es schon (`config.yaml` oder Portal) |
| `Problem` | Quellordner fehlt, kein Ziel, slug doppelt: im Plan korrigieren und Status auf `neu` setzen |

**slug:** der Name des bisherigen Zielordners, damit die Adressen gleich bleiben
(Groß- und Kleinschreibung spielt im IIS keine Rolle). Passt der Name nicht zu den
Regeln für slugs (nur Kleinbuchstaben, Ziffern, `-`), meldet der Plan, wie sich die
Adresse ändert.

**Hinweise** im Plan, zum Beispiel:

- Blog gefunden: vor dem Umschalten mit `migrate-blog` umstellen,
- Einstellungen aus `zensical.toml`, die nicht übernommen werden (etwa `nav`),
- mehrere Ziele oder ein Ziel außerhalb von `publish.root`,
- war im alten Gesamtlauf ausgeschaltet.

**Gruppen** (`Get-ZpLegacyGroups.ps1`):

| Feld | Quelle | Grund |
| --- | --- | --- |
| `read_groups` | Leserechte auf dem bisherigen Zielordner im Webserver | Wer dort heute lesen darf, sieht heute die Website |
| `edit_groups` | Schreibrechte auf dem Quellordner | Autoren dürfen im Portal Läufe und Vorschau anstoßen |

Systemkonten, IIS-Konten und die mit `-ExcludeAccount` genannten Konten werden
übergangen. Dürfen „Jeder“, „Authentifizierte Benutzer“, „Benutzer“ oder
„Domänen-Benutzer“ lesen, bleiben die `read_groups` leer (alle angemeldeten
Benutzer). Einzelne Benutzer und Verweigern-Einträge erscheinen nur als Hinweis.
Einträge, die schon im Plan stehen, bleiben (außer mit `-Force`).

**Übernehmen:** `--apply` legt alle Bereiche mit Status `neu` **ausgeschaltet** im
Portal an, ganz oder gar nicht: Ist ein Eintrag ungültig, wird nichts angelegt.
Danach jeden Bereich im Portal prüfen und erst im Parallelbetrieb einschalten.
