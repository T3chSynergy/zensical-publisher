using System.Globalization;
using System.Text.Json;

namespace ZensicalPublisher.Portal;

public static class AuditLabels
{
    public static string Label(string action) => action switch
    {
        "area.create" => "Bereich angelegt",
        "area.update" => "Bereich geändert",
        "area.delete" => "Bereich gelöscht",
        "job.request" => "Auftrag angefordert",
        "job.cancel" => "Abbruch angefordert",
        "schedule.create" => "Zeitplan angelegt",
        "schedule.update" => "Zeitplan geändert",
        "schedule.delete" => "Zeitplan gelöscht",
        _ => action,
    };

    private static readonly Dictionary<string, string> Fields = new()
    {
        ["name"] = "Titel",
        ["path"] = "Ordner",
        ["mode"] = "Modus",
        ["slug"] = "Ordnername",
        ["description"] = "Beschreibung",
        ["read_groups"] = "Lesegruppen",
        ["edit_groups"] = "Bearbeiter",
        ["exclude"] = "Ausgenommen",
        ["ignore"] = "Ausschlussliste",
        ["strict"] = "Streng",
        ["max_delete_ratio"] = "Löschschutz",
        ["delete_guard_min_files"] = "Löschschutz ab",
        ["enabled"] = "Eingeschaltet",
        ["target"] = "Ziel",
        ["kind"] = "Art",
        ["site"] = "Website",
        ["release"] = "Version",
        ["time"] = "Uhrzeit",
        ["weekdays"] = "Wochentage",
        ["status"] = "Status",
    };

    /// <summary>Gespeicherte Details (JSON) als lesbare Zeilen „Feld: Wert“ bzw. „Feld: alt → neu“.</summary>
    public static List<(string Field, string Text)> Describe(string? details)
    {
        var lines = new List<(string, string)>();
        if (string.IsNullOrWhiteSpace(details))
        {
            return lines;
        }
        JsonDocument doc;
        try
        {
            doc = JsonDocument.Parse(details);
        }
        catch (JsonException)
        {
            lines.Add(("", details));
            return lines;
        }
        using (doc)
        {
            if (doc.RootElement.ValueKind != JsonValueKind.Object)
            {
                lines.Add(("", details));
                return lines;
            }
            foreach (var p in doc.RootElement.EnumerateObject())
            {
                var label = Fields.GetValueOrDefault(p.Name, p.Name);
                if (p.Value.ValueKind == JsonValueKind.Object
                    && p.Value.TryGetProperty("alt", out var alt) && p.Value.TryGetProperty("neu", out var neu))
                {
                    lines.Add((label, $"{Value(p.Name, alt)} → {Value(p.Name, neu)}"));
                }
                else if (!IsEmpty(p.Value))
                {
                    lines.Add((label, Value(p.Name, p.Value)));
                }
            }
        }
        return lines;
    }

    private static bool IsEmpty(JsonElement v) =>
        v.ValueKind == JsonValueKind.Null || (v.ValueKind == JsonValueKind.Array && v.GetArrayLength() == 0);

    private static string Value(string field, JsonElement v)
    {
        switch (v.ValueKind)
        {
            case JsonValueKind.Null:
                return field is "ignore" or "strict" ? "Vorgabe" : "–";
            case JsonValueKind.True:
                return "ja";
            case JsonValueKind.False:
                return "nein";
            case JsonValueKind.Array:
                return v.GetArrayLength() == 0 ? "keine" : string.Join(", ", v.EnumerateArray().Select(e => Value(field, e)));
            case JsonValueKind.Number when field == "max_delete_ratio":
                return v.GetDouble().ToString("P0", CultureInfo.GetCultureInfo("de-DE"));
            case JsonValueKind.String when field == "mode":
                return v.GetString() == "subfolders" ? "Unterordner" : "Einzelordner";
            case JsonValueKind.String:
                return v.GetString() ?? "";
            default:
                return v.GetRawText();
        }
    }
}
