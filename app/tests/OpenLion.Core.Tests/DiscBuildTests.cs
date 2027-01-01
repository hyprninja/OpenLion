using OpenLion.Core.Engine;
using OpenLion.Core.Reports;

namespace OpenLion.Core.Tests;

[Collection("state.json")]
public sealed class DiscBuildTests : IDisposable
{
    const string Start = """{"event": "start", "stages": [{"id": "check", "label": "Checking your factory disc", "weight": 2}, {"id": "pois", "label": "Adding points of interest", "weight": 50}]}""";
    readonly TempDir _t = new();
    public void Dispose() => _t.Dispose();

    static DiscBuildResult Read(int exitCode, params string[] lines)
    {
        var parser = new MapBuild.Parser();
        foreach (var line in lines)
            parser.Feed(line);
        return DiscBuild.Read(parser.Finish(exitCode));
    }

    [Fact]
    public void TheCommandLine()
    {
        var req = new DiscBuildRequest("au.osm.pbf", "factory.iso", "work", "new.iso");
        Assert.Equal(["-m", "openlion.make_disc", "au.osm.pbf", "factory.iso", "work", "new.iso", "--json"], DiscBuild.Arguments(req));
        Assert.Equal(["--json", "--addresses", "gnaf.zip", "--states", "TAS"], DiscBuild.Arguments(req with { Addresses = "gnaf.zip", States = "TAS" }).Skip(6));
    }

    [Fact]
    public void AFinishedDiscSaysWhatsOnIt()
    {
        var r = Read(0, Start, "== text", """{"event": "result", "ok": true, "bytes": 160481280, "sha256": "ab12", "name": "2004", "disc_id": 11175, "warning": null, "contents": {"roads": 2011306, "house_numbers": 10172140, "places": 119895}}""");
        Assert.Equal((true, 160481280L, "ab12", 2011306, 10172140, 119895), (r.Ok, r.Bytes, r.Sha256, r.Roads, r.HouseNumbers, r.Places));
    }

    [Fact]
    public void AFailureNamesTheStageAndSaysWhatToReport()
    {
        var r = Read(1, Start, """{"event": "stage", "stage": "pois"}""", """{"event": "result", "ok": false, "stage": "pois", "error": "The disk is full.", "error_type": "OSError", "reason": null, "detail": "28", "traceback": "line 1"}""");
        Assert.Equal((false, "The disk is full.", "Adding points of interest", "OSError: 28: line 1"), (r.Ok, r.Error, r.FailedStage, r.Reason));
        Assert.Empty(r.Log);
    }

    [Fact]
    public void ACrashIsAFailure()
    {
        var r = Read(137, Start, """{"event": "stage", "stage": "pois"}""", EngineRunner.StderrPrefix + "Killed");
        Assert.Equal((false, "Adding points of interest", "no result, exit code 137"), (r.Ok, r.FailedStage, r.Reason));
        Assert.Contains("Killed", r.Error);
    }

    [Fact]
    public void AnOkWithABadExitCodeIsAFailure() =>
        Assert.False(Read(3, Start, """{"event": "result", "ok": true, "bytes": 1, "sha256": "ab"}""").Ok);

    [Fact]
    public void ABuildIsOnlyGoodForItsOwnDiscDownloadsAndVersion()
    {
        var factory = new DiscCopyRecord("x", 11175, 2004, "factory", 1);
        var build = new DiscBuildRecord(_t.File("new.iso", "12345"), "factory", "au.osm.pbf", null, "new", 5, 1, 2, 3, DateTime.UtcNow, null, ErrorReport.AppVersion);
        Assert.True(build.Matches(factory, "au.osm.pbf"));
        Assert.False(build.Matches(null, "au.osm.pbf"));
        Assert.False(build.Matches(factory, null));
        Assert.False(build.Matches(factory with { Sha256 = "other" }, "au.osm.pbf"));
        Assert.False(build.Matches(factory, "au.osm.pbf|gnaf:x.zip"));
        Assert.False((build with { BuiltBy = "1.0" }).Matches(factory, "au.osm.pbf"));
        Assert.False((build with { Bytes = 6 }).Matches(factory, "au.osm.pbf"));
        File.Delete(build.Path);
        Assert.False(build.Matches(factory, "au.osm.pbf"));
    }

    /// <summary>What OpenLion 2.0 wrote still loads, and what's remembered about discs comes back.</summary>
    [Fact]
    public void DiscsAreRememberedBesideTheCards()
    {
        Directory.CreateDirectory(AppPaths.Root);
        try
        {
            File.WriteAllText(AppPaths.StateFile, """{"Factory": {"Label": "CD_7606", "VolumeSerial": 7, "CopyVerified": true}, "Countries": ["NZ"], "HouseNumbers": false, "WrittenVolumeSerials": [9]}""");
            var state = AppState.Load();
            Assert.Equal((7u, false, 9u), (state.Factory!.VolumeSerial, state.HouseNumbers, state.WrittenVolumeSerials[0]));
            Assert.Equal((null, null, null, null), (state.DiscCopy, state.DiscBuild, state.DiscHouseNumbers, state.UsableDiscCopy()));

            state.DiscCopy = new DiscCopyRecord(_t.File("21373.iso", "12345"), 21373, 2012, "ab", 5, "Careful.");
            state.DiscBuild = new DiscBuildRecord("p", "ab", "k", new DateOnly(2026, 12, 30), "cd", 9, 1, 2, 3, DateTime.UtcNow, null, "2.1");
            state.Save();
            var again = AppState.Load();
            Assert.Equal((state.DiscCopy, state.DiscBuild, 7u, false), (again.DiscCopy, again.DiscBuild, again.Factory!.VolumeSerial, again.HouseNumbers));
            Assert.Equal(state.DiscCopy, again.UsableDiscCopy());
            File.WriteAllText(state.DiscCopy.Path, "1234");
            Assert.Null(again.UsableDiscCopy());
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }
}
