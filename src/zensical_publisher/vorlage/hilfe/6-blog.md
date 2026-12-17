# Blog

Ein Blog eignet sich für Neuigkeiten mit Datum. Sobald es im Bereich den Ordner
`blog/posts` gibt, erscheint auf der Website ein Blog mit Übersicht, Archiv
nach Jahren und Kategorien.

## Beitrag schreiben

Lege im Ordner `blog/posts` eine Datei an, deren Name mit dem Datum beginnt:
`2026-04-15-neues-formular.md`.

```markdown
---
categories:
  - Formulare
---

# Neues Formular für Anträge

Ab sofort gibt es ein neues Antragsformular.

<!-- more -->

Hier steht der Rest des Beitrags. Auf der Übersicht erscheint nur der Text vor
der Markierung „more“.
```

- Das Datum kommt aus dem Dateinamen. Alternativ schreibst du es in den Kopf:
  `date: 2026-04-15`.
- Ein Beitrag ohne Datum wird nicht veröffentlicht.
- Ohne `<!-- more -->` erscheint der ganze Beitrag auf der Übersicht.

## Startseite des Blogs

Die Datei `blog/index.md` enthält nur die Überschrift, zum Beispiel `# Neuigkeiten`.
Die Liste der Beiträge ergänzt die Website selbst.
