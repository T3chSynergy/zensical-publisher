using System.Text;
using System.Text.RegularExpressions;

namespace ZensicalPublisher.Portal.Services;

/// <summary>Hilfen für Listen, Muster und Pfade – gleiche Regeln wie zensical-publisher.</summary>
public static partial class Patterns
{
    /// <summary>Zeilen oder Kommas → Liste ohne Leerzeilen, Doppelte (ohne Groß/Klein) entfernt.</summary>
    public static List<string> ParseList(string? text)
    {
        var result = new List<string>();
        if (string.IsNullOrWhiteSpace(text))
        {
            return result;
        }
        foreach (var raw in text.Split(['\n', '\r', ',', ';'], StringSplitOptions.RemoveEmptyEntries))
        {
            var item = raw.Trim();
            if (item.Length > 0 && !result.Contains(item, StringComparer.OrdinalIgnoreCase))
            {
                result.Add(item);
            }
        }
        return result;
    }

    public static string FormatList(IEnumerable<string>? items) => items is null ? "" : string.Join("\n", items);

    /// <summary>fnmatch ohne Groß-/Kleinschreibung (* und ?), wie in Python.</summary>
    public static bool Matches(string text, string pattern)
    {
        var sb = new StringBuilder("^");
        foreach (var c in pattern)
        {
            sb.Append(c switch
            {
                '*' => ".*",
                '?' => ".",
                _ => Regex.Escape(c.ToString()),
            });
        }
        sb.Append('$');
        return Regex.IsMatch(text, sb.ToString(), RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Singleline);
    }

    /// <summary>Vergleichbarer Schlüssel eines Ordners (für Überschneidungen wie in config.py).</summary>
    public static string PathKey(string path)
    {
        var p = path.Trim().Replace('/', '\\');
        var prefix = p.StartsWith(@"\\", StringComparison.Ordinal) ? @"\\" : "";
        var body = MultiBackslash().Replace(p[prefix.Length..], @"\");
        if (body.Length > 1)
        {
            body = body.TrimEnd('\\');
        }
        return (prefix + body).ToLowerInvariant();
    }

    public static bool IsSameOrInside(string inner, string outer) =>
        inner == outer || inner.StartsWith(outer.TrimEnd('\\') + @"\", StringComparison.Ordinal);

    [GeneratedRegex(@"\\+")]
    private static partial Regex MultiBackslash();
}
