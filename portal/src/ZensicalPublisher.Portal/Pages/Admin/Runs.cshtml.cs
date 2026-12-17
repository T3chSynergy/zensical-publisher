using Microsoft.AspNetCore.Mvc.RazorPages;
using ZensicalPublisher.Portal.Data;

namespace ZensicalPublisher.Portal.Pages.Admin;

public sealed class RunsModel(PortalStore store) : PageModel
{
    public List<Run> Runs { get; private set; } = [];

    public void OnGet() => Runs = store.Runs(100);
}
