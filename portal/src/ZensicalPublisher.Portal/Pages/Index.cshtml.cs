using Microsoft.AspNetCore.Mvc.RazorPages;
using ZensicalPublisher.Portal.Data;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Pages;

public sealed class IndexModel(PortalStore store, AccessService access) : PageModel
{
    public sealed record Row(Area Area, SiteRun? LastRun, Job? LastJob);

    public List<Row> Rows { get; private set; } = [];
    public bool IsAdmin { get; private set; }

    public void OnGet()
    {
        IsAdmin = access.IsAdmin(User);
        Rows = store.ListAreas()
            .Where(a => access.CanEdit(User, a))
            .Select(a => new Row(
                a,
                store.AreaHistory(a.Id, 10).FirstOrDefault(h => h.Kind == JobKinds.Run),
                store.Jobs(a.Id, 1).FirstOrDefault()))
            .ToList();
    }
}
