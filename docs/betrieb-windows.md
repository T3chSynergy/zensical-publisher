# Betrieb unter Windows

Installation und Abnahme von zensical-publisher auf Windows Server. Die Skripte
liegen in `deploy/windows` und laufen in Windows PowerShell 5.1 („Als
Administrator ausführen“). Jedes Skript lässt sich erneut ausführen und stellt
denselben Zustand wieder her.

## Überblick

| Wo | Was | Skript |
| --- | --- | --- |
| Publisher-Server | uv nach `C:\Program Files\zensical-publisher\bin` | `Install-ZpUv.ps1` |
| Publisher-Server | Programm, Python, Pakete laut `uv.lock`, Mermaid | `Install-ZpProgram.ps1` |
| Publisher-Server | Datenordner, Rechte, `config.yaml`, Ereignisquelle, Batch-Recht | `Initialize-ZpDataDir.ps1` |
| Publisher-Server | geplante Aufgaben „Veroeffentlichen“ und „Probelauf“ | `Register-ZpTasks.ps1` |
| Publisher-Server | Abnahme (optional mit Probelauf und Veröffentlichen) | `Test-ZensicalPublisher.ps1` |
| Publisher-Server | Portal im IIS, Zeitsteuerung, Aufgabe „Ueberwachung“ | `Install-ZpPortal.ps1` |
| Publisher-Server | Umstieg: Gruppen für den Import aus den NTFS-Rechten ([umstieg.md](umstieg.md)) | `Get-ZpLegacyGroups.ps1` |
| Webserver | IIS-Site, Rechte auf dem Ordner, optional Freigabe | `Install-ZpIisSite.ps1` |
| Webserver | Umstieg: Unterpfad für den Parallelbetrieb in der bestehenden Site | `Install-ZpParallel.ps1` |
| Webserver | Umstieg: Site umstellen mit Bestandsschutz, Sicherung und Rückweg | `Switch-ZpSite.ps1` |
| Webserver oder Client | Zugriffsschutz per HTTP prüfen | `Test-ZpIisSite.ps1` |

Publisher und Webserver dürfen derselbe Server sein.

| Ordner | Inhalt |
| --- | --- |
| `C:\Program Files\zensical-publisher` | `bin` (uv), `app` (Quellstand), `python`, `venv`, `assets` (Mermaid), `portal` |
| `C:\ProgramData\zensical-publisher` | `config.yaml`, `zensical.defaults.toml`, `portal.db`, `logs`, `state`, `work` |

## Dienstkonto

Der Publisher läuft unter einem eigenen Konto, am besten einem gMSA
(`FIRMA\gmsa-publisher$`), sonst einem normalen Konto (`FIRMA\svc-publisher`).
Es braucht:

| Wo | Recht |
| --- | --- |
| Quellordner der Bereiche (Fileserver) | Lesen |
| Ordner der IIS-Site bzw. Freigabe darauf | Ändern (setzt `Install-ZpIisSite.ps1`) |
| Datenordner | Ändern (setzt `Initialize-ZpDataDir.ps1`) |
| Publisher-Server | „Anmelden als Batchauftrag“ (setzt `Initialize-ZpDataDir.ps1`; bei GPO-Verwaltung dort eintragen) |

Leser brauchen keine NTFS-Rechte auf dem Webserver. Wer welche Website lesen darf,
steht in `read_groups`; der Publisher schreibt daraus die `web.config` der Website.

## Installation auf dem Publisher-Server

```powershell
cd <Repository>\deploy\windows
.\Install-ZpUv.ps1
.\Install-ZpProgram.ps1
.\Initialize-ZpDataDir.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$'
# config.yaml anpassen: publish.root, base_url, sites
.\Register-ZpTasks.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -EveryMinutes 15
.\Test-ZensicalPublisher.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -RunPlan
.\Register-ZpTasks.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -EveryMinutes 15 -EnableTask
```

- **Downloads:** uv von github.com (Prüfsumme), Python von github.com, Pakete von
  pypi.org, Mermaid von registry.npmjs.org (Prüfsumme). Ohne Internet: `-UvZip`
  und `-MermaidJs` mit vorab geladenen Dateien.
- **Zeitplan:** `-DailyAt '05:00', '13:00'` für feste Uhrzeiten oder
  `-EveryMinutes 15`. Unveränderte Bereiche werden nicht neu gebaut, häufige Läufe
  kosten also wenig.
- **Erstinstallation:** „Veroeffentlichen“ ist zunächst ausgeschaltet und wird
  erst nach der Abnahme mit `-EnableTask` eingeschaltet.
- **Update:** `Install-ZpProgram.ps1` erneut ausführen (nicht während eines Laufs).

