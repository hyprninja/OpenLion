using System.Text.Json;
using OpenLion.Core.Addresses;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Osm;
using OpenLion.Core.Reports;
using OpenLion.Core.Speed;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>Speed cameras, and school zones with level crossings, are each optional: on unless the user
/// turns them off, remembered, and a build without them is never mistaken for one with them.</summary>
[Collection("state.json")]
public sealed class RoadWarningsTests : IDisposable
{
    const uint FactorySerial = 0xFAC7_0012;
    static readonly OsmExtract Extract =
        new("C:/osm/australia-261104.osm.pbf", "australia-261104.osm.pbf", new DateOnly(2026, 11, 4), 1, null, DateTime.UtcNow, "test");
    readonly TempDir _t = new();

    public RoadWarningsTests()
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

    [Fact]
    public void BothAreOnForANewUserAndForSettingsSavedBeforeTheChoiceExisted()
    {
        File.WriteAllText(AppPaths.StateFile, """{"HouseNumbers": false}""");
        var step = new RoadWarningsStep(new Session(() => []));
        Assert.True(step.SpeedCameras);
        Assert.True(step.RoadAlerts);
        Assert.True(step.CanGoNext);
    }

    [Theory]
    [InlineData(true, false)]
    [InlineData(false, true)]
    [InlineData(false, false)]
    public void EachChoiceIsItsOwnAndIsRemembered(bool cameras, bool alerts)
    {
        var step = new RoadWarningsStep(new Session(() => []));
        var raised = new List<string?>();
        step.PropertyChanged += (_, e) => raised.Add(e.PropertyName);
        step.SpeedCameras = cameras;
        step.RoadAlerts = alerts;
        Assert.Equal([nameof(step.SpeedCameras), nameof(step.RoadAlerts)], raised);
        Assert.True(step.CanGoNext);

        var later = new RoadWarningsStep(new Session(() => []));
        Assert.Equal((cameras, alerts), (later.SpeedCameras, later.RoadAlerts));
    }

    [Fact]
    public void TurningOneOffNeedsANewBuildAndShowsInTheSummary()
    {
        var session = new Session(() => []) { Osm = [Extract] };
        session.State.FactoryCopyPath = _t.Sub("copy");
        session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactorySerial, CopyVerified = true };
        session.UseSavedFactoryCopy();
        // the key of a build made before the choice existed
        session.State.Build = new BuildRecord(_t.Sub("build"), FactorySerial, Extract.FileName, null, 1, 1, DateTime.UtcNow, false,
            BuiltBy: ErrorReport.AppVersion);
        var warnings = new RoadWarningsStep(session);
        var build = new BuildMapsStep(session);
        build.OnEnter();
        Assert.Equal(BuildPhase.Done, build.Phase);
        Assert.Contains(new SummaryRow("Maps", "Australia (4 November 2026)"), build.Summary);
        Assert.Contains(new SummaryRow("Speed Cameras", "Included"), build.Summary);

        warnings.SpeedCameras = false;
        build.OnEnter();
        Assert.Equal(BuildPhase.Ready, build.Phase);
        Assert.Contains(new SummaryRow("Speed Cameras", "Not included"), build.Summary);
        Assert.Contains(new SummaryRow("School Zones and Level Crossings", "Included"), build.Summary);

