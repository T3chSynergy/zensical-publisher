namespace ZensicalPublisher.Portal.Services;

/// <summary>
/// Fehlerliste oben auf einer Formularseite: jede Meldung mit dem Namen des Felds und
/// einem Link, der zum Feld springt. So sieht man nach dem Speichern sofort, was fehlt.
/// </summary>
public sealed record ErrorSummary(
    IReadOnlyDictionary<string, List<string>> Errors,
    string IdPrefix = "Form_",
    IReadOnlyDictionary<string, string>? Ids = null)
{
    private static readonly Dictionary<string, string> Labels = new(StringComparer.OrdinalIgnoreCase)
    {
        ["Name"] = "Titel",
        ["Path"] = "Ordner",
        ["Mode"] = "Modus",
        ["Slug"] = "Ordnername",
        ["ReadGroups"] = "Lesegruppen",
        ["EditGroups"] = "Bearbeiter",
        ["Exclude"] = "Ausgenommene Unterordner",
        ["Ignore"] = "Ausschlussliste",
        ["MaxDeleteRatio"] = "Löschschutz",
        ["DeleteGuardMinFiles"] = "Löschschutz",
        ["AreaId"] = "Ziel",
        ["Time"] = "Uhrzeit",
        ["Days"] = "Wochentage",
    };

    private static readonly List<string> Order = [.. Labels.Keys];

    /// <summary>Meldungen in der Reihenfolge der Felder auf der Seite.</summary>
    public IEnumerable<(string Anchor, string Label, string Message)> Items =>
        Errors
            .OrderBy(kv => Order.FindIndex(k => string.Equals(k, kv.Key, StringComparison.OrdinalIgnoreCase)) is var i and >= 0 ? i : int.MaxValue)
            .SelectMany(kv => kv.Value.Select(m => (
                "#" + (Ids?.GetValueOrDefault(kv.Key) ?? IdPrefix + kv.Key),
                Labels.GetValueOrDefault(kv.Key, kv.Key),
                m)));
}
