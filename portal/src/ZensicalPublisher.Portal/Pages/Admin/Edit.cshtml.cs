using System.Globalization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;
using ZensicalPublisher.Portal.Data;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Pages.Admin;

/// <summary>Bereich anlegen oder ändern (nur Admins, siehe Program.cs).</summary>
public sealed class EditModel(PortalStore store, AreaValidator validator) : PageModel
{
    public sealed class Input
    {
        public string Name { get; set; } = "";
        public string Path { get; set; } = "";
        public string Mode { get; set; } = AreaModes.Folder;
        public string? Slug { get; set; }
        public string? Description { get; set; }
        public string? ReadGroups { get; set; }
        public string? EditGroups { get; set; }
        public string? Exclude { get; set; }
        public bool UseDefaultIgnore { get; set; } = true;
        public string? Ignore { get; set; }

        /// <summary>"" = Vorgabe, "true" oder "false".</summary>
        public string? Strict { get; set; }
        public string? MaxDeleteRatio { get; set; }
        public int? DeleteGuardMinFiles { get; set; }
        public bool Enabled { get; set; } = true;
        public bool ConfirmMove { get; set; }
    }

    [BindProperty]
    public Input Form { get; set; } = new();

    public long? Id { get; private set; }
    public AreaValidator.Errors Errors { get; private set; } = new();
    public string? MoveWarning { get; private set; }

    public IActionResult OnGet(long? id)
    {
        Id = id;
        if (id is null)
        {
            return Page();
        }
        var a = store.GetArea(id.Value);
        if (a is null)
        {
            return NotFound();
        }
        Form = new Input
        {
            Name = a.Name,
            Path = a.Path,
            Mode = a.Mode,
            Slug = a.Slug,
            Description = a.Description,
            ReadGroups = Patterns.FormatList(a.ReadGroups),
            EditGroups = Patterns.FormatList(a.EditGroups),
            Exclude = Patterns.FormatList(a.Exclude),
            UseDefaultIgnore = a.Ignore is null,
            Ignore = Patterns.FormatList(a.Ignore),
            Strict = a.Strict switch { true => "true", false => "false", null => "" },
            MaxDeleteRatio = a.MaxDeleteRatio?.ToString(CultureInfo.InvariantCulture),
            DeleteGuardMinFiles = a.DeleteGuardMinFiles,
            Enabled = a.Enabled,
        };
        return Page();
    }

    public IActionResult OnPost(long? id)
    {
        Id = id;
        Area? existing = null;
        if (id is not null)
        {
            existing = store.GetArea(id.Value);
            if (existing is null)
            {
                return NotFound();
            }
        }
        var area = ToArea(existing);
        foreach (var (field, list) in validator.ValidateArea(area, store.ListAreas()))
        {
            foreach (var msg in list)
            {
                Errors.Add(field, msg);
            }
        }
        if (Errors.Count > 0)
        {
            return Page();
        }
        if (existing is not null && !Form.ConfirmMove && AddressChanges(existing, area) is { } warning)
        {
            MoveWarning = warning;
            return Page();
        }
        var user = AccessService.UserName(User);
        if (existing is null)
        {
            id = store.CreateArea(area, user);
            TempData["Message"] = $"Bereich „{area.Name}“ angelegt. Er wird ab dem nächsten Lauf veröffentlicht.";
        }
        else
        {
            store.UpdateArea(area, user);
            TempData["Message"] = $"Bereich „{area.Name}“ gespeichert. Die Änderungen gelten ab dem nächsten Lauf.";
        }
        return RedirectToPage("/Areas/Detail", new { id });
    }

    public IActionResult OnPostDelete(long id)
    {
        var a = store.GetArea(id);
        if (a is null)
        {
            return NotFound();
        }
        store.DeleteArea(id, AccessService.UserName(User));
        TempData["Message"] = $"Bereich „{a.Name}“ gelöscht. Seine Websites bleiben online, bis ein Admin sie auf dem Webserver entfernt.";
        return RedirectToPage("/Index");
    }

    /// <summary>Neuer Ordnername oder Modus: Die Website zieht an eine neue Adresse um.</summary>
    private static string? AddressChanges(Area old, Area changed)
    {
        if (old.Mode == changed.Mode && string.Equals(old.Slug?.Trim(), changed.Slug?.Trim(), StringComparison.Ordinal))
        {
            return null;
        }
        return "Ordnername oder Modus ändern sich. Die Website erscheint dann unter einer neuen Adresse; "
            + "Links und Lesezeichen auf die bisherige Adresse funktionieren nicht mehr. Die bisherige Website "
            + "bleibt online, bis ein Admin sie auf dem Webserver entfernt.";
    }

    private Area ToArea(Area? existing)
    {
        var f = Form;
        var a = new Area
        {
            Id = existing?.Id ?? 0,
            Name = (f.Name ?? "").Trim(), // leeres Feld kommt als null an
            Path = (f.Path ?? "").Trim(),
            Mode = f.Mode ?? AreaModes.Folder,
            Slug = string.IsNullOrWhiteSpace(f.Slug) ? null : f.Slug.Trim(),
            Description = f.Description,
            ReadGroups = Patterns.ParseList(f.ReadGroups),
            EditGroups = Patterns.ParseList(f.EditGroups),
            Exclude = Patterns.ParseList(f.Exclude),
            Ignore = f.UseDefaultIgnore ? null : Patterns.ParseList(f.Ignore),
            Strict = f.Strict switch { "true" => true, "false" => false, _ => null },
            DeleteGuardMinFiles = f.DeleteGuardMinFiles,
            Enabled = f.Enabled,
        };
        if (!string.IsNullOrWhiteSpace(f.MaxDeleteRatio))
        {
            var text = f.MaxDeleteRatio.Trim().TrimEnd('%').Trim().Replace(',', '.');
            if (double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var ratio))
            {
                a.MaxDeleteRatio = f.MaxDeleteRatio.Contains('%') || ratio > 1 ? ratio / 100 : ratio;
            }
            else
            {
                Errors.Add(nameof(Input.MaxDeleteRatio), "Zahl zwischen 0 und 1 oder Prozent (z. B. 30 %).");
            }
        }
        if (!a.IsSubfolders && existing is { IsSubfolders: true })
        {
            a.Exclude = []; // gehört zum bisherigen Modus
            f.Exclude = null;
        }
        return a;
    }

    public IEnumerable<string> ErrorsFor(string field) => Errors.GetValueOrDefault(field) ?? [];
}
