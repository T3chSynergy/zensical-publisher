using System.Net;
using Microsoft.Extensions.DependencyInjection;
using ZensicalPublisher.Portal.Data;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Tests;

public sealed class PortalTests : IDisposable
{
    private const string Editors = "FIRMA\\Wissen-Technik-Bearbeiten";
    private readonly PortalFactory _factory = new();
    private readonly string _share;

    public PortalTests()
    {
        _share = Path.Combine(_factory.Dir, "share", "Technik");
        Directory.CreateDirectory(_share);
    }

    public void Dispose() => _factory.Dispose();

    private PortalStore Store => _factory.Services.GetRequiredService<PortalStore>();

    private long CreateArea(bool enabled = true, string mode = AreaModes.Subfolders) => Store.CreateArea(new Area
    {
        Name = mode == AreaModes.Subfolders ? "Technik – {subfolder}" : "Technik",
        Path = _share,
        Mode = mode,
        Slug = mode == AreaModes.Subfolders ? "technik-{subfolder}" : "technik",
        ReadGroups = ["FIRMA\\Wissen-Technik-Lesen"],
        EditGroups = [Editors],
        Exclude = ["_Archiv"],
        Enabled = enabled,
    }, "test");

    private void Sql(string sql, params (string Name, object Value)[] args)
    {
        using var conn = Store.Open();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = sql;
        foreach (var (name, value) in args)
        {
            cmd.Parameters.AddWithValue(name, value);
        }
        cmd.ExecuteNonQuery();
    }

    /// <summary>Lauf mit einer Website, wie ihn der Publisher in den Verlauf schreibt.</summary>
    private void AddRun(long areaId, string slug, string status = "veröffentlicht", string kind = "run", int runId = 7) =>
        Sql("""
            INSERT INTO runs (id, kind, started_at, finished_at, trigger, exit_code, summary)
                VALUES ($run, $kind, '2026-12-06T02:00:00+00:00', '2026-12-06T02:05:00+00:00', 'scheduled', 1, 'Lauf mit Warnungen XYZ');
            INSERT INTO run_sites (run_id, slug, name, area_id, status, message, warnings, added, changed, removed)
                VALUES ($run, $slug, 'Technik – Netz', $id, $status, 'Version 2026-12-06_020000', '["index.md: Link tot"]', 3, 1, 0);
            """, ("$run", runId), ("$kind", kind), ("$slug", slug), ("$id", areaId), ("$status", status));

    private HttpClient Admin() => _factory.ClientFor("FIRMA\\admin", PortalFactory.Admins);

    private HttpClient Editor() => _factory.ClientFor("FIRMA\\pflege", Editors);

    private HttpClient Stranger() => _factory.ClientFor("FIRMA\\fremd", "FIRMA\\Domänen-Benutzer");

    [Fact]
    public async Task Without_login_the_portal_asks_for_authentication()
    {
        var client = _factory.CreateClient();
        var res = await client.GetAsync("/");
        Assert.Equal(HttpStatusCode.Unauthorized, res.StatusCode);
    }

    [Fact]
    public async Task Editor_sees_only_own_areas()
    {
        var id = CreateArea();
        var html = await Editor().GetStringAsync("/");
        Assert.Contains("Technik – {subfolder}", html);
        Assert.DoesNotContain("Neuer Bereich", html);

        var other = await Stranger().GetStringAsync("/");
        Assert.DoesNotContain("Technik – {subfolder}", other);
        Assert.Equal(HttpStatusCode.Forbidden, (await Stranger().GetAsync($"/bereich/{id}")).StatusCode);
    }

    [Fact]
    public async Task Publish_now_queues_job_and_respects_interval()
    {
        var id = CreateArea();
        var client = Editor();
        var res = await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        var job = Assert.Single(Store.Jobs(id, 10));
        Assert.Equal(("run", "queued", "manual", "FIRMA\\pflege"), (job.Kind, job.Status, job.Trigger, job.RequestedBy));

        // Zweiter Klick, während der Auftrag noch wartet
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Single(Store.Jobs(id, 10));
        Assert.Contains("bereits ein Auftrag", await client.GetStringAsync($"/bereich/{id}"));

        // Auftrag fertig, aber Mindestabstand noch nicht erreicht
        Sql("UPDATE jobs SET status = 'done'");
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Single(Store.Jobs(id, 10));
        Assert.Contains("noch keine 10 Minuten", await client.GetStringAsync($"/bereich/{id}"));

        // Eine Vorschau ist eine andere Art Auftrag und hat ihren eigenen Abstand
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Preview", []);
        Assert.Equal("preview", Store.Jobs(id, 10)[0].Kind);
    }

