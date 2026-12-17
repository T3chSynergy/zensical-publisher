# Seiten gestalten

Mit ein paar Bausteinen werden Seiten übersichtlicher. Die Beispiele kannst du
kopieren und anpassen.

## Hinweisboxen

Hinweisboxen schreibst du als Callout. Obsidian zeigt sie sofort an, die
Website ebenso.

```markdown
> [!note] Gut zu wissen
> Ein Hinweis mit hilfreichen Zusatzinformationen.

> [!warning] Achtung
> Hier ist besondere Vorsicht nötig.
```

> [!note] Gut zu wissen
> So sieht ein Hinweis aus.

Weitere Arten: `tip`, `info`, `success`, `question`, `danger`, `example`,
`quote`.

## Aufklappbare Bereiche

Ein `-` hinter der Art macht die Box zugeklappt, ein `+` aufgeklappt:

```markdown
> [!question]- Häufige Frage: Wo finde ich das Formular?
> Im Ordner `vorlagen`.
```

> [!question]- Häufige Frage: Wo finde ich das Formular?
> Im Ordner `vorlagen`.

## Tabs für Varianten

```markdown
=== "Variante A"

    Inhalt für Variante A

=== "Variante B"

    Inhalt für Variante B
```

=== "Variante A"

    Inhalt für Variante A

=== "Variante B"

    Inhalt für Variante B

Obsidian zeigt Tabs nur als Text an, erst die Website stellt sie als Tabs dar.

## Diagramme

````markdown
```mermaid
graph LR
  A[Antrag] --> B[Prüfung]
  B --> C[Entscheidung]
```
````

```mermaid
graph LR
  A[Antrag] --> B[Prüfung]
  B --> C[Entscheidung]
```

Mehr Bausteine beschreibt die
[Dokumentation von Zensical](https://zensical.org/docs/authoring/markdown/).
