using System.Text.RegularExpressions;
using ZensicalPublisher.Portal.Data;

namespace ZensicalPublisher.Portal.Services;

/// <summary>
/// Prüft Eingaben mit denselben Regeln wie zensical-publisher (config.py). Was hier
/// durchrutscht (z. B. ein Konflikt mit einem Eintrag aus config.yaml), fängt der
/// Publisher ab: Er überspringt den Bereich und meldet den Fehler (Ereignis 2006).
/// </summary>
public sealed partial class AreaValidator(IGroupDirectory directory)
{
    public const string Placeholder = "{subfolder}";

    public sealed class Errors : Dictionary<string, List<string>>
    {
        public void Add(string field, string message)
        {
            if (!TryGetValue(field, out var list))
            {
                this[field] = list = [];
            }
            list.Add(message);
        }
    }

    public Errors ValidateArea(Area a, IEnumerable<Area> others)
    {
        var e = new Errors();
        CheckName(a, e);
        if (a.Mode is not (AreaModes.Folder or AreaModes.Subfolders))
        {
            e.Add(nameof(a.Mode), "Modus muss „Einzelordner“ oder „Unterordner“ sein.");
        }
        CheckSlug(a, e);
        CheckPath(a.Path, e);

        foreach (var (field, groups) in new[] { (nameof(a.ReadGroups), a.ReadGroups), (nameof(a.EditGroups), a.EditGroups) })
        {
            CheckUnique(groups, field, e);
            foreach (var g in groups)
            {
                if (g.IndexOfAny([',', '<', '>', '"', '&']) >= 0)
                {
                    e.Add(field, $"„{g}“: Gruppennamen dürfen , < > \" und & nicht enthalten.");
                }
                else if (!directory.Exists(g))
                {
                    e.Add(field, $"Windows-Gruppe „{g}“ nicht gefunden.");
                }
            }
        }
        if (!a.IsSubfolders && a.Exclude.Count > 0)
        {
            e.Add(nameof(a.Exclude), "Ausgenommene Unterordner gibt es nur im Modus „Unterordner“.");
        }
        foreach (var p in a.Ignore ?? [])
        {
            if (p.Trim('/', '\\', '*', '?').Length == 0)
            {
                e.Add(nameof(a.Ignore), $"„{p}“ würde alle Dateien ausschließen.");
            }
        }
        if (a.MaxDeleteRatio is < 0 or > 1)
        {
            e.Add(nameof(a.MaxDeleteRatio), "Wert zwischen 0 und 1 (1 = 100 %).");
        }
        if (a.DeleteGuardMinFiles is < 0)
        {
            e.Add(nameof(a.DeleteGuardMinFiles), "Muss mindestens 0 sein.");
        }

        var key = Patterns.PathKey(a.Path);
        foreach (var o in others.Where(o => o.Id != a.Id))
        {
            if (string.Equals(o.Name, a.Name, StringComparison.OrdinalIgnoreCase))
            {
                e.Add(nameof(a.Name), $"Den Namen hat schon der Bereich „{o.Name}“.");
            }
            if (!a.IsSubfolders && !o.IsSubfolders && a.Slug is { } slug &&
                string.Equals(o.Slug, slug, StringComparison.Ordinal))
            {
                e.Add(nameof(a.Slug), $"Den Ordnernamen hat schon der Bereich „{o.Name}“.");
            }
            var okey = Patterns.PathKey(o.Path);
            if (Patterns.IsSameOrInside(key, okey) || Patterns.IsSameOrInside(okey, key))
            {
                e.Add(nameof(a.Path), $"Der Ordner überschneidet sich mit dem Bereich „{o.Name}“ ({o.Path}).");
            }
        }
        return e;
    }

    private static void CheckName(Area a, Errors e)
    {
        if (string.IsNullOrWhiteSpace(a.Name))
        {
            e.Add(nameof(a.Name), "Name fehlt.");
            return;
        }
        var placeholders = PlaceholderPattern().Matches(a.Name).Select(m => m.Value).Distinct().ToList();
        if (placeholders.Any(p => p != Placeholder))
        {
            e.Add(nameof(a.Name), $"Nur der Platzhalter {Placeholder} ist erlaubt.");
        }
        if (a.IsSubfolders && !placeholders.Contains(Placeholder))
        {
            e.Add(nameof(a.Name), $"Im Modus „Unterordner“ muss der Name {Placeholder} enthalten.");
        }
        if (!a.IsSubfolders && placeholders.Count > 0)
        {
            e.Add(nameof(a.Name), $"{Placeholder} ist nur im Modus „Unterordner“ erlaubt.");
        }
    }

    private static void CheckSlug(Area a, Errors e)
    {
        var slug = a.Slug?.Trim();
        if (string.IsNullOrEmpty(slug))
        {
            if (!a.IsSubfolders)
            {
                e.Add(nameof(a.Slug), "Ordnername fehlt (Teil der Adresse, z. B. „vertrieb“).");
            }
            return;
        }
        if (a.IsSubfolders && !slug.Contains(Placeholder, StringComparison.Ordinal))
        {
            e.Add(nameof(a.Slug), $"Im Modus „Unterordner“ muss der Ordnername {Placeholder} enthalten (oder leer bleiben).");
            return;
        }
        if (!a.IsSubfolders && slug.Contains(Placeholder, StringComparison.Ordinal))
        {
            e.Add(nameof(a.Slug), $"{Placeholder} ist nur im Modus „Unterordner“ erlaubt.");
            return;
        }
        var probe = slug.Replace(Placeholder, "x", StringComparison.Ordinal);
        if (!SlugPattern.IsValid(probe))
        {
            e.Add(nameof(a.Slug), SlugPattern.Reserved.Contains(probe)
                ? $"„{slug}“ ist reserviert."
                : "Nur Kleinbuchstaben, Ziffern und „-“, höchstens 64 Zeichen, nicht mit „-“ am Anfang oder Ende.");
        }
    }

    private static void CheckPath(string path, Errors e)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            e.Add("Path", "Ordner fehlt.");
            return;
        }
        var unc = path.StartsWith(@"\\", StringComparison.Ordinal) || path.StartsWith("//", StringComparison.Ordinal);
        // "/…" wie in config.py zugelassen (Tests und Entwicklung unter Linux).
        if (!unc && !DrivePattern().IsMatch(path) && !path.StartsWith('/'))
        {
            e.Add("Path", @"Ordner muss ein UNC-Pfad (\\server\freigabe\ordner) oder ein Laufwerkspfad sein.");
            return;
        }
        var parts = path.Split(['\\', '/'], StringSplitOptions.RemoveEmptyEntries);
        if (unc && parts.Length < 2)
        {
            e.Add("Path", @"UNC-Pfad braucht Server und Freigabe (\\server\freigabe).");
        }
        if (parts.Any(p => p is "." or ".."))
        {
            e.Add("Path", "Pfad darf keine „.“- oder „..“-Bestandteile enthalten.");
        }
    }

    private static void CheckUnique(List<string> groups, string field, Errors e)
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var g in groups.Where(g => !seen.Add(g)))
        {
            e.Add(field, $"Gruppe „{g}“ ist doppelt eingetragen.");
        }
    }

    [GeneratedRegex(@"\{[^{}]*\}")]
    private static partial Regex PlaceholderPattern();

    [GeneratedRegex(@"^[A-Za-z]:\\")]
    private static partial Regex DrivePattern();
}