    [Fact]
    public async Task Admin_can_run_again_without_waiting()
    {
        var id = CreateArea();
        var client = Admin();
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Single(Store.Jobs(id, 10));
        Sql("UPDATE jobs SET status = 'done'");
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Equal(2, Store.Jobs(id, 10).Count);
    }

    [Fact]
    public async Task Disabled_area_is_not_published()
    {
        var id = CreateArea(enabled: false);
        await Forms.PostAsync(Editor(), $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        Assert.Empty(Store.Jobs(id, 10));
    }

    [Fact]
    public async Task Sites_show_links_versions_and_history()
    {
        var id = CreateArea();
        AddRun(id, "technik-netz");
        _factory.Releases.Items["technik-netz"] =
        [
            new("2026-12-06_020000", "2026-12-06T02:05:00", true),
            new("2026-12-01_020000", "2026-12-01T02:05:00", false),
        ];
        var html = await Editor().GetStringAsync($"/bereich/{id}");
        Assert.Contains("https://wissen.test/technik-netz/", html);
        Assert.Contains("https://wissen.test/_vorschau/technik-netz/", html);
        Assert.Contains("<option value=\"2026-12-01_020000\">", html);
        Assert.Contains("index.md: Link tot", html);
        Assert.Contains("+3 ~1 −0", html);

        var run = await Admin().GetStringAsync("/admin/verlauf/7");
        Assert.Contains("Lauf mit Warnungen XYZ", run);
        Assert.Contains("technik-netz", run);
        Assert.Equal(HttpStatusCode.Forbidden, (await Editor().GetAsync("/admin/verlauf/7")).StatusCode);
    }

    [Fact]
    public async Task Rollback_only_to_known_versions_of_own_sites()
    {
        var id = CreateArea();
        AddRun(id, "technik-netz");
        _factory.Releases.Items["technik-netz"] =
        [
            new("2026-12-06_020000", null, true),
            new("2026-12-01_020000", null, false),
        ];
        var client = Editor();
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Rollback&site=technik-netz",
            [new("release", "2026-11-01_000000")]);
        Assert.Empty(Store.Jobs(id, 10));
        await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Rollback&site=fremd",
            [new("release", "2026-12-01_020000")]);
        Assert.Empty(Store.Jobs(id, 10));

