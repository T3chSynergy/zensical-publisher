using System.Globalization;
using System.Text.Json;
using Microsoft.Extensions.Options;

namespace ZensicalPublisher.Portal.Services;

/// <summary>Eine Version einer Website: online (unter &lt;slug&gt;) oder vorrätig (unter _releases).</summary>
public sealed record Release(string Id, string? Published, bool Live);

/// <summary>Liest die Versionen einer Website aus dem Ordner der Wissens-Site (nur lesend).</summary>
public interface IReleaseStore
{
    /// <summary>Online-Version zuerst, dann vorrätige, neueste zuerst. Leer, wenn nichts lesbar ist.</summary>
    IReadOnlyList<Release> List(string slug);
}

/// <summary>Gleiche Regeln wie list_releases() in publish.py.</summary>
public sealed class ReleaseStore(IOptions<PortalOptions> options, ILogger<ReleaseStore> log) : IReleaseStore
{
    public const string Marker = ".publisher-release.json";
    private const string NewSuffix = ".neu";

    public IReadOnlyList<Release> List(string slug)
    {
        var o = options.Value;
        if (string.IsNullOrWhiteSpace(o.PublishRoot) || !SlugPattern.IsValid(slug))
        {
            return [];
        }
        var list = new List<Release>();
        try
        {
            var live = Path.Combine(o.PublishRoot, slug);
            if (Directory.Exists(live))
            {
                var m = ReadMarker(live);
                list.Add(new Release(m.Release ?? "?", m.Published, true));
            }
            var releases = Path.Combine(o.PublishRoot, o.ReleasesDir, slug);
            if (Directory.Exists(releases))
            {
                foreach (var dir in Directory.EnumerateDirectories(releases)
                             .Select(d => new DirectoryInfo(d))
                             .Where(d => !d.Name.EndsWith(NewSuffix, StringComparison.Ordinal))
                             .OrderByDescending(d => d.Name, StringComparer.Ordinal))
                {
                    list.Add(new Release(dir.Name, ReadMarker(dir.FullName).Published, false));
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log.LogWarning(ex, "Versionen von {Slug} nicht lesbar", slug);
        }
        return list;
    }

    private static (string? Release, string? Published) ReadMarker(string dir)
    {
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(Path.Combine(dir, Marker)));
            string? Get(string key) =>
                doc.RootElement.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
            return (Get("release"), Get("published"));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            return (null, null);
        }
    }

    /// <summary>"2026-03-01T10:15:00" → "01.03.2026 10:15" (Ortszeit des Servers, wie geschrieben).</summary>
    public static string FormatPublished(string? iso) =>
        DateTime.TryParse(iso, CultureInfo.InvariantCulture, DateTimeStyles.None, out var t)
            ? t.ToString("dd.MM.yyyy HH:mm", CultureInfo.GetCultureInfo("de-DE"))
            : iso ?? "";
}

/// <summary>slug-Regeln wie in config.py.</summary>
public static partial class SlugPattern
{
    public static readonly HashSet<string> Reserved = ["_releases", "_vorschau", "assets", "search"];

    public static bool IsValid(string slug) => Regex().IsMatch(slug) && !Reserved.Contains(slug);

    [System.Text.RegularExpressions.GeneratedRegex("^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")]
    private static partial System.Text.RegularExpressions.Regex Regex();
}
