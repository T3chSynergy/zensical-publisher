using System.Security.Claims;
using System.Text.Encodings.Web;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using ZensicalPublisher.Portal;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Tests;

/// <summary>
/// Portal mit Test-Anmeldung (Kopfzeilen X-Test-User und X-Test-Groups) und einer
/// frischen portal.db aus src/zensical_publisher/portal_schema.sql.
/// </summary>
public sealed class PortalFactory : WebApplicationFactory<Program>
{
    public const string Admins = "FIRMA\\Wissen-Admins";

    public string Dir { get; } = Path.Combine(Path.GetTempPath(), "zensical-portal-tests", Guid.NewGuid().ToString("N"));
    public string Database => Path.Combine(Dir, "portal.db");
    public FakeLauncher Launcher { get; } = new();
    public ManualTime Time { get; } = new();
    public FakeReleases Releases { get; } = new();

    public PortalFactory()
    {
        Directory.CreateDirectory(Dir);
        using var conn = new SqliteConnection($"Data Source={Database}");
        conn.Open();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = File.ReadAllText(SchemaFile()) + $"\nPRAGMA user_version = {ZensicalPublisher.Portal.Data.PortalStore.SchemaVersion};";
        cmd.ExecuteNonQuery();
    }

    public static string SchemaFile()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "pyproject.toml")))
        {
            dir = dir.Parent;
        }
        return Path.Combine(dir?.FullName ?? throw new InvalidOperationException("Repository nicht gefunden"),
            "src", "zensical_publisher", "portal_schema.sql");
    }

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Testing");
        builder.ConfigureTestServices(services =>
        {
            services.Configure<PortalOptions>(o =>
            {
                o.Database = Database;
                o.AdminGroups = [Admins];
                o.DefaultDomain = "FIRMA";
                o.SiteUrl = "https://wissen.test";
                o.MinMinutesBetweenRuns = 10;
                o.SchedulerEnabled = false;
            });
            services.AddAuthentication(o =>
                {
                    o.DefaultScheme = TestAuth.SchemeName;
                    o.DefaultAuthenticateScheme = TestAuth.SchemeName;
                    o.DefaultChallengeScheme = TestAuth.SchemeName;
                })
                .AddScheme<AuthenticationSchemeOptions, TestAuth>(TestAuth.SchemeName, _ => { });
            services.RemoveAll<IPublisherLauncher>();
            services.AddSingleton<IPublisherLauncher>(Launcher);
            services.RemoveAll<TimeProvider>();
            services.AddSingleton<TimeProvider>(Time);
            services.RemoveAll<IReleaseStore>();
            services.AddSingleton<IReleaseStore>(Releases);
        });
    }

    public HttpClient ClientFor(string user, params string[] groups)
    {
        var client = CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false });
        client.DefaultRequestHeaders.Add("X-Test-User", user);
        client.DefaultRequestHeaders.Add("X-Test-Groups", string.Join(";", groups));
        return client;
    }

    protected override void Dispose(bool disposing)
    {
        base.Dispose(disposing);
        SqliteConnection.ClearAllPools();
        try { Directory.Delete(Dir, recursive: true); } catch (IOException) { }
    }
}

public sealed class TestAuth(IOptionsMonitor<AuthenticationSchemeOptions> o, ILoggerFactory l, UrlEncoder e)
    : AuthenticationHandler<AuthenticationSchemeOptions>(o, l, e)
{
    public const string SchemeName = "Test";

    protected override Task<AuthenticateResult> HandleAuthenticateAsync()
    {
        if (!Request.Headers.TryGetValue("X-Test-User", out var user))
        {
            return Task.FromResult(AuthenticateResult.NoResult());
        }
        var claims = new List<Claim> { new(ClaimTypes.Name, user.ToString()) };
        foreach (var g in Request.Headers["X-Test-Groups"].ToString().Split(';', StringSplitOptions.RemoveEmptyEntries))
        {
            claims.Add(new Claim(ClaimTypes.Role, g));
        }
        var identity = new ClaimsIdentity(claims, SchemeName);
        return Task.FromResult(AuthenticateResult.Success(new AuthenticationTicket(new ClaimsPrincipal(identity), SchemeName)));
    }
}

public sealed class FakeLauncher : IPublisherLauncher
{
    private int _nextPid = 4000;

    public int Starts { get; private set; }
    public bool Fail { get; set; }

    /// <summary>Prozesse, die "laufen".</summary>
    public HashSet<int> Alive { get; } = [];
    public List<int> Killed { get; } = [];

    /// <summary>Lässt sich ein Prozess beenden?</summary>
    public bool KillWorks { get; set; } = true;

    public LaunchResult Start()
    {
        Starts++;
        if (Fail)
        {
            return new LaunchResult(false, 0, "Zugriff verweigert");
        }
        var pid = _nextPid++;
        Alive.Add(pid);
        return new LaunchResult(true, pid, $"Prozess {pid}");
    }

    public bool IsAlive(int pid) => Alive.Contains(pid);

    /// <summary>Was der zuletzt gestartete Prozess ausgegeben hat.</summary>
    public string? Output { get; set; }

    public string? LastOutput() => Output;

    public bool Kill(int pid)
    {
        if (!KillWorks || !Alive.Remove(pid))
        {
            return false;
        }
        Killed.Add(pid);
        return true;
    }
}

/// <summary>Uhr zum Vorstellen; Ortszeit = UTC.</summary>
public sealed class ManualTime : TimeProvider
{
    public DateTimeOffset Now { get; set; } = DateTimeOffset.UtcNow;

    public override DateTimeOffset GetUtcNow() => Now;

    public override TimeZoneInfo LocalTimeZone => TimeZoneInfo.Utc;

    public void Advance(TimeSpan by) => Now += by;
}

/// <summary>Versionen je slug, wie sie im Ordner der Wissens-Site lägen.</summary>
public sealed class FakeReleases : IReleaseStore
{
    public Dictionary<string, List<Release>> Items { get; } = [];

    public IReadOnlyList<Release> List(string slug) => Items.GetValueOrDefault(slug) ?? [];
}

public static partial class Forms
{
    public static async Task<string> TokenAsync(HttpClient client, string url)
    {
        var html = await client.GetStringAsync(url);
        var m = TokenPattern().Match(html);
        Assert.True(m.Success, $"Kein Antiforgery-Token auf {url}");
        return m.Groups[1].Value;
    }

    public static async Task<HttpResponseMessage> PostAsync(
        HttpClient client, string pageUrl, string postUrl, IEnumerable<KeyValuePair<string, string>> fields)
    {
        var token = await TokenAsync(client, pageUrl);
        var all = fields.Append(new("__RequestVerificationToken", token));
        return await client.PostAsync(postUrl, new FormUrlEncodedContent(all));
    }

    [GeneratedRegex("name=\"__RequestVerificationToken\" type=\"hidden\" value=\"([^\"]+)\"")]
    private static partial Regex TokenPattern();
}
