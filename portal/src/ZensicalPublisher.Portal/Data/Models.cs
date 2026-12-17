namespace ZensicalPublisher.Portal.Data;

public static class AreaModes
{
    public const string Folder = "folder";
    public const string Subfolders = "subfolders";
}

/// <summary>Ein Bereich: entspricht einem Eintrag unter "sites" in config.yaml.</summary>
public sealed class Area
{
    public long Id { get; set; }

    /// <summary>Titel der Website(s); im Modus subfolders mit {subfolder}.</summary>
    public string Name { get; set; } = "";
    public string Path { get; set; } = "";
    public string Mode { get; set; } = AreaModes.Folder;

    /// <summary>Ordner- und URL-Name; Pflicht bei folder, optional mit {subfolder} bei subfolders.</summary>
    public string? Slug { get; set; }
    public string? Description { get; set; }

    /// <summary>Windows-Gruppen mit Leserecht auf die Website(s); leer = alle angemeldeten Benutzer.</summary>
    public List<string> ReadGroups { get; set; } = [];

    /// <summary>Windows-Gruppen der Bearbeiter: Portal, Vorschau, Veröffentlichen, Rollback.</summary>
    public List<string> EditGroups { get; set; } = [];

    /// <summary>Nur subfolders: Unterordner, die keine Website werden (* und ? erlaubt).</summary>
    public List<string> Exclude { get; set; } = [];

    /// <summary>Ausschlussliste; null = Vorgabe aus config.yaml.</summary>
    public List<string>? Ignore { get; set; }

    /// <summary>Warnungen von Zensical verhindern die Veröffentlichung; null = Vorgabe.</summary>
    public bool? Strict { get; set; }
    public double? MaxDeleteRatio { get; set; }
    public int? DeleteGuardMinFiles { get; set; }

    public bool Enabled { get; set; } = true;
    public string CreatedAt { get; set; } = "";
    public string UpdatedAt { get; set; } = "";
    public string? UpdatedBy { get; set; }

    public bool IsSubfolders => Mode == AreaModes.Subfolders;
}

public static class JobKinds
{
    public const string Run = "run";
    public const string Preview = "preview";
    public const string Rollback = "rollback";

    public static string Label(string kind) => kind switch
    {
        Run => "Veröffentlichen",
        Preview => "Vorschau",
        Rollback => "Zurückschalten",
        _ => kind,
    };
}

public static class JobStatuses
{
    public const string Queued = "queued";
    public const string Running = "running";
    public const string Cancelling = "cancelling";
    public const string Cancelled = "cancelled";
    public const string Aborted = "aborted";

    public static bool IsActive(string status) => status is Queued or Running or Cancelling;

    public static string Label(string status) => status switch
    {
        "queued" => "wartet",
        "running" => "läuft",
        "cancelling" => "wird abgebrochen",
        "cancelled" => "abgebrochen (im Portal)",
        "done" => "fertig",
        "warnings" => "fertig mit Warnungen",
        "failed" => "fehlgeschlagen",
        "blocked" => "gesperrt (Löschschutz)",
        "aborted" => "abgebrochen",
        _ => status,
    };
}

public static class RunStatuses
{
    /// <summary>CSS-Klasse für den Status einer Website (Texte schreibt der Publisher).</summary>
    public static string Css(string? status) => status switch
    {
        "veröffentlicht" or "unverändert" or "Vorschau aktualisiert" or "zurückgeschaltet" => "ok",
        "bereit (nicht veröffentlicht)" => "ok",
        "Löschschutz" => "blocked",
        "fehlgeschlagen" => "failed",
        null => "none",
        _ => "warnings",
    };

    public static string Trigger(string trigger) => trigger switch
    {
        "scheduled" => "Zeitplan",
        "manual" => "Portal",
        "cli" => "von Hand (Server)",
        _ => trigger,
    };

    public static string Result(int? exitCode) => exitCode switch
    {
        0 => "ok",
        1 => "Warnungen",
        2 => "teilweise fehlgeschlagen",
        3 => "abgebrochen",
        null => "läuft",
        _ => $"Exit-Code {exitCode}",
    };
}

public static class JobTriggers
{
    public const string Manual = "manual";
    public const string Scheduled = "scheduled";
}

/// <summary>Auftrag; AreaId und Site null = alle Websites.</summary>
public sealed record Job(
    long Id,
    string Kind,
    long? AreaId,
    string? AreaName,
    string? Site,
    string? Release,
    string Trigger,
    long? ScheduleId,
    string RequestedBy,
    string RequestedAt,
    string Status,
    string? StartedAt,
    string? FinishedAt,
    long? RunId,
    string? Message,
    int? Pid,
    string? CancelRequestedAt,
    string? CancelRequestedBy)
{
    public bool IsFullRun => AreaId is null && Site is null;

    public string Target => (AreaName, Site) switch
    {
        (null, null) when AreaId is null => "alle Websites",
        (_, { } site) => site,
        ({ } name, null) => name,
        _ => $"Bereich {AreaId}",
    };
}

/// <summary>Zeitplan; AreaId null = alle Websites.</summary>
public sealed class Schedule
{
    public long Id { get; set; }
    public long? AreaId { get; set; }
    public string? AreaName { get; set; }

    /// <summary>Ortszeit des Servers, "HH:mm".</summary>
    public string Time { get; set; } = "06:00";

    /// <summary>Bitmaske Mo = 1 … So = 64.</summary>
    public int Weekdays { get; set; } = Services.Schedules.AllDays;
    public bool Enabled { get; set; } = true;

    /// <summary>Zuletzt ausgelöster Termin (Ortszeit, "yyyy-MM-ddTHH:mm").</summary>
    public string? LastSlot { get; set; }
    public string CreatedAt { get; set; } = "";
    public string UpdatedAt { get; set; } = "";
    public string? UpdatedBy { get; set; }

    public bool IsFullRun => AreaId is null;
    public string Target => AreaId is null ? "alle Websites" : AreaName ?? $"Bereich {AreaId}";
}

public sealed record Run(
    long Id,
    string Kind,
    string StartedAt,
    string? FinishedAt,
    string Trigger,
    string? Selection,
    int? ExitCode,
    string? Summary);

/// <summary>Ergebnis einer Website in einem Lauf.</summary>
public sealed record SiteRun(
    long RunId,
    string Kind,
    string StartedAt,
    string Trigger,
    string Slug,
    string Name,
    string Status,
    string? Message,
    List<string> Warnings,
    int Added,
    int Changed,
    int Removed);

public sealed record AuditEntry(
    long Id,
    string At,
    string User,
    long? AreaId,
    string? AreaName,
    string Action,
    string? Details);