        var res = await Forms.PostAsync(client, $"/bereich/{id}", $"/bereich/{id}?handler=Rollback&site=technik-netz",
            [new("release", "2026-12-01_020000")]);
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        var job = Assert.Single(Store.Jobs(id, 10));
        Assert.Equal(("rollback", "technik-netz", "2026-12-01_020000"), (job.Kind, job.Site, job.Release));
        Assert.Contains(Store.AuditLog(id, 10), e => e.Action == "job.request" && e.Details!.Contains("2026-12-01_020000"));
    }

    [Fact]
    public async Task Preview_of_a_single_site()
    {
        var id = CreateArea();
        AddRun(id, "technik-netz");
        await Forms.PostAsync(Editor(), $"/bereich/{id}", $"/bereich/{id}?handler=Preview&site=technik-netz", []);
        var job = Assert.Single(Store.Jobs(id, 10));
        Assert.Equal(("preview", "technik-netz"), (job.Kind, job.Site));
    }

    [Fact]
    public async Task Cancel_waiting_job()
    {
        var id = CreateArea();
        await Forms.PostAsync(Editor(), $"/bereich/{id}", $"/bereich/{id}?handler=Run", []);
        var job = Assert.Single(Store.Jobs(id, 10));
        await Forms.PostAsync(Editor(), $"/bereich/{id}", $"/bereich/{id}?handler=Cancel&jobId={job.Id}", []);
        Assert.Equal("cancelled", Store.GetJob(job.Id)!.Status);
    }

    [Fact]
    public async Task Pages_have_a_favicon()
    {
        var client = Editor();
        Assert.Contains("favicon.svg", await client.GetStringAsync("/"));
        var res = await client.GetAsync("/favicon.svg");
        Assert.Equal(HttpStatusCode.OK, res.StatusCode);
    }

    [Fact]
    public async Task Admin_pages_are_for_admins_only()
    {
        foreach (var url in new[] { "/admin/bereich", "/admin/verlauf", "/admin/protokoll", "/admin/zeitplaene", "/admin/zeitplan" })
        {
            Assert.Equal(HttpStatusCode.Forbidden, (await Editor().GetAsync(url)).StatusCode);
        }
        Assert.Equal(HttpStatusCode.OK, (await Admin().GetAsync("/admin/bereich")).StatusCode);
    }

    private static KeyValuePair<string, string>[] AreaForm(string path, params (string Key, string Value)[] overrides)
    {
        var fields = new Dictionary<string, string>
        {
            ["Form.Name"] = "Vertrieb",
            ["Form.Path"] = path,
            ["Form.Mode"] = "folder",
            ["Form.Slug"] = "vertrieb",
            ["Form.ReadGroups"] = "FIRMA\\Wissen-Vertrieb-Lesen",
            ["Form.EditGroups"] = "Wissen-Vertrieb-Bearbeiten",
            ["Form.UseDefaultIgnore"] = "true",
            ["Form.Strict"] = "",
            ["Form.Enabled"] = "true",
            ["Form.MaxDeleteRatio"] = "40 %",
        };
        foreach (var (k, v) in overrides)
        {
            fields[k] = v;
        }
        return fields.ToArray();
    }

    [Fact]
    public async Task Admin_creates_and_updates_area()
    {
        var path = Path.Combine(_factory.Dir, "share", "Vertrieb");
        var res = await Forms.PostAsync(Admin(), "/admin/bereich", "/admin/bereich", AreaForm(path, ("Form.Strict", "true")));
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        var a = Assert.Single(Store.ListAreas());
        Assert.Equal(("Vertrieb", "vertrieb", true, 0.4), (a.Name, a.Slug, a.Strict, a.MaxDeleteRatio));
        Assert.Equal(["Wissen-Vertrieb-Bearbeiten"], a.EditGroups);

        res = await Forms.PostAsync(Admin(), $"/admin/bereich/{a.Id}", $"/admin/bereich/{a.Id}",
            AreaForm(path, ("Form.Name", "Vertrieb – Handbuch"), ("Form.ReadGroups", "")));
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        a = Store.GetArea(a.Id)!;
        Assert.Equal("Vertrieb – Handbuch", a.Name);
        Assert.Empty(a.ReadGroups);
        Assert.Null(a.Strict);
        Assert.Contains(Store.AuditLog(a.Id, 10), e => e.Action == "area.update" && e.Details!.Contains("read_groups"));
        Assert.Contains("alle angemeldeten Benutzer", await Admin().GetStringAsync($"/bereich/{a.Id}"));
    }

    [Fact]
    public async Task Empty_name_and_path_show_errors_at_the_top()
    {
        var res = await Forms.PostAsync(Admin(), "/admin/bereich", "/admin/bereich",
            AreaForm("", ("Form.Name", ""), ("Form.MaxDeleteRatio", "viel")));
        Assert.Equal(HttpStatusCode.OK, res.StatusCode);
        var html = await res.Content.ReadAsStringAsync();
        Assert.Contains("Nicht gespeichert.", html);
        Assert.Contains("<a href=\"#Form_Name\">Titel</a>: Name fehlt.", html);
        Assert.Contains("<a href=\"#Form_MaxDeleteRatio\">Löschschutz</a>", html);
        Assert.Empty(Store.ListAreas());
    }

    [Fact]
    public async Task Changing_slug_or_mode_asks_for_confirmation()
    {
        var path = Path.Combine(_factory.Dir, "share", "Vertrieb");
        await Forms.PostAsync(Admin(), "/admin/bereich", "/admin/bereich", AreaForm(path));
        var a = Assert.Single(Store.ListAreas());

        var form = AreaForm(path, ("Form.Slug", "verkauf"));
        var res = await Forms.PostAsync(Admin(), $"/admin/bereich/{a.Id}", $"/admin/bereich/{a.Id}", form);
        var html = await res.Content.ReadAsStringAsync();
        Assert.Contains("bitte bestätigen", html);
        Assert.Contains("neuen Adresse", html);
        Assert.Equal("vertrieb", Store.GetArea(a.Id)!.Slug);

        res = await Forms.PostAsync(Admin(), $"/admin/bereich/{a.Id}", $"/admin/bereich/{a.Id}",
            [.. form, new("Form.ConfirmMove", "true")]);
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        Assert.Equal("verkauf", Store.GetArea(a.Id)!.Slug);

        // Andere Änderungen brauchen keine Bestätigung
        res = await Forms.PostAsync(Admin(), $"/admin/bereich/{a.Id}", $"/admin/bereich/{a.Id}",
            AreaForm(path, ("Form.Slug", "verkauf"), ("Form.Description", "neu")));
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
    }

    [Fact]
    public async Task Admin_form_validates_like_the_publisher()
    {
        CreateArea();
        var res = await Forms.PostAsync(Admin(), "/admin/bereich", "/admin/bereich",
            AreaForm(Path.Combine(_share, "Netz")));
        Assert.Contains("überschneidet sich", await res.Content.ReadAsStringAsync());
        Assert.Single(Store.ListAreas());
    }

    [Theory]
    [InlineData("Form.Mode", "subfolders", "muss der Name {subfolder} enthalten")]
    [InlineData("Form.Path", "relativ\\pfad", "UNC-Pfad")]
    [InlineData("Form.Slug", "", "Ordnername fehlt")]
    [InlineData("Form.Slug", "Vertrieb", "Nur Kleinbuchstaben")]
    [InlineData("Form.Slug", "_vorschau", "reserviert")]
    [InlineData("Form.ReadGroups", "FIRMA\\A<B", ", < > \" und & nicht enthalten")]
    public async Task Admin_form_rejects(string field, string value, string message)
    {
        var path = Path.Combine(_factory.Dir, "share", "X");
        var res = await Forms.PostAsync(Admin(), "/admin/bereich", "/admin/bereich", AreaForm(path, (field, value)));
        var html = await res.Content.ReadAsStringAsync();
        Assert.True(html.Contains(System.Net.WebUtility.HtmlEncode(message), StringComparison.Ordinal), html[..Math.Min(html.Length, 3000)]);
        Assert.Empty(Store.ListAreas());
    }

    [Fact]
    public async Task Admin_deletes_area_and_history_stays()
    {
        var id = CreateArea();
        AddRun(id, "technik-netz");
        var res = await Forms.PostAsync(Admin(), $"/admin/bereich/{id}", $"/admin/bereich/{id}?handler=Delete", []);
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        Assert.Empty(Store.ListAreas());
        Assert.Contains(Store.AuditLog(null, 10), e => e.Action == "area.delete");
        Assert.Single(Store.RunSites(7));
    }

    [Fact]
    public async Task Run_all_and_schedules_page()
    {
        var res = await Forms.PostAsync(Admin(), "/admin/zeitplaene", "/admin/zeitplaene?handler=RunAll", []);
        Assert.Equal(HttpStatusCode.Redirect, res.StatusCode);
        var job = Assert.Single(Store.RecentJobs(10));
        Assert.True(job.IsFullRun);
        Assert.Contains("alle Websites", await Admin().GetStringAsync("/admin/zeitplaene"));
    }

    [Fact]
    public async Task Wrong_schema_version_shows_clear_error()
    {
        using (var conn = new Microsoft.Data.Sqlite.SqliteConnection($"Data Source={_factory.Database}"))
        {
            conn.Open();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "PRAGMA user_version = 99";
            cmd.ExecuteNonQuery();
        }
        var res = await Admin().GetAsync("/");
        Assert.Equal(HttpStatusCode.ServiceUnavailable, res.StatusCode);
        Assert.Contains("Schema-Version 99", await res.Content.ReadAsStringAsync());
    }

    [Fact]
    public void Release_store_reads_marker_and_archive()
    {
        var root = Path.Combine(_factory.Dir, "web");
        Directory.CreateDirectory(Path.Combine(root, "vertrieb"));
        File.WriteAllText(Path.Combine(root, "vertrieb", ReleaseStore.Marker),
            """{"release": "2026-12-06_020000", "published": "2026-12-06T02:05:00"}""");
        Directory.CreateDirectory(Path.Combine(root, "_releases", "vertrieb", "2026-12-01_020000"));
        Directory.CreateDirectory(Path.Combine(root, "_releases", "vertrieb", "2026-12-05_020000"));
        Directory.CreateDirectory(Path.Combine(root, "_releases", "vertrieb", "2026-12-07_020000.neu"));
        var store = new ReleaseStore(
            Microsoft.Extensions.Options.Options.Create(new PortalOptions { PublishRoot = root }),
            Microsoft.Extensions.Logging.Abstractions.NullLogger<ReleaseStore>.Instance);
        var list = store.List("vertrieb");
        Assert.Equal(["2026-12-06_020000", "2026-12-05_020000", "2026-12-01_020000"], list.Select(r => r.Id));
        Assert.True(list[0].Live);
        Assert.Equal("06.12.2026 02:05", ReleaseStore.FormatPublished(list[0].Published));
        Assert.Empty(store.List("../vertrieb"));
    }
}
