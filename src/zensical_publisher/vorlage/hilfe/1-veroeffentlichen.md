# Veröffentlichen und Ordnerstruktur

## Wie wird veröffentlicht?

Der Ordner dieses Bereichs liegt auf dem Fileserver. Wer den Ordner bearbeiten
darf, kann auch die Inhalte pflegen. Ein Dienst baut daraus regelmäßig die
Website und veröffentlicht sie als Unterordner der Wissens-Website.

- Änderungen erscheinen nach dem nächsten Lauf, ohne dass du etwas tun musst.
- Wer die Website lesen darf, legt die Administration fest. Das ist unabhängig
  davon, wer den Ordner auf dem Fileserver bearbeiten darf.

> [!note] Was nicht veröffentlicht wird
> Der Ordner `.obsidian`, der Papierkorb `.trash`, temporäre Dateien von Office
> (`~$…`) und Dateien namens `web.config` werden nie veröffentlicht.

## Ordner und Dateinamen

Jeder Bereich braucht eine `index.md` als Startseite. Darunter kannst du Ordner
anlegen, zum Beispiel `themen`, `prozesse` oder `vorlagen`.

- Wähle **klare Ordnernamen** und **sprechende Dateinamen**, zum Beispiel
  `eingangspruefung.md` statt `doc1.md`.
- Sortiert wird nach dem Namen. Eine vorangestellte Zahl (`1-…`, `2-…`) legt
  die Reihenfolge fest.

## Navigation und Seitentitel

Die Navigation folgt den Ordnern und Dateien.

- Eine Seite heißt so wie ihre erste Überschrift (`# …`). Ohne Überschrift wird
  der Dateiname verwendet.
- Ein Ordner heißt so wie die erste Überschrift seiner `index.md`. Ohne
  `index.md` wird der Ordnername verwendet.

> [!tip] Empfehlung
> Gib jeder Seite eine klare erste Überschrift. Dann bleibt die Navigation gut
> lesbar.

## Wenn etwas nicht klappt

Tote Links, Bilder ohne Beschreibung oder unbekannte Seiten meldet der Dienst
der Administration mit Datei und Zeile. Die Website bleibt dabei erreichbar: Im
Zweifel bleibt die letzte funktionierende Fassung online.
