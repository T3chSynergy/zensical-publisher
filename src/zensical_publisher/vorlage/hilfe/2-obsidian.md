# Obsidian kurz erklärt

[Obsidian](https://obsidian.md) ist ein Editor für Markdown-Dateien. Links
siehst du die Ordner und Dateien, rechts den Inhalt der ausgewählten Seite.

## Bereich öffnen

1. Starte Obsidian und wähle **Ordner als Vault öffnen**.
2. Wähle den Ordner dieses Bereichs auf dem Fileserver.
3. Wähle links eine Seite aus, zum Beispiel `index`. Obsidian zeigt die Dateien
   ohne die Endung `.md` an.
4. Neue Seiten legst du mit **Neue Notiz** an.

Obsidian speichert sofort und automatisch, einen Speichern-Knopf gibt es nicht.

> [!warning] Einstellungen nicht ändern
> Im Ordner `.obsidian` liegen Einstellungen für diesen Bereich, zum Beispiel
> dass Links als normale Markdown-Links mit relativem Pfad angelegt werden.
> Bitte lass sie so, sonst funktionieren Links auf der Website nicht zuverlässig.

## Bilder und Dateien einfügen

Ziehst du ein Bild oder eine Datei in eine Seite, legt Obsidian sie im
Unterordner `assets` ab und fügt einen Link ein.

- **Bilder:** Ergänze immer eine kurze Beschreibung in den eckigen Klammern,
  zum Beispiel `![Ablauf der Eingangsprüfung](assets/ablauf.png)`. Screenreader
  lesen sie vor.
- **PDF- und Word-Dateien:** Obsidian fügt sie mit `!` ein. Auf der Website wird
  daraus automatisch ein normaler Link. Schöner ist ein sprechender Linktext:
  `[Merkblatt Eingangsprüfung](assets/merkblatt.pdf)`.

## Was die Website aus Obsidian übernimmt

| In Obsidian | Auf der Website |
| --- | --- |
| Callouts `> [!note]` | Hinweisboxen |
| Einklappbare Callouts `> [!note]-` | Aufklappbare Hinweisboxen |
| Eingebettete PDF- oder Word-Dateien | Links zum Herunterladen |
| Wikilinks `[[Seite]]` | Normale Links |
