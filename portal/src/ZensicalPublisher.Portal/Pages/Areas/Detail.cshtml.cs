using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;
using Microsoft.Extensions.Options;
using ZensicalPublisher.Portal.Data;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Pages.Areas;

public sealed class DetailModel(
    PortalStore store,
    AccessService access,
    IReleaseStore releases,
    Scheduler scheduler,
    IOptions<PortalOptions> options,
    ILogger<DetailModel> log) : PageModel
{
    /// <summary>Eine Website des Bereichs mit ihren Versionen.</summary>
    public sealed record SiteInfo(string Slug, SiteRun? Last, IReadOnlyList<Release> Releases)
    {
        public Release? Live => Releases.FirstOrDefault(r => r.Live);
        public IEnumerable<Release> Archived => Releases.Where(r => !r.Live);
    }

    public Area Area { get; private set; } = new();
    public List<SiteInfo> Sites { get; private set; } = [];
    public List<SiteRun> History { get; private set; } = [];
    public List<Job> Jobs { get; private set; } = [];
    public List<Schedule> Schedules { get; private set; } = [];
    public List<AuditEntry> Audit { get; private set; } = [];
    public bool IsAdmin { get; private set; }

    private string UserName => AccessService.UserName(User);

    private IActionResult? Load(long id)
    {
        var area = store.GetArea(id);
        if (area is null)
        {
            return NotFound();
        }
        if (!access.CanEdit(User, area))
        {
            return Forbid();
        }
        Area = area;
        IsAdmin = access.IsAdmin(User);
        History = store.AreaHistory(id, 30);
        var slugs = store.AreaSlugs(id);
        if (!area.IsSubfolders && area.Slug is { } own && !slugs.Contains(own))
        {
            slugs.Insert(0, own);
        }
        Sites = slugs
            .Select(s => new SiteInfo(s, History.FirstOrDefault(h => h.Slug == s && h.Kind == JobKinds.Run), releases.List(s)))
            .ToList();
        Jobs = store.Jobs(id, 10);
        Schedules = store.SchedulesFor(id);
        Audit = store.AuditLog(id, 20);
        return null;
    }

    public IActionResult OnGet(long id) => Load(id) ?? Page();

    public IActionResult OnPostRun(long id) => Queue(id, JobKinds.Run, null, null,
        "Veröffentlichung angestoßen. Der Stand aktualisiert sich beim Neuladen der Seite.");

    public IActionResult OnPostPreview(long id, string? site) => Queue(id, JobKinds.Preview, site, null,
            "Vorschau angestoßen. Sie ist in ein bis zwei Minuten unter dem Link „Vorschau“ zu sehen.");

    public IActionResult OnPostRollback(long id, string site, string? release) => Queue(id, JobKinds.Rollback, site, release,
        "Zurückschalten angestoßen. Die gewählte Version bleibt online, bis sich die Quelle ändert.");

    private IActionResult Queue(long id, string kind, string? site, string? release, string done)
    {
        if (Load(id) is { } result)
        {
            return result;
        }
        if (!Area.Enabled)
        {
            TempData["Error"] = "Der Bereich ist ausgeschaltet.";
            return RedirectToPage(new { id });
        }
        var info = site is null ? null : Sites.FirstOrDefault(s => s.Slug == site);
        if (site is not null && info is null)
        {
            TempData["Error"] = $"Die Website „{site}“ gehört nicht zu diesem Bereich.";
            return RedirectToPage(new { id });
        }
        if (kind == JobKinds.Rollback)
        {
            var known = info?.Archived.Select(r => r.Id).ToList() ?? [];
            if (known.Count == 0 || (release is not null && !known.Contains(release)))
            {
                TempData["Error"] = "Für diese Website gibt es die gewählte frühere Version nicht.";
                return RedirectToPage(new { id });
            }
        }
        // Der Mindestabstand bremst Bearbeiter, Admins dürfen jederzeit neu starten.
        var minInterval = IsAdmin ? TimeSpan.Zero : TimeSpan.FromMinutes(options.Value.MinMinutesBetweenRuns);
        var refused = store.QueueJob(id, kind, site, release, UserName, minInterval);
        if (refused is not null)
        {
            TempData["Error"] = refused;
            return RedirectToPage(new { id });
        }
        log.LogInformation("{Kind} für {Area} ({Site}) angefordert von {User}", kind, Area.Name, site ?? "alle", UserName);
        scheduler.Wake();
        TempData["Message"] = done;
        return RedirectToPage(new { id });
    }

    /// <summary>Laufenden oder wartenden Auftrag dieses Bereichs abbrechen.</summary>
    public IActionResult OnPostCancel(long id, long jobId)
    {
        if (Load(id) is { } result)
        {
            return result;
        }
        var job = store.GetJob(jobId);
        if (job is null || job.AreaId != id)
        {
            return NotFound();
        }
        var refused = store.RequestCancel(jobId, UserName);
        if (refused is null)
        {
            log.LogInformation("Abbruch von Auftrag {Job} angefordert von {User}", jobId, UserName);
            scheduler.Wake();
            TempData["Message"] = job.Status == JobStatuses.Queued
                ? "Der wartende Auftrag wurde abgebrochen."
                : "Abbruch angefordert. Der Lauf endet vor der nächsten Website; die gerade gebaute wird noch fertig.";
        }
        else
        {
            TempData["Error"] = refused;
        }
        return RedirectToPage(new { id });
    }

    public string? SiteLink(string slug) => Address(slug);

    public string? PreviewLink(string slug) => Address($"_vorschau/{slug}");

    private string? Address(string path) =>
        string.IsNullOrWhiteSpace(options.Value.SiteUrl) ? null : $"{options.Value.SiteUrl.TrimEnd('/')}/{path}/";
}
