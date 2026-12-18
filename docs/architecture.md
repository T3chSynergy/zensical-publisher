# Architektur

Dieses Dokument beschreibt, wie zensical-publisher aufgebaut ist und betrieben
werden soll (Stand: Dezember 2026). Es ist zugleich der Fahrplan: Teile, die noch
nicht umgesetzt sind, stehen unter [Umsetzung in Schritten](#umsetzung-in-schritten).

## Ziel in einem Satz

Fachbereiche pflegen Markdown-Dateien auf dem Fileserver; zensical-publisher baut
daraus zeitgesteuert oder auf Knopfdruck mit [Zensical](https://zensical.org)
statische Websites und veröffentlicht sie in einer IIS-Site, je Bereich nur für
die zuständigen Gruppen lesbar.

## Grundprinzipien

1. **Der Fileserver bleibt führend.** Autoren arbeiten nur dort. Der Publisher
   schreibt nie in die Quelle; alles Erzeugte entsteht im Arbeitsordner.
2. **Zensical ergänzen statt nachbauen.** Blog, Tags, Suche und Offline-Modus
   bringt Zensical selbst mit. Eigener Code nur für Dateilisten, Obsidian-Übersetzung,
   Konfiguration, Ablauf und Betrieb.
3. **Lieber nichts veröffentlichen als kaputt veröffentlichen.** Schlägt der Build
   fehl, ist die Quelle leer oder nicht erreichbar, oder würden ungewöhnlich viele
   Seiten verschwinden, bleibt die veröffentlichte Website unverändert und es gibt
   einen Alarm.

## Überblick

```text
Fileserver (SMB)                 zensical-publisher                          IIS-Site "wissen"
\\fs01\Wissen\Vertrieb   ──►  1. config.yaml (+ Bereiche aus dem Portal)
\\fs01\Wissen\Technik\*  ──►  2. Quellordner ermitteln (folder | subfolders)
                              3. Fingerabdruck: geändert? sonst überspringen
                              4. Quelle gefiltert in Arbeitsordner kopieren
                              5. Obsidian übersetzen, Dateilisten auflösen
                              6. zensical.toml und web.config erzeugen
                              7. zensical build
                              8. prüfen: Build ok, index.html, Löschschutz
                              9. in Versionsordner kopieren, umschalten ───────►  /vertrieb/
                             10. Verlauf, Log, Warnungen, Exit-Code
```

### Zwei Modi je Quellordner

| Modus | Verhalten |
| --- | --- |
| `folder` | Ein Ordner wird genau eine Website. |
| `subfolders` | Jeder Unterordner der ersten Ebene wird eine eigene Website. Neue Ordner werden automatisch zu neuen Websites. |

Im Modus `subfolders` braucht `name` den Platzhalter `{subfolder}`; `slug` ist
optional (Vorgabe: der Ordnername in Kleinbuchstaben, Umlaute ausgeschrieben, sonst
`-`, z. B. „Anlage Süd“ → `anlage-sued`), mit eigenem Muster wie
`technik-{subfolder}`. `exclude` nennt Unterordner, die keine Website werden.
Verknüpfungen und Ordner aus `ignore` werden übersprungen. Ergeben zwei Ordner
denselben slug, wird keiner von beiden veröffentlicht (mit Meldung). Ist der
konfigurierte Ordner nicht erreichbar, bleiben alle seine Websites unverändert.

## Konfiguration

```yaml
zensical:
  defaults_file: zensical.defaults.toml   # Vorgaben für alle Websites
  base_url: https://wissen.firma.local     # {slug} wird angehängt

publish:
  root: \\web01\wissen                     # Wurzel der IIS-Site
  releases_dir: _releases                  # frühere Versionen je Website
  keep_releases: 3                         # Versionen für Rollback

runtime:                                   # relativ zur Konfiguration
  work_dir: work                           # Arbeitsordner
  state_dir: state                         # Fingerabdrücke, Sperrdatei
  log_dir: logs                            # Logdateien

defaults:
  ignore: [".obsidian", ".trash", "*.tmp", "~$*"]
  max_delete_ratio: 0.3       # mehr als 30 % der Seiten weg → nicht veröffentlichen
  delete_guard_min_files: 10
  strict: false               # true: Build-Warnungen (z. B. tote Links) blockieren

sites:
  - name: "Vertrieb – Handbuch"
    path: \\fs01\Wissen\Vertrieb
    mode: folder
    slug: vertrieb
    read_groups: ["FIRMA\\Wissen-Vertrieb-Lesen"]
  - name: "{subfolder}"
    path: \\fs01\Wissen\Technik
    mode: subfolders
    read_groups: ["FIRMA\\Wissen-Technik-Lesen"]
```

Vollständiges Beispiel mit Kommentaren: [config.example.yaml](../config.example.yaml),
Vorgaben für Zensical: [zensical.defaults.example.toml](../zensical.defaults.example.toml).
`site_name`, `site_url`, `docs_dir` und `site_dir` setzt immer der Publisher.
`_site.yml` kommt mit einem späteren Schritt.

Regeln, die `validate` prüft: `slug` aus Kleinbuchstaben, Ziffern und `-`, nicht
reserviert (`_releases`, `_vorschau`, `assets`, `search`) und eindeutig; Namen
eindeutig; Quellordner dürfen sich nicht überschneiden; unbekannte Schlüssel sind
Fehler (Tippfehler fallen sofort auf).

Ein Bereich darf in seiner Quelle eine kleine `_site.yml` mitbringen (Titel,
Beschreibung, Navigation). Erlaubt ist nur eine Positivliste von
Schlüsseln, damit Autoren nichts am Betrieb ändern können.

## Veröffentlichen ohne halbfertige Seiten

Direktes Spiegeln in den ausgelieferten Ordner zeigt während der Kopie eine
Mischung aus alten und neuen Seiten und hinterlässt bei einem Abbruch einen
kaputten Stand. Weil Zensical die Navigation in jede Seite schreibt, ändert sich
ohnehin fast jede Datei. Deshalb:

```text
\\web01\wissen\vertrieb\                              ← ausgelieferte Website
\\web01\wissen\_releases\vertrieb\2026-12-17_0600\    ← fertiger Build
```

1. Build vollständig in einen neuen Versionsordner kopieren und prüfen.
2. Umschalten durch zwei Umbenennungen (Millisekunden statt Minuten).
3. Die letzten Versionen bleiben liegen; Rollback ist ein Umbenennen.
4. Gelingt das Umbenennen nicht (Datei gesperrt), Rückfall auf Spiegeln mit Warnung.

Jede Version trägt die Datei `.publisher-release.json` mit Kennung und Zeitpunkt;
daran erkennt der nächste Lauf, unter welchem Namen die bisherige Version abgelegt
wird. Liefert ein neuer Build exakt dieselben Dateien wie die ausgelieferte Website,
wird nichts veröffentlicht („unverändert“).

**Löschschutz:** Würden mehr als `max_delete_ratio` der Seiten (`.html`) wegfallen
und mindestens `delete_guard_min_files`, wird nicht veröffentlicht (Exit-Code 2).
`run --allow-mass-delete` veröffentlicht trotzdem.

`plan` läuft genauso wie `run` (kopieren, bauen, vergleichen, Löschschutz), schreibt
aber nichts ins Ziel.

Alternativ kann der Publisher direkt auf dem Webserver laufen und lokal schreiben.

## Zugriffsschutz

Jeder Eintrag hat `read_groups`. Mit `publish.access: webconfig` (Vorgabe) schreibt
der Publisher daraus bei jedem Build eine `web.config` mit IIS-URL-Autorisierung in
die Website:

```xml
<configuration>
  <system.webServer>
    <security>
      <authorization>
        <clear />
        <add accessType="Allow" roles="FIRMA\Wissen-Vertrieb-Lesen" />
      </authorization>
      <requestFiltering>
        <hiddenSegments>
          <add segment=".publisher-release.json" />
        </hiddenSegments>
      </requestFiltering>
    </security>
  </system.webServer>
</configuration>
```

- Ohne `read_groups` steht dort `users="*"`: alle angemeldeten Benutzer (anonyme
  Anmeldung ist an der Site aus).
- `<clear />` macht die Regel unabhängig von der Wurzel der Site: Auch wenn dort
  versehentlich „alle dürfen“ steht, gilt für die Website nur ihre eigene Regel.
- Die Regeln sind versioniert, wechseln beim Umschalten zusammen mit dem Inhalt und
  gehören zum Vergleich: Ändern sich nur die Gruppen, wird trotzdem veröffentlicht.
- Vor dem Umschalten prüft der Publisher, dass die `web.config` vorhanden und
  gültig ist und eine Leseregel enthält.
- Eine `web.config` aus der Quelle wird **nie** übernommen (mit Warnung), damit
  Autoren keine Zugriffsregeln aushebeln können.
- `_releases/web.config` sperrt die früheren Versionen über `hiddenSegments`
  (HTTP 404). Eine Deny-Regel würde nicht reichen, weil das `<clear />` in den
  Versionen geerbte Autorisierungsregeln entfernt.
- Schutz gilt immer für eine ganze Website: Ihr Suchindex enthält den Text aller
  Seiten.
- Der Baustein `access` ist austauschbar. Falls NTFS-Rechte nötig werden, setzt
  eine zweite Umsetzung sie auf jeden neuen Versionsordner. `access: none` schaltet
  das Erzeugen ab.

Einmalig am IIS: Rollendienst „URL-Autorisierung“ installieren; an der Site
Windows-Authentifizierung an, anonyme Authentifizierung aus; NTFS nur grob
(Domänen-Benutzer lesen, Dienstkonto des Publishers schreibt); Wurzel-`web.config`
ohne Regel „alle dürfen“. Die CI prüft das an einem echten IIS (siehe [betrieb-windows.md](betrieb-windows.md)).

## Betrieb: Fingerabdruck, Sperre, Logs, Alarme

- **Fingerabdruck:** Vor dem Kopieren bildet der Publisher je Website einen
  Fingerabdruck aus Pfad, Größe und Änderungszeit aller Quelldateien (ohne Inhalte
  zu lesen), den Einstellungen, der Vorgabedatei und den Versionen von Publisher
  und Zensical. Stimmt er mit dem letzten erfolgreichen Lauf überein und ist noch
  dieselbe Version ausgeliefert, wird nicht gebaut („Quelle unverändert“). So sind
  häufige Läufe billig. `run --force` baut trotzdem. Gespeichert wird in
  `state/state.json`, nur nach erfolgreichem `run` (nicht bei `plan`).
- **Sperre:** `plan` und `run` nehmen eine Betriebssystem-Sperre auf
  `state/zensical-publisher.lock`. Ein zweiter Lauf bricht sofort ab (Exit-Code 3).
  Stirbt ein Prozess, gibt das Betriebssystem die Sperre frei.
- **Logs:** JSON-Zeilen in `logs/zensical-publisher.log`, täglich rotiert, 30 Tage.
- **Alarme:** ins Log und unter Windows ins Anwendungsprotokoll (Quelle
  `zensical-publisher`):

| Ereignis | Bedeutung |
| --- | --- |
| 1000 / 1001 / 1002 | Lauf erfolgreich / mit Warnungen / mindestens eine Website nicht veröffentlicht |
| 1003 | Lauf abgebrochen (Konfiguration fehlerhaft, anderer Lauf aktiv) |
| 2001 | Löschschutz hat angeschlagen |
| 2002 | Website fehlgeschlagen (Build, Zugriffsregel, Ziel) |
| 2003 | Quellordner nicht erreichbar oder Unterordner ungültig |
| 2005 | Umschalten nicht möglich, stattdessen gespiegelt |
| 2006 | Bereich aus dem Portal fehlerhaft, wird nicht veröffentlicht |
| 2010 | Zeitsteuerung des Portals steht oder Aufträge bleiben liegen (Wächter) |

## Autoren-Werkzeug: Obsidian

Obsidian bleibt der Editor. Der Publisher übersetzt beim Bauen (nur im Arbeitsordner):

- Obsidian-Callouts (`> [!note] Titel`, einklappbar mit `-`/`+`, auch verschachtelt)
  → Zensical-Hinweisboxen (`!!!`, `???`, `???+`). Unbekannte Typen werden zu `note`
  mit dem Typ als Titel.
- eingebettete Anhänge (`![](merkblatt.pdf)`, `![[merkblatt.pdf]]`) → normale Links;
  fehlt der Linktext, wird der Dateiname genommen. Bilder bleiben Bilder; fehlt ihr
  Beschreibungstext, gibt es eine Warnung (Barrierefreiheit).
- Wikilinks (`[[Seite]]`, `[[Seite#Abschnitt|Text]]`, `[[#Abschnitt]]`) werden wie in
  Obsidian aufgelöst (Dateiname genügt, gleicher Ordner zuerst). Nicht gefundene oder
  mehrdeutige Ziele werden gemeldet; Blockverweise (`#^id`) verlinken nur die Seite.
- Eingebettete Seiten (`![[Seite]]`) kann Zensical nicht einbinden; sie werden zum
  Link, mit Hinweis.

Code-Blöcke und Inline-Code bleiben unverändert. Weichen die Einstellungen in
`.obsidian/app.json` von der Vorgabe ab (`useMarkdownLinks: true`,
`newLinkFormat: relative`), gibt es eine Warnung.

Eine **Vorschau** baut einen Bereich unter
`/_vorschau/<bereich>/`, ohne zu veröffentlichen. Bekannte Grenze: Auf der
Freigabe gibt es keine Dateisperre. Ein eigener Web-Editor im Portal ist als
spätere, optionale Ausbaustufe denkbar; die Bausteine werden dafür wiederverwendbar
geschnitten.

## Vorlage für neue Bereiche

`zensical-publisher new ZIEL --name NAME [--blog]` legt einen Bereich aus der
Vorlage im Paket an (`src/zensical_publisher/vorlage/`):

- `index.md` mit dem Namen des Bereichs,
- `hilfe/` mit kurzen Seiten für Autoren (Veröffentlichen, Obsidian, Markdown,
  Hinweisboxen als Callouts, Anhänge und Dateilisten, Blog),
- `.obsidian/` mit den empfohlenen Einstellungen (Markdown-Links, relative Pfade,
  Anhänge in `assets`),
- mit `--blog` zusätzlich `blog/index.md` und einen ersten Beitrag.

Der Befehl schreibt nur in einen neuen oder leeren Ordner. Ein Test baut die
Vorlage im strikten Modus, damit sie ohne Warnungen bleibt.

## Blog

Zensical bringt ein Blog-Plugin mit (Übersicht, Archiv nach Jahren, Kategorien).
Ein Bereich hat einen Blog, sobald es den Ordner `blog/posts/` gibt; dann schaltet
der Publisher das Plugin für diese Website ein. In Bereichen ohne Blog bleibt es
aus, sonst legte Zensical überall eine leere Blogseite an. Einstellungen für alle
Blogs stehen in der Vorgabedatei unter `[project.plugins.blog]` und gelten nur
dort, wo es einen Blog gibt.

Jeder Beitrag braucht ein Datum. Fehlt `date:` im Kopf, nimmt der Publisher es aus
dem Dateinamen (`2026-04-15-titel.md`, nur im Arbeitsordner). Ein Beitrag ganz ohne
Datum würde den Bau abbrechen; er wird deshalb nicht veröffentlicht und gemeldet.

**Umstieg vom Vorgängerprojekt:** Dort hat ein eigenes Skript Monatsordner
(`blog/JJJJ-MM/`), eine Übersicht in `blog/index.md` und eine Teaser-Tabelle auf
der Startseite erzeugt. `zensical-publisher migrate-blog QUELLE ZIEL` kopiert den
Bereich nach `ZIEL` und räumt dort auf: Monatsarchive entfernen, Datum aus dem
Dateinamen in den Kopf schreiben, erzeugte Übersicht durch eine Überschrift
ersetzen, Teaser-Block (Markierungen oder `{{ latest_teasers(…) }}`) durch einen
Link auf den Blog ersetzen, Links auf Monatsarchive auf `blog/posts/` umbiegen. Die
Quelle bleibt unverändert; nach Prüfung mit `plan` wird der alte Ordner durch den
neuen ersetzt.

## Diagramme ohne Internet

Zensical lädt die Mermaid-Bibliothek beim Anzeigen eines Diagramms aus dem
Internet, außer sie ist auf der Seite schon geladen. Mit `zensical.mermaid_js` in
`config.yaml` zeigt der Publisher auf eine lokale `mermaid.min.js` (aus dem
npm-Paket `mermaid`, MIT-Lizenz). Er kopiert sie nur in Websites, die Diagramme
enthalten (`_zensical-publisher/mermaid.min.js`), und bindet sie über
`extra_javascript` ein; der Browser fragt dann nichts mehr im Internet an. Eine
neue Fassung der Datei führt beim nächsten Lauf zum Neubau. `validate` meldet, ob
die Datei fehlt oder nicht gesetzt ist. `Install-ZpProgram.ps1` lädt die Datei
in einer festen Version herunter und setzt den Pfad in `config.yaml`.

## Dateilisten

Die Direktive steht allein in einer Zeile und wird beim Bauen durch eine Liste von
Links ersetzt (die Syntax ist dieselbe wie im Vorgängerprojekt):

| Beispiel | Ergebnis |
| --- | --- |
| `[listfiles: protokolle/*.{pdf,docx}]` | PDF- und Word-Dateien im Unterordner `protokolle` |
| `[listfiles: *.pdf \| sort=desc]` | PDFs neben der Seite, absteigend (`asc`/`desc`, auch `auf`/`ab`) |
| `[listfiles: {*,**/*} \| exclude={*,**/*}.md]` | alle Dateien hier und darunter, ohne Markdown |
| `[listfiles: {*,**/*} \| view=tree]` | als Ordnerbaum (Ordner fett, Inhalt eingerückt) |

Globs gelten relativ zur Seite: `*` und `?` innerhalb eines Ordners, `**` über
Ordner hinweg, `{a,b}` als Alternativen, ohne Groß-/Kleinschreibung. `exclude` darf
mehrfach vorkommen. `..` ist erlaubt, solange der Pfad im Bereich bleibt; absolute
Pfade und Pfade aus dem Bereich heraus werden gemeldet und ergeben eine leere Liste.
Verknüpfungen werden schon beim Kopieren nicht verfolgt. Früher erzeugte Blöcke
(`<!-- auto-listfiles:… -->`) werden erkannt und neu erzeugt. In Code-Blöcken
bleibt die Direktive stehen, damit Hilfeseiten sie als Beispiel zeigen können.

## Komponenten

| Modul | Aufgabe |
| --- | --- |
| `config` | `config.yaml` laden und prüfen (Überschneidungen, doppelte Slugs) |
| `discovery` | Quellordner aus den Einträgen ermitteln |
| `fingerprint` | Hash über Dateien, Konfiguration und Versionen; unverändert → kein Build |
| `stage` | Quelle gefiltert in den Arbeitsordner kopieren |
| `obsidian` | Callouts, Anhang-Links und Wikilinks übersetzen |
| `listfiles` | `[listfiles: …]` auflösen |
| `blog` | Blog erkennen, Datum ergänzen, Plugin nur dort einschalten |
| `mermaid` | Mermaid-Bibliothek lokal einbinden |
| `scaffold`, `migrate_blog` | `new` aus der Vorlage, Blog-Umstieg vom Vorgängerprojekt |
| `siteconfig` | `zensical.toml` aus Vorgaben, Eintrag und `_site.yml` erzeugen |
| `access` | `web.config` aus `read_groups` erzeugen (austauschbar) |
| `build` | `zensical build` aufrufen, Warnungen einsammeln |
| `publish` | Versionsordner, Umschalten, Rollback, Löschschutz |
| `state`, `runtime`, `logs`, `alerts` | Zustand, Sperre gegen parallele Läufe, Logs, Alarme |
| `portal`, `jobqueue`, `history`, `watchdog` | Portal-Datenbank, Aufträge (`run --queued`), Verlauf, Wächter der Zeitsteuerung |
| `runner`, `cli` | `validate`, `plan`, `run`, `preview`, `rollback`, `releases`, `portal`, `new`, `migrate-blog` |

Exit-Codes: 0 = alles in Ordnung, 1 = Warnungen, 2 = einzelne Websites nicht
veröffentlicht, 3 = Lauf abgebrochen.

## Portal

Ein eigenes Portal (ASP.NET Core mit Windows-Anmeldung, SQLite), getrennt vom
Portal von owui-folder-sync: Das Dienstkonto des Publishers braucht Schreibrechte
auf dem Webserver, das von owui-folder-sync nicht, und zwei Projekte sollen keine
Datenbank teilen. Es läuft als eigene Anwendung mit eigenem App-Pool in derselben
IIS-Site wie das Portal von owui-folder-sync. Gleiche Technik, gleiches Layout,
gleiche Rollen (Admin, Bearbeiter je Bereich). Funktionen: Bereiche und Gruppen
pflegen, Zeitpläne, „Jetzt veröffentlichen“, Vorschau, Rollback, Verlauf mit
Build-Warnungen. Bedienung und Einstellungen: [portal.md](portal.md).

### Portal-Datenbank

`portal.db` (SQLite, WAL) liegt im Datenordner. Portal und Publisher teilen sich die
Datei mit fester Aufgabenteilung:

| Tabelle | schreibt | Inhalt |
| --- | --- | --- |
| `areas` | Portal | Bereiche, Felder wie ein Eintrag unter `sites:` (dazu `edit_groups`) |
| `schedules` | Portal | Zeitpläne: Uhrzeit, Wochentage, alle Websites oder ein Bereich |
| `jobs` | Portal legt an, Publisher setzt Status | Aufträge `run`, `preview`, `rollback` |
| `runs`, `run_sites` | Publisher | Verlauf je Lauf und Website, mit Warnungen und Änderungen |
| `audit`, `meta` | Portal | wer hat was geändert; Lebenszeichen der Zeitsteuerung |

Das Schema steht in `src/zensical_publisher/portal_schema.sql`;
`zensical-publisher portal init-db` legt es an oder hebt es an (`PRAGMA
user_version`). In `config.yaml` schaltet der Abschnitt `portal:` das ein:

```yaml
portal:
  database: portal.db
  preview_groups: ["FIRMA\\Wissen-Admins"]   # sehen jede Vorschau
```

Bereiche aus dem Portal kommen zu den Einträgen aus `config.yaml` dazu. Jeder
Bereich wird einzeln geprüft (Felder, doppelte Namen und slugs, überlappende
Ordner); ein fehlerhafter Bereich wird gemeldet (Ereignis 2006) und nicht
veröffentlicht, die übrigen laufen. Jeder Lauf kommt in den Verlauf, auch einer aus
der Aufgabenplanung.

### Aufträge

Das Portal legt einen Auftrag an und startet `zensical-publisher run --queued` als
eigenen Prozess unter dem Dienstkonto. Der Prozess holt die Sperre (wartet bis zu
einer Stunde auf einen laufenden Lauf), markiert liegengebliebene Aufträge als
abgebrochen und arbeitet die Warteschlange ab. Gleiche Aufträge, die zusammen
warten, werden einmal erledigt. Während des Laufs steht der grobe Stand in
`jobs.message`. „Abbrechen“ im Portal setzt den Status `cancelling`; der Lauf
hört vor der nächsten Website auf.

### Vorschau

`preview` baut eine Website nach `/_vorschau/<slug>/`, ohne Löschschutz und ohne
sie zu veröffentlichen; Warnungen verhindern die Vorschau nicht. Die `web.config`
der Vorschau lässt nur `edit_groups` des Bereichs und `portal.preview_groups` zu,
der Ordner `_vorschau` selbst ist für alle gesperrt. Ohne Bearbeitergruppen gibt es
keine Vorschau (sonst wäre unveröffentlichter Inhalt für alle lesbar).

### Rollback

`rollback` schaltet mit zwei Umbenennungen auf eine frühere Version aus
`_releases` zurück; die bisherige Version bleibt dort für den Weg zurück. Die
`web.config` kommt aus dem heutigen Eintrag, damit geänderte Lesegruppen auch für
die alte Version gelten. Danach speichert der Publisher den Fingerabdruck der
Quelle: Die zurückgeschaltete Version bleibt online, bis sich die Quelle ändert.

### Zeitsteuerung

Wie bei owui-folder-sync: Die Zeitsteuerung läuft im Portal (App-Pool mit
`AlwaysRunning`, ohne Leerlauf-Timeout). Sie legt fällige Aufträge an, startet
`run --queued` und schreibt ein Lebenszeichen in `meta`. Eine geplante Aufgabe ruft
regelmäßig `portal check-scheduler` auf. Der Wächter meldet Ereignis 2010, wenn das
Lebenszeichen älter als 15 Minuten ist (obwohl Zeitpläne eingeschaltet sind) oder
ein Auftrag länger als 30 Minuten wartet.

## Umsetzung in Schritten

| Schritt | Inhalt |
| --- | --- |
| 1. Gerüst ✅ | uv-Projekt, CLAUDE.md, CI, Neutralitätsprüfung, Probebau-Test |
| 2. Kern ✅ | config, stage, siteconfig, build, publish, runner; `validate`, `plan`, `run` für `folder` |
| 3. Inhalte ✅ | `listfiles` und `obsidian` mit Tests |
| 4. Robustheit ✅ | discovery mit `subfolders`, Fingerabdruck, Sperre, Logs, Alarme, `access` |
| 5. Vorlage und Blog ✅ | neutrale Obsidian-Vorlage, `new`, Blog über das native Plugin, `migrate-blog` |
| 6. Windows-Betrieb ✅ | `deploy/windows` (Installation, Dienstkonto, Aufgabenplanung, IIS-Einrichtung, Mermaid), Abnahme-Skripte, Windows-CI mit echtem IIS; siehe [betrieb-windows.md](betrieb-windows.md) |
| 7. Portal | 7a ✅ Publisher-Seite: `portal.db`, Aufträge, Vorschau, Rollback, Verlauf, Wächter; 7b ✅ Portal-App ([portal.md](portal.md)); 7c ✅ Installation im IIS und Windows-CI ([betrieb-windows.md](betrieb-windows.md#portal-installieren)) |
| 8. Umstieg | 8a ✅ Import vorhandener Bereiche mit Gruppen aus den NTFS-Rechten ([umstieg.md](umstieg.md)); 8b ✅ Parallelbetrieb in einem Unterpfad mit Vergleich (`compare`); 8c ✅ Umschalten mit Bestandsschutz und Rückweg ([umstieg.md](umstieg.md#umschalten)) |
