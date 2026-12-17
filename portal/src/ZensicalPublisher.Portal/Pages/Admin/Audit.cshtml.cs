using Microsoft.AspNetCore.Mvc.RazorPages;
using ZensicalPublisher.Portal.Data;

namespace ZensicalPublisher.Portal.Pages.Admin;

public sealed class AuditModel(PortalStore store) : PageModel
{
    public List<AuditEntry> Entries { get; private set; } = [];

    public void OnGet() => Entries = store.AuditLog(null, 200);
}
