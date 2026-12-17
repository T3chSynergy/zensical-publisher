# Anhänge und Dateilisten

## Anhänge

PDF-, Word- und andere Dateien werden mitveröffentlicht. Lege sie im Unterordner
`assets` neben der Seite ab und verlinke sie:

```markdown
[Merkblatt Eingangsprüfung](assets/merkblatt.pdf)
```

## Dateilisten automatisch erzeugen

Für Sammlungen wie Protokolle oder Formulare musst du keine Linkliste von Hand
pflegen. Schreibe den Befehl `listfiles` in eine eigene Zeile, die Liste
entsteht bei jedem Veröffentlichen neu.

```markdown
[listfiles: protokolle/*.pdf]
```

Pfade gelten relativ zum Ordner der Seite. Mit `..` erreichst du übergeordnete
Ordner, aber nie etwas außerhalb des Bereichs.

### Beispiele

| Befehl | Ergebnis |
| --- | --- |
| `[listfiles: protokolle/*.pdf]` | PDF-Dateien im Ordner `protokolle` |
| `[listfiles: protokolle/*.{pdf,docx}]` | PDF- und Word-Dateien |
| `[listfiles: protokolle/*.pdf \| sort=desc]` | Neueste zuerst (absteigend nach Name) |
| `[listfiles: formulare/**/* \| view=tree]` | Alle Dateien darunter als Baum |
| `[listfiles: {*,**/*} \| exclude={*,**/*}.md]` | Alles außer Markdown-Seiten |

### Platzhalter

| Platzhalter | Bedeutung |
| --- | --- |
| `*` | Beliebige Zeichen innerhalb eines Ordners |
| `?` | Genau ein Zeichen |
| `**` | Beliebige Zeichen über Ordner hinweg |
| `{pdf,docx}` | Eine der Möglichkeiten |

Groß- und Kleinschreibung spielt keine Rolle.

> [!tip] Datum vorn im Dateinamen
> Beginnen Dateinamen mit dem Datum (`2026-04-15-teamrunde.pdf`), sortiert
> `sort=desc` die neuesten nach oben.
