using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;
using ZensicalPublisher.Portal.Data;

namespace ZensicalPublisher.Portal.Pages.Admin;

public sealed class RunModel(PortalStore store) : PageModel
{
    public Run? Run { get; private set; }
    public List<SiteRun> Sites { get; private set; } = [];

    public IActionResult OnGet(long id)
    {
        Run = store.GetRun(id);
        if (Run is null)
        {
            return NotFound();
        }
        Sites = store.RunSites(id);
        return Page();
    }
}
