# Portal

Das Portal ist eine kleine Web-Anwendung (ASP.NET Core, .NET 10) für Admins und
Bearbeiter. Es liegt in `portal/` und teilt sich mit dem Publisher die Datei
`portal.db` (siehe [architecture.md](architecture.md#portal)). Den Publisher
startet es als eigenen Prozess; selbst baut es nichts.

## Rollen

| Rolle | Wer | Darf |
| --- | --- | --- |
| Admin | Mitglieder von `Portal:AdminGroups` | Bereiche anlegen, ändern, löschen; Zeitpläne; alle Websites veröffentlichen; Verlauf und Protokoll |
| Bearbeiter | Mitglieder der `edit_groups` eines Bereichs | den Bereich veröffentlichen, Vorschau bauen, auf eine frühere Version zurückschalten, Aufträge abbrechen |

Angemeldet wird mit dem Windows-Konto (Kerberos oder NTLM über den IIS).
Verschachtelte Gruppen zählen mit. Bearbeiter dürfen einen Auftrag derselben Art
höchstens alle `Portal:MinMinutesBetweenRuns` Minuten anstoßen, Admins jederzeit.

## Seiten

- **Bereiche:** alle Bereiche, die der Benutzer bearbeiten darf, mit der letzten
  Veröffentlichung und dem letzten Auftrag.
- **Bereich:** „Jetzt veröffentlichen“, „Vorschau bauen“ (für alle oder eine
  Website des Bereichs), die Websites mit Link, Vorschau-Link, Version online und
  „Zurückschalten“ auf eine vorrätige Version. Darunter der Verlauf je Website mit
  Build-Warnungen und die Änderungen am Bereich.
- **Admin:** Bereich anlegen und ändern (Titel, Quellordner, Modus, Ordnername,
  Lese- und Bearbeitergruppen, Ausschlussliste, Löschschutz, strenger Modus),
  Zeitpläne und Warteschlange, Verlauf aller Läufe, Protokoll.

Ändern sich Ordnername oder Modus, fragt das Portal vorher nach: Die Website zieht
dann an eine neue Adresse um, die alte bleibt liegen, bis ein Admin sie entfernt.
Das Portal prüft Eingaben mit denselben Regeln wie der Publisher. Konflikte mit
Einträgen aus `config.yaml` erkennt erst der Publisher; er überspringt den Bereich
dann und meldet Ereignis 2006.

## Aufträge und Zeitsteuerung

Ein Klick legt einen Auftrag in `jobs` an. Die Zeitsteuerung im Portal (ein
Hintergrunddienst im App-Pool) prüft alle 20 Sekunden:

1. Lebenszeichen in `meta` schreiben (für `portal check-scheduler`).
2. Fällige Zeitpläne als Aufträge anlegen, genau einmal, auch wenn beim Recycling
   kurz zwei Arbeitsprozesse laufen. Verpasste Termine werden bis
   `Portal:CatchUpHours` nachgeholt.
3. Laufende Aufträge überwachen: Ist der Prozess verschwunden, gilt der Auftrag als
   abgebrochen; greift ein Abbruch nach `Portal:HardCancelMinutes` nicht, wird der
   Prozess beendet.
4. Warten Aufträge und läuft kein Publisher, `zensical-publisher run --queued`
   über WMI starten. Der Prozess hängt nicht am App-Pool, ein Recycling beendet ihn
   also nicht. Seine Ausgabe steht in `logs\letzter-queued.txt`.

Dafür muss der App-Pool dauerhaft laufen (`AlwaysRunning`, kein Leerlauf-Timeout,
Anwendung vorab laden). Das richtet die Installation ein (Schritt 7c).

## Einstellungen (`appsettings.json`, Abschnitt `Portal`)

| Schlüssel | Bedeutung |
| --- | --- |
| `Database` | `portal.db` (gleicher Pfad wie `portal.database` in `config.yaml`) |
| `AdminGroups` | Windows-Gruppen der Admins, z. B. `FIRMA\Wissen-Admins` |
| `DefaultDomain` | Domäne für Gruppen ohne Präfix |
| `SiteUrl` | Adresse der Wissens-Site, für Links auf Websites und Vorschau |
| `PublishRoot`, `ReleasesDir` | Ordner der Wissens-Site und der Versionen (wie `publish.root` und `publish.releases_dir`), nur lesend für die Liste der Versionen |
| `PublisherExecutable`, `PublisherConfig` | `zensical-publisher.exe` und `config.yaml` |
| `MinMinutesBetweenRuns` | Mindestabstand für Bearbeiter (Vorgabe 5) |
| `SchedulerIntervalSeconds`, `CatchUpHours`, `HardCancelMinutes`, `WaitForLockMinutes` | Zeitsteuerung |

## Betrieb im IIS

Das Portal läuft als eigene Anwendung (z. B. `/wissen-portal`) in derselben IIS-Site
wie das Portal von owui-folder-sync, mit eigenem App-Pool unter dem Dienstkonto des
Publishers (`svc-publisher`) und eigener `portal.db`. So braucht keines der beiden
Portale die Rechte des anderen. Entschlüsselt die Site Kerberos-Tickets mit dem
Konto des anderen App-Pools (`useAppPoolCredentials`), kann dieser App-Pool sie
nicht lesen; für den Pfad des Portals wird dann NTLM verwendet. Die Installation
übernimmt `Install-ZpPortal.ps1`
([betrieb-windows.md](betrieb-windows.md#portal-installieren)).

## Entwicklung

```bash
dotnet build portal/ZensicalPublisher.Portal.slnx -c Release
dotnet test portal/ZensicalPublisher.Portal.slnx -c Release
dotnet format portal/ZensicalPublisher.Portal.slnx --verify-no-changes
```

Die Tests legen `portal.db` aus `src/zensical_publisher/portal_schema.sql` an. So
fällt sofort auf, wenn Schema und Portal auseinanderlaufen.
