using OpenLion.Core.Cards;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Osm;
using OpenLion.Core.Reports;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>The experimental MY13 map program repair: offered only for a card with the faulty files, off
/// unless the user turns it on, and a build with it is never mistaken for one without.</summary>
[Collection("state.json")]
public sealed class MapProgramRepairTests : IDisposable
{
    const uint FactorySerial = 0xFAC7_0013;
    static readonly ManifestEntry V8 = new("navigation/DB_AUNZ/DBAL/V008_006/DBAL_DLL.DLL", 601088, new DateTime(2012, 8, 14),
        "e56632d3a525679ef62ae09b9d663ddfac7bdce6e88028b0294f702e210b0869");
    static readonly ManifestEntry V9 = new("navigation/DB_AUNZ/DBAL/V009_003/DBAL_DLL.DLL", 600064, new DateTime(2012, 8, 14),
        "ac90ad34a7905bdabb81919ef07323cb30c0a5ade6f72ef9f85eb2fc0f6da4ad");
    static readonly OsmExtract Extract =
        new("C:/osm/australia-261104.osm.pbf", "australia-261104.osm.pbf", null, 1, null, DateTime.UtcNow, "test");
    readonly TempDir _t = new();

    public MapProgramRepairTests()
    {
        Directory.CreateDirectory(AppPaths.Root);
        File.Delete(AppPaths.StateFile);
        Directory.CreateDirectory(_t.Sub("copy", "navigation"));
        Directory.CreateDirectory(_t.Sub("copy", "card_root"));
        Directory.CreateDirectory(_t.Sub("build"));
    }

    public void Dispose()
    {
        File.Delete(AppPaths.StateFile);
        _t.Dispose();
    }

    (BuildMapsStep Step, Session Session) Enter(params ManifestEntry[] card)
    {
        FileManifest.Write(_t.Sub("copy", "manifest.tsv"), card);
        var session = new Session(() => []) { Osm = [Extract] };
        session.State.FactoryCopyPath = _t.Sub("copy");
        session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactorySerial, CopyVerified = true };
        session.UseSavedFactoryCopy();
        var step = new BuildMapsStep(session);
        step.OnEnter();
        return (step, session);
    }

    [Fact]
    public void FitsOnlyACardWithBothFaultyFiles()
    {
        Assert.True(MapProgramRepair.Fits([V8, V9]));
        Assert.False(MapProgramRepair.Fits([]));
        Assert.False(MapProgramRepair.Fits([V8]));
        Assert.False(MapProgramRepair.Fits([V8, V9 with { Sha256 = new string('0', 64) }]));
        Assert.False(MapProgramRepair.Fits([V8, V9 with { Path = "navigation/other/dbal_dll.dll" }]));
    }

    [Fact]
    public void OfferedOnAMy13CardAndOffUntilChosen()
    {
        var (step, session) = Enter(V8, V9);
        Assert.True(step.OffersRepair);
        Assert.False(step.WantsRepair);
        Assert.False(session.RepairMapProgram);
        Assert.Contains(new SummaryRow("Map Program Repair", "Off"), step.Summary);
    }

    [Fact]
    public void NotOfferedOnOtherCardsEvenIfChosenBefore()
    {
        var (step, session) = Enter(V8, V9);
        step.WantsRepair = true;
        Assert.True(session.RepairMapProgram);

        (step, session) = Enter(V8 with { Path = "navigation/db_aunz/dbal/V008_004/dbal_dll.dll" });
        session.State.RepairMapProgram = true;
        step.OnEnter();
        Assert.False(step.OffersRepair);
        Assert.False(session.RepairMapProgram);
        Assert.DoesNotContain(step.Summary, r => r.Label == "Map Program Repair");
        Assert.DoesNotContain("map-program-repair", session.BuildKey());
    }

    [Fact]
    public void ADamagedFileListOffersNothing()
    {
        var (step, _) = Enter(V8, V9);
        File.WriteAllText(_t.Sub("copy", "manifest.tsv"), "path\tsize\tmtime\tsha256\nx\tnot a size\tnever\t" + new string('0', 64) + "\n");
        step.OnEnter();
        Assert.False(step.OffersRepair);
        File.Delete(_t.Sub("copy", "manifest.tsv"));
        step.OnEnter();
        Assert.False(step.OffersRepair);
    }

    [Fact]
    public void ChoosingItIsRememberedAndNeedsANewBuild()
    {
        var (step, session) = Enter(V8, V9);
        session.State.Build = new BuildRecord(_t.Sub("build"), FactorySerial, session.BuildKey()!, null, 1, 1, DateTime.UtcNow, false, BuiltBy: ErrorReport.AppVersion);
        step.OnEnter();
        Assert.Equal(BuildPhase.Done, step.Phase);

        step.WantsRepair = true;
        Assert.Equal(BuildPhase.Ready, step.Phase);         // the finished card doesn't have the repair
        Assert.False(step.CanGoNext);
        Assert.Contains(new SummaryRow("Map Program Repair", "On (experimental)"), step.Summary);
        Assert.True(AppState.Load().RepairMapProgram);

        step.WantsRepair = false;
        Assert.Equal(BuildPhase.Done, step.Phase);          // the finished card is right again
    }

    [Fact]
    public void TheEngineIsAskedOnlyWhenChosen()
    {
        var req = new BuildRequest([("AU", "au.pbf")], "nav", null, "work", "out");
        Assert.DoesNotContain("--repair-map-program", MapBuild.Arguments(req));
        Assert.Contains("--repair-map-program", MapBuild.Arguments(req with { RepairMapProgram = true }));
    }

    [Fact]
    public void TheOfferSaysWhatItIsAndWhoIsLiable()
    {
        Assert.Contains("Experimental and unsupported", BuildMapsStep.RepairDisclaimer);
        Assert.Contains("at your own risk", BuildMapsStep.RepairDisclaimer);
        Assert.Contains("neither OpenLion's author nor Claude", BuildMapsStep.RepairDisclaimer);
        Assert.Contains("liability", BuildMapsStep.RepairDisclaimer);
    }
}
