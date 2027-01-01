using OpenLion.Core.Drives;
using OpenLion.Core.Engine;

namespace OpenLion.Core.Tests;

public sealed class MapDiscsTests : IDisposable
{
    readonly TempDir _t = new();
    public void Dispose() => _t.Dispose();

    [Fact]
    public void AMapDiscSaysWhichItIs()
    {
        _t.File("BIBLIOGR", "CD-ID  21373\rDB-CA-REL  34\rBSW-CA-REL 11\r\n");
        _t.File("carindb", "map", new DateTime(2012, 6, 28));
        Assert.Equal(new MapDisc(_t.Path, 21373, 2012), MapDiscs.TryRead(_t.Path));
    }

    [Theory]
    [InlineData("BIBLIOGR", "CD-ID  21373\r")]         // no map
    [InlineData("carindb", "map")]                     // doesn't say what it is
    [InlineData("Track 1.wav", "la la")]
    public void AnyOtherDiscIsNothing(string file, string content)
    {
        _t.File(file, content);
        Assert.Null(MapDiscs.TryRead(_t.Path));
    }

    [Fact]
    public void AMapDiscThatDoesntSayItsNumberIsNothing()
    {
        _t.File("BIBLIOGR", "A book");
        _t.File("carindb", "map");
        Assert.Null(MapDiscs.TryRead(_t.Path));
    }

    [Fact]
    public void AnEmptyDriveIsNothing() => Assert.Null(MapDiscs.TryRead(_t.Sub("gone")));
}

public class DiscCheckTests
{
    [Fact]
    public void ReadsAKnownDisc()
    {
        var r = DiscCheck.Read(["some text", """{"event": "result", "ok": true, "name": "V19 (2012)", "disc_id": 21373, "map_release": 34, "software_release": 11, "year": 2012, "warning": null, "sha256": "bad1", "bytes": 304662528}"""], 0);
        Assert.Equal((true, 21373, 2012, "", "", false), (r.Ok, r.Number, r.Year, r.Warning, r.Error, r.WorthReporting));
    }

    [Fact]
    public void KeepsTheWarning() =>
        Assert.Equal("Careful.", DiscCheck.Read(["""{"event": "result", "ok": true, "disc_id": 1, "year": 2009, "warning": "Careful."}"""], 0).Warning);

    [Fact]
    public void ACrashIsWorthReporting()
    {
        var r = DiscCheck.Read([EngineRunner.StderrPrefix + "MemoryError", "{half a line"], 137);
        Assert.Equal((false, true), (r.Ok, r.WorthReporting));
        Assert.Contains("137", r.Error);
        Assert.Equal([EngineRunner.StderrPrefix + "MemoryError", "{half a line"], r.Log);
    }

    [Fact]
    public void OkWithABadExitCodeIsNotOk()
    {
        var r = DiscCheck.Read(["""{"event": "result", "ok": true, "disc_id": 1, "year": 2009, "warning": null}"""], 3);
        Assert.False(r.Ok);
        Assert.Contains("exit code 3", r.Error);
        Assert.True(r.WorthReporting);
    }
}