Die Ausgabe des letzten Laufs steht in `logs\letzter-run.txt` bzw.
`logs\letzter-plan.txt`, das ausführliche Log in `logs\zensical-publisher.log`,
Zusammenfassungen und Alarme im Anwendungsprotokoll (Quelle `zensical-publisher`).

## Portal installieren

Das Portal ([portal.md](portal.md)) läuft auf dem Publisher-Server als Anwendung in
einer vorhandenen IIS-Site, z. B. der Site, in der schon das Portal von
owui-folder-sync läuft. Voraussetzung ist das „.NET 10 Hosting Bundle“. Den Stand
liefert das Artefakt „zensical-portal“ aus GitHub Actions oder
`dotnet publish portal/src/ZensicalPublisher.Portal -c Release -o <Ordner>`.

```powershell
.\Install-ZpPortal.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -PortalPath C:\Temp\zensical-portal `
    -SiteName 'Portale' -AppPath /wissen-portal -AdminGroups 'FIRMA\Wissen-Admins'
```

Das Skript

- kopiert das Portal nach `C:\Program Files\zensical-publisher\portal` und schreibt
  `appsettings.Production.json` (Adresse und Ordner der Wissens-Site aus
  `config.yaml`),
- ergänzt in `config.yaml` den Abschnitt `portal:` (Admins sehen jede Vorschau) und
  legt `portal.db` an,
- legt den App-Pool `zensical-publisher-portal` unter dem Dienstkonto an, im
  Dauerbetrieb (AlwaysRunning, kein Leerlauf-Timeout, kein Recycling nach Zeit,
  preloadEnabled), denn er trägt die Zeitsteuerung,
- legt die Anwendung an: nur Windows-Anmeldung. Bindungen, Zertifikat und die
  anderen Anwendungen der Site bleiben unverändert. Entschlüsselt die Site
  Kerberos mit dem Konto ihres App-Pools (`useAppPoolCredentials`), gilt für das
  Portal nur NTLM,
- übernimmt die Uhrzeiten der Aufgabe „Veroeffentlichen“ als Zeitpläne für alle
  Websites und schaltet die Aufgabe aus (mit `-KeepWindowsTask` bleibt sie). Lief
  die Aufgabe in Abständen (`-EveryMinutes`), bleibt sie an; dann die Zeitpläne im
  Portal anlegen und die Aufgabe danach ausschalten,
- legt die Aufgabe „Ueberwachung“ an: stündlich `portal check-scheduler`
  (Ereignis 2010, wenn die Zeitsteuerung steht oder Aufträge liegen bleiben).

**Update:** Skript mit dem neuen Stand erneut ausführen; die Einstellungen bleiben,
solange keine Einstellungs-Parameter angegeben werden. Ein laufender
Publisher-Prozess läuft dabei weiter.

## IIS auf dem Webserver

```powershell
.\Install-ZpIisSite.ps1 -PhysicalPath 'D:\wissen' -PublisherAccount 'FIRMA\gmsa-publisher$' `
    -HostHeader 'wissen.firma.local' -ShareName 'wissen$'
```

Das Skript installiert die IIS-Bestandteile (statische Inhalte,
Windows-Anmeldung, URL-Autorisierung) und stellt die Site in
`applicationHost.config` ein:

- anonyme Anmeldung aus, Windows-Anmeldung an,
- `authenticatedUserOverride = UseWorkerProcessUser`: Dateien liest der
  Anwendungspool. Deshalb brauchen Leser keine NTFS-Rechte, und die
  URL-Autorisierung aus der `web.config` jeder Website entscheidet allein,
- der Ordner `_releases` ist nie abrufbar,
- MIME-Typen für `.json`, `.woff2` und `.webmanifest`.

Der Ordner bekommt feste Rechte: SYSTEM und Administratoren Vollzugriff, das
Dienstkonto Ändern, der Anwendungspool Lesen. HTTPS-Bindung und Zertifikat
richtet die Administration wie gewohnt ein. In `config.yaml` zeigt
`publish.root` auf die Freigabe (`\\web01\wissen$`) oder, auf demselben Server,
auf den Ordner.

## Abnahme des Zugriffsschutzes

Nach dem ersten Lauf prüft `Test-ZpIisSite.ps1` eine Website per HTTP:

```powershell
.\Test-ZpIisSite.ps1 -SiteName wissen -BaseUrl 'https://wissen.firma.local' -Slug vertrieb `
    -DeniedCredential (Get-Credential 'FIRMA\test-ohne-recht')
```

Erwartet: anonym 401, berechtigtes Konto 200, Konto ohne Leserecht 401 oder 403,
Markierungsdatei, `web.config` und frühere Versionen 404. Dieselben Prüfungen
laufen in der CI (Job „Windows (Probe-Installation mit IIS)“) gegen einen echten
IIS mit lokalen Konten und Gruppen.
