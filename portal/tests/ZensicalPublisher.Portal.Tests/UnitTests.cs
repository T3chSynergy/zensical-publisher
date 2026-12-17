using ZensicalPublisher.Portal.Data;
using ZensicalPublisher.Portal.Services;

namespace ZensicalPublisher.Portal.Tests;

public sealed class UnitTests
{
    [Theory]
    [InlineData("_Archiv", "_archiv", true)]
    [InlineData("Anlage-?", "Anlage-B", true)]
    [InlineData("*.tmp", "x.TMP", true)]
    [InlineData("a.b", "aXb", false)]
    [InlineData("Vorlagen", "Vorlagen-alt", false)]
    public void Matches_like_fnmatch(string pattern, string text, bool expected) =>
        Assert.Equal(expected, Patterns.Matches(text, pattern));

    [Theory]
    [InlineData(@"\\FS01\Vertrieb\Handbuch\", @"\\fs01\vertrieb\handbuch")]
    [InlineData(@"//fs01/a//b", @"\\fs01\a\b")]
    [InlineData(@"C:\Daten\", @"c:\daten")]
    public void PathKey_matches_source_key(string path, string key) => Assert.Equal(key, Patterns.PathKey(path));

    [Fact]
    public void ParseList_splits_lines_and_commas_and_drops_duplicates() =>
        Assert.Equal(["*.pdf", "*.docx"], Patterns.ParseList("*.pdf\r\n *.docx ,*.PDF;\n"));

    [Fact]
    public void Groups_without_domain_get_default_domain()
    {
        Assert.Equal(@"FIRMA\Gruppe", Groups.Qualify("Gruppe", "FIRMA"));
        Assert.Equal(@"ANDERE\Gruppe", Groups.Qualify(@"ANDERE\Gruppe", "FIRMA"));
        Assert.Equal("Gruppe", Groups.Qualify("Gruppe", null));
    }

    [Theory]
    [InlineData("vertrieb", true)]
    [InlineData("technik-netz", true)]
    [InlineData("Vertrieb", false)]
    [InlineData("-a", false)]
    [InlineData("_vorschau", false)]
    [InlineData("assets", false)]
    [InlineData("../x", false)]
    public void Slugs_like_config_py(string slug, bool ok) => Assert.Equal(ok, SlugPattern.IsValid(slug));

    [Fact]
    public void Audit_details_are_readable()
    {
        var diff = AuditLabels.Describe(
            """{"edit_groups":{"alt":[],"neu":["FIRMA\\Wissen-Ger\u00E4te"]},"ignore":{"alt":null,"neu":["*.tmp","Alt"]}}""");
        Assert.Equal([("Bearbeiter", "keine → FIRMA\\Wissen-Geräte"), ("Ausschlussliste", "Vorgabe → *.tmp, Alt")], diff);

        var created = AuditLabels.Describe(
            """{"name":"Technik","mode":"subfolders","ignore":null,"exclude":[],"max_delete_ratio":0.3,"enabled":true}""");
        Assert.Equal([("Titel", "Technik"), ("Modus", "Unterordner"), ("Löschschutz", "30 %"), ("Eingeschaltet", "ja")], created);

        Assert.Empty(AuditLabels.Describe(null));
        Assert.Equal([("", "kein JSON")], AuditLabels.Describe("kein JSON"));
    }
}
