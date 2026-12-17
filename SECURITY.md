# Sicherheitsrichtlinie

## Sicherheitslücken melden

Bitte melde Sicherheitslücken **nicht** über öffentliche Issues oder Pull
Requests.

Nutze stattdessen die private Meldefunktion von GitHub:
**Security → Report a vulnerability** in diesem Repository
([Privately reporting a security vulnerability](https://docs.github.com/de/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).

Hilfreich sind eine Beschreibung der Lücke und ihrer Auswirkungen, Schritte zum
Nachstellen, die betroffene Version bzw. der Commit und, falls vorhanden, ein
Vorschlag zur Behebung.

## Unterstützte Versionen

Das Projekt befindet sich in einer frühen Phase. Sicherheitskorrekturen erfolgen
ausschließlich auf dem Branch `main`.

## Sicherheitsgrundsätze für dieses Projekt

- **Keine Geheimnisse und keine Betriebsdaten im Repository.** Das Repository
  ist öffentlich und neutral (siehe [CLAUDE.md](CLAUDE.md)).
- **Minimale Rechte.** Das Dienstkonto liest die Quellordner nur und schreibt
  nur in das Veröffentlichungsziel.
- **Quelle bleibt unberührt.** Der Publisher schreibt nie in die Ordner der
  Autoren.
- **Zugriff je Website.** Lesegruppen gelten immer für eine ganze Website, weil
  ihr Suchindex den Text aller Seiten enthält. Fehlt die Zugriffsregel, ist die
  Website gesperrt, nicht offen. Eine `web.config` aus der Quelle wird nie
  übernommen; frühere Versionen sind nicht abrufbar.
- **Pfade bleiben im Bereich.** Dateilisten und Links dürfen nicht aus dem
  Bereichsordner herausführen.
- **Protokolle ohne Inhalte.** Logs enthalten Pfade und Status, keine
  Dateiinhalte und keine Zugangsdaten.

Ein versehentlich eingechecktes Geheimnis gilt als kompromittiert: Bitte sofort
widerrufen bzw. ändern. Das Entfernen aus der Git-Historie allein reicht nicht.