        warnings.SpeedCameras = true;
        build.OnEnter();
        Assert.Equal(BuildPhase.Done, build.Phase);
    }

    [Theory]
    [InlineData("""{}""", "")]
    [InlineData("""{"FailedDownloads": "The ACT's list couldn't be downloaded."}""", "The ACT's list couldn't be downloaded.")]
    public void AFinishedBuildOnlyTellsAboutListsThatFailed(string saved, string shown)
    {
        var session = new Session(() => []) { Osm = [Extract] };
        session.State.FactoryCopyPath = _t.Sub("copy");
        session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactorySerial, CopyVerified = true };
        session.UseSavedFactoryCopy();
        session.State.Build = JsonSerializer.Deserialize<BuildRecord>(saved)! with
        {
            NavigationPath = _t.Sub("build"),
            FactoryVolumeSerial = FactorySerial,
            OsmFileName = Extract.FileName,
            BuiltBy = ErrorReport.AppVersion,
        };
        var build = new BuildMapsStep(session);
        build.OnEnter();
        Assert.Equal(BuildPhase.Done, build.Phase);
        Assert.Equal((shown, shown != ""), (build.FailedDownloads, build.HasFailedDownloads));
    }

    [Fact]
    public void MapsBuiltByAnOlderVersionAreNotOffered()
    {
        var session = new Session(() => []) { Osm = [Extract] };
        session.State.FactoryCopyPath = _t.Sub("copy");
        session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactorySerial, CopyVerified = true };
        session.UseSavedFactoryCopy();
        // as 1.7.0 saved it: same card, data and choices, but no version
        session.State.Build = JsonSerializer.Deserialize<BuildRecord>($$"""
            {"NavigationPath": {{JsonSerializer.Serialize(_t.Sub("build"))}}, "FactoryVolumeSerial": {{FactorySerial}},
             "OsmFileName": "{{Extract.FileName}}", "Files": 1, "Bytes": 1, "CameraNote": "Speed cameras up to date."}
            """);
        var build = new BuildMapsStep(session);
        build.OnEnter();
        Assert.Equal(BuildPhase.Ready, build.Phase);
        Assert.False(build.CanGoNext);      // so it can't be written
        Assert.Null(session.Build);
    }

    /// <summary>"Use My Own File" twice, with a newer file of the same name: Geofabrik's newest is always "-latest".</summary>
    [Fact]
    public void AReplacedFileWithTheSameNameNeedsANewBuild()
    {
        var gnaf = new GnafData("C:/gnaf/g.zip", "g.zip", "", 1, null, DateTime.UtcNow);
        var vic = new SpeedZoneData("VIC", "C:/speed/vic.json", "vic.json", "", "vic.geojson", 1, null, DateTime.UtcNow);
        var session = new Session(() => []) { Osm = [Extract], Gnaf = gnaf, SpeedZones = [vic] };
        session.State.FactoryCopyPath = _t.Sub("copy");
        session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactorySerial, CopyVerified = true };
        session.UseSavedFactoryCopy();
        session.State.Build = new BuildRecord(_t.Sub("build"), FactorySerial, session.BuildKey()!, null, 1, 1, DateTime.UtcNow, false,
            BuiltBy: ErrorReport.AppVersion, FilesAdded: session.FilesAdded());
        var build = new BuildMapsStep(session);
        BuildPhase Phase() { build.OnEnter(); return build.Phase; }
        Assert.Equal(BuildPhase.Done, Phase());

        var later = DateTime.UtcNow.AddDays(1);
        session.Osm = [Extract with { AddedUtc = later }];
        Assert.Equal(BuildPhase.Ready, Phase());
        Assert.False(build.CanGoNext);      // so the old maps can't be written
        session.Osm = [Extract];
        session.Gnaf = gnaf with { AddedUtc = later };
        Assert.Equal(BuildPhase.Ready, Phase());
        session.Gnaf = gnaf;
        session.SpeedZones = [vic with { AddedUtc = later }];
        Assert.Equal(BuildPhase.Ready, Phase());
        session.SpeedZones = [vic];
        Assert.Equal(BuildPhase.Done, Phase());

        // the same after a restart, and as a version that didn't keep the times saved it
        session.State.Save();
        try
        {
            var saved = AppState.Load().Build!;
            Assert.Equal(session.FilesAdded(), saved.FilesAdded);
            session.State.Build = saved with { FilesAdded = null };
            session.Osm = [Extract with { AddedUtc = later }];
            Assert.Equal(BuildPhase.Done, Phase());
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    [Fact]
    public void EveryChoiceHasItsOwnBuildKey()
    {
        string[] keys = [Key(true, true), Key(false, true), Key(true, false), Key(false, false)];
        Assert.Equal(4, keys.Distinct().Count());
        Assert.Equal(Extract.FileName, keys[0]);

        static string Key(bool cameras, bool alerts) => BuildRecord.Key([Extract], [], speedCameras: cameras, roadAlerts: alerts);
    }

    [Fact]
    public void TheEngineIsToldOnlyWhatToLeaveOut()
    {
        var req = new BuildRequest([("AU", "au.pbf")], "nav", null, "work", "out", CameraFolder: "cameras", GovDataFolder: "govdata");
        Assert.DoesNotContain(MapBuild.Arguments(req), a => a.StartsWith("--no-"));
        Assert.Equal(["--no-speed-cameras"], MapBuild.Arguments(req with { SpeedCameras = false }).Where(a => a.StartsWith("--no-")));
        Assert.Equal(["--no-road-alerts"], MapBuild.Arguments(req with { RoadAlerts = false }).Where(a => a.StartsWith("--no-")));
    }

    [Fact]
    public void ASavedQueenslandChoiceIsDroppedQuietly()
    {
        File.WriteAllText(AppPaths.StateFile, """{"SpeedZones": ["QLD", "VIC"]}""");
        var step = new SpeedDataStep(new Session(() => []));
        Assert.Equal(["VIC"], step.Rows.Where(r => r.IsChecked).Select(r => r.Source.Code));
        Assert.StartsWith("Queensland, South Australia and the Northern Territory aren't listed", step.NotOpenNote);
        Assert.Equal(["ACT", "NSW", "TAS", "VIC", "WA"], step.AvailableRows.Select(r => r.Source.Code));
    }
}
