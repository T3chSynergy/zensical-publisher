# Umstieg von der Vorgängerlösung

Die Vorgängerlösung baut jeden Bereich aus einem eigenen Projektordner
(`sync.config.json` mit Quellordner und Zielordner, dazu `zensical.toml`) und
kopiert das Ergebnis in die IIS-Site. Den Zugriff regeln dort NTFS-Rechte auf den
Zielordnern. Der Umstieg läuft in drei Teilen:

1. **Import** der Bereiche ins Portal, mit Vorschlägen für die Gruppen (dieser Abschnitt).
2. **Parallelbetrieb** in einem Unterpfad der bestehenden Site und Vergleich.
3. **Umschalten** auf die alten Adressen, mit Rückweg.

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

## Parallelbetrieb

Der Publisher veröffentlicht zunächst in einen Unterpfad der bestehenden Site,
zum Beispiel `https://wissen.firma.local/_neu/vertrieb/`. Die alte Lösung läuft
unverändert weiter und bedient die bisherigen Adressen.

**Webserver** (als Admin):

```powershell
.\Install-ZpParallel.ps1 -SiteName wissen -PublisherAccount 'FIRMA\gmsa-publisher$' -ShareName 'wissen-neu$'
```

Das Skript legt nur den Ordner `_neu` im Ordner der Site an und stellt nur diesen
Unterpfad ein: Windows-Anmeldung, Dateien liest der Anwendungspool der Site,
frühere Versionen nicht abrufbar. Ordner, Rechte und Einstellungen der Site
bleiben, wie sie sind. Wer eine neue Website lesen darf, regelt deren `web.config`
(aus `read_groups`), unabhängig von den NTFS-Rechten der alten Ordner.

**Publisher** (`config.yaml`):

```yaml
zensical:
  base_url: https://wissen.firma.local/_neu
publish:
  root: \\web01\wissen-neu$
```

Dann die importierten Bereiche im Portal einschalten und veröffentlichen.

**Prüfen:**

```powershell
# Zugriffsschutz per HTTP
.\Test-ZpIisSite.ps1 -SiteName 'wissen/_neu' -BaseUrl 'https://wissen.firma.local/_neu' -Slug vertrieb `
    -DeniedCredential (Get-Credential 'FIRMA\test-ohne-recht')

# Inhalte: alter Ordner gegen neuen Stand
& $zp compare --old-root '\\web01\wissen' --plan C:\Temp\bereiche.json
```

`compare` liest nur. Je Website zeigt es die Zahl der Seiten und Anhänge alt und
neu, Seiten und Anhänge des alten Stands, die im neuen fehlen, und Verweise im
neuen Stand, die ins Leere zeigen. Den alten Ordner einer Website findet es über
den Plan (`old_target`), sonst unter `--old-root` mit dem slug als Namen. Was
Zensical und der Publisher selbst erzeugen (`assets`, `search`, `web.config` …),
zählt nicht. Fehlende Seiten nach `migrate-blog` sind erwartbar (neue Adressen der
Beiträge).

Exit-Code 0: alles gleich; 1: mindestens eine Website prüfen.

## Umschalten

Wenn `compare` und die Abnahme im Parallelbetrieb passen. Am besten außerhalb der
Arbeitszeit, Dauer je nach Zahl der Bereiche wenige Minuten.

1. **Alte Lösung anhalten:** ihre geplanten Aufgaben und den Webhook-Workflow
   ausschalten (nicht löschen, sie sind der Rückweg).
2. **Blog umstellen** (falls der Plan es meldet): `migrate-blog QUELLE ZIEL` schreibt
   eine umgestellte Kopie; den Bereich im Portal auf den neuen Ordner zeigen lassen.
3. **Webserver, erst ansehen, dann umstellen:**

   ```powershell
   .\Switch-ZpSite.ps1 -SiteName wissen -PublisherAccount 'FIRMA\gmsa-publisher$' -ShareName 'wissen$' -Plan
   .\Switch-ZpSite.ps1 -SiteName wissen -PublisherAccount 'FIRMA\gmsa-publisher$' -ShareName 'wissen$'
   ```

   Das Skript sichert Rechte und Einstellungen der Site, gibt jedem Ordner der
   alten Lösung eine `web.config` mit den Gruppen, die ihn heute per NTFS lesen
   dürfen (**Bestandsschutz**), stellt die Site mit `Install-ZpIisSite.ps1` um und
   nimmt die Einstellungen für `_neu` zurück. Ab jetzt liest der Anwendungspool
   alle Dateien; wer lesen darf, regelt die `web.config` je Ordner. Ordner, für die
   keine Lesegruppe gefunden wird, sperrt der Bestandsschutz; Dateien direkt in der
   Site und Ordner mit eigener `web.config` meldet das Skript.
4. **Publisher:** in `config.yaml` `publish.root` auf die Site (bzw. ihre Freigabe)
   und `zensical.base_url` auf ihre Adresse setzen, dann `zensical-publisher run
   --force`. Jeder alte Ordner wird dabei zur Version `vor-…` unter `_releases`;
   meldet der Löschschutz zu viele entfernte Seiten (etwa nach `migrate-blog`),
   den Bereich prüfen und mit `--allow-mass-delete` veröffentlichen.
5. **Prüfen:** `Test-ZpIisSite.ps1` für einige Websites, Stichproben im Browser.
6. **Aufräumen** nach einigen Tagen: Ordner `_neu` löschen, die alte Lösung
   abbauen.

### Rückweg

| Fall | Vorgehen |
| --- | --- |
| eine Website falsch | im Portal oder mit `rollback --site SLUG --release vor-…` auf den alten Stand |
| alles zurück | `.\Switch-ZpSite.ps1 -Restore <Sicherung>` stellt Rechte und Einstellungen der Site wieder her und entfernt den Bestandsschutz; dann die alte Lösung einschalten und einmal komplett laufen lassen |

Die Sicherung liegt unter `C:\ProgramData\zensical-publisher\umstieg\` (Name und
Pfad gibt das Skript aus).
