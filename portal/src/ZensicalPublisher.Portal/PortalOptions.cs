namespace ZensicalPublisher.Portal;

/// <summary>Einstellungen aus appsettings.json, Abschnitt "Portal".</summary>
public sealed class PortalOptions
{
    public const string Section = "Portal";

    /// <summary>SQLite-Datei, die zensical-publisher mit "portal init-db" anlegt.</summary>
    public string Database { get; set; } = @"C:\ProgramData\zensical-publisher\portal.db";

    /// <summary>Windows-Gruppen der Admins, z. B. "FIRMA\Wissen-Admins".</summary>
    public List<string> AdminGroups { get; set; } = [];

    /// <summary>Domäne für Gruppen ohne Präfix ("Wissen-Vertrieb-Lesen" → "FIRMA\Wissen-Vertrieb-Lesen").</summary>
    public string? DefaultDomain { get; set; }

    /// <summary>Adresse der Wissens-Site (publish.root im IIS), für Links auf Websites und Vorschau.</summary>
    public string? SiteUrl { get; set; }

    /// <summary>Ordner der Wissens-Site (publish.root), um die Versionen für ein Rollback zu zeigen.</summary>
    public string? PublishRoot { get; set; }

    /// <summary>Ordner der früheren Versionen unter PublishRoot (publish.releases_dir).</summary>
    public string ReleasesDir { get; set; } = "_releases";

    /// <summary>Mindestabstand zwischen zwei gleichen Aufträgen eines Bereichs (gilt nicht für Admins).</summary>
    public int MinMinutesBetweenRuns { get; set; } = 5;

    /// <summary>zensical-publisher.exe; leer = Aufträge bleiben liegen.</summary>
    public string? PublisherExecutable { get; set; }

    /// <summary>config.yaml für PublisherExecutable (leer = Standardort).</summary>
    public string? PublisherConfig { get; set; }

    /// <summary>Ordner für letzter-queued.txt (leer = "logs" neben config.yaml).</summary>
    public string? LogDirectory { get; set; }

    /// <summary>Zeitsteuerung und Ausführung im Hintergrund (in den Tests aus).</summary>
    public bool SchedulerEnabled { get; set; } = true;

    /// <summary>So oft prüft die Zeitsteuerung Zeitpläne und Warteschlange.</summary>
    public int SchedulerIntervalSeconds { get; set; } = 20;

    /// <summary>Verpasste Termine (Portal war aus) werden nachgeholt, wenn sie höchstens so alt sind.</summary>
    public int CatchUpHours { get; set; } = 12;

    /// <summary>Greift ein Abbruch nicht so lange (Website wird gerade gebaut), wird der Prozess hart beendet.</summary>
    public int HardCancelMinutes { get; set; } = 10;

    /// <summary>So lange wartet ein gestarteter Publisher auf einen anderen, noch laufenden Lauf.</summary>
    public int WaitForLockMinutes { get; set; } = 60;
}
