using System.IO;
using OpenLion.Core;
using OpenLion.Core.Cards;
using OpenLion.Core.Drives;

namespace OpenLion.ViewModels;

/// <summary>What the steps that choose and download maps share, for a card and for a disc.</summary>
public abstract class MapSession(AppState state)
{
    public AppState State { get; } = state;

    /// <summary>The countries to choose from on the Maps step; more than one way is offered as a list.</summary>
    public abstract IReadOnlyList<CountryChoice> CountryChoices { get; }

    /// <summary>The countries to put on the card or disc (chosen on the Maps step).</summary>
    public IReadOnlyList<OpenLion.Core.Osm.MapCountry> Countries { get; set; } = [OpenLion.Core.Osm.MapCountry.Australia];

    /// <summary>One OSM extract per country in <see cref="Countries"/>, in the same order (set by the
    /// Maps step once every one is on this PC).</summary>
    public IReadOnlyList<OpenLion.Core.Osm.OsmExtract>? Osm { get; set; }

    /// <summary>"Australia (13 November 2026) and New Zealand (3 November 2026)": each country's map and its date.</summary>
    public string DescribeOsm() => string.Join(" and ", Countries.Zip(Osm ?? [], (c, e) =>
        e.DataDate is { } d ? $"{c.Title} ({d:d MMMM yyyy})" : c.Title));

    /// <summary>The House Numbers tick box, as saved.</summary>
    public abstract bool WantsHouseNumbers { get; set; }

    /// <summary>The G-NAF release to add house numbers from (set by the House Numbers step; null when
    /// not wanted, or when Australia isn't included).</summary>
    public OpenLion.Core.Addresses.GnafData? Gnaf { get; set; }

    /// <summary>"G-NAF August 2026", or "" when not used.</summary>
    public string DescribeGnaf() => Gnaf is null ? "" :
        OpenLion.Core.Addresses.GnafDownloader.Describe(Gnaf.FileName);
}

/// <summary>State shared between the steps for a factory card.</summary>
public sealed class Session : MapSession
{
    public override IReadOnlyList<CountryChoice> CountryChoices { get; } =
    [
        new("Australia", "About 1 GB to download", [OpenLion.Core.Osm.MapCountry.Australia]),
        new("New Zealand", "About 400 MB to download", [OpenLion.Core.Osm.MapCountry.NewZealand]),
        new("Australia and New Zealand", "Both, like the factory card. About 1.4 GB to download",
            [OpenLion.Core.Osm.MapCountry.Australia, OpenLion.Core.Osm.MapCountry.NewZealand]),
    ];

    public override bool WantsHouseNumbers { get => State.HouseNumbers ?? true; set => State.HouseNumbers = value; }

    public DriveSnapshot? FactoryDrive { get; set; }
    public NavigationCard? FactoryCard { get; set; }

    /// <summary>Set by the copy step once every file is hash-verified and the map format check passed.
    /// Starts as the card verified in an earlier run, if any.</summary>
    public FactoryCardRecord? FactoryRecord { get; set; }
    public CopyResult? FactoryCopy { get; set; }

    /// <summary>Prepared speed zone data to add (set by the Speed Limits step; empty when none is chosen,
    /// or when Australia isn't on the card).</summary>
    public IReadOnlyList<OpenLion.Core.Speed.SpeedZoneData> SpeedZones { get; set; } = [];

    /// <summary>The voice pack to install and its zip (set by the Voice step; null keeps the factory voice).</summary>
    public (OpenLion.Core.Voices.VoicePack Pack, string Path)? Voice { get; set; }

    /// <summary>Repair the MY13 card's map program on the new card (set by the Build Maps step; false unless
    /// the factory card has the faulty files and the user chose it).</summary>
    public bool RepairMapProgram { get; set; }

    /// <summary>Put speed cameras on the card (chosen on the Road Warnings step).</summary>
    public bool SpeedCameras => State.SpeedCameras ?? true;

    /// <summary>Put school zones and level crossings on the card (chosen on the Road Warnings step).</summary>
    public bool RoadAlerts => State.RoadAlerts ?? true;

    /// <summary>The factory card copy's navigation/ folder, if there is one.</summary>
    public string? FactoryNavigation => FactoryCopy?.NavigationPath ??
                                        (State.FactoryCopyPath is { } p ? Path.Combine(p, "navigation") : null);

    /// <summary>The list of those files and their hashes.</summary>
    public string? FactoryManifest => FactoryCopy?.ManifestPath ??
                                      (State.FactoryCopyPath is { } p ? Path.Combine(p, CardCopier.ManifestName) : null);

    /// <summary>What a build is keyed on: the OSM extracts, the speed data, the G-NAF release, the voice,
    /// the map program repair and the warnings.</summary>
    public string? BuildKey() => Osm is { } osm
        ? BuildRecord.Key(osm, SpeedZones, Gnaf, Voice?.Pack.Id, RepairMapProgram, SpeedCameras, RoadAlerts)
        : null;

    /// <summary>The fingerprint of the factory copy a build starts from, or null when its list can't be read.</summary>
    public string? FactoryFiles()
    {
        if (FactoryManifest is not { } path)
            return null;
        try
        {
            return FileManifest.Fingerprint(FileManifest.Read(path));
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            AppLog.Write("session: the factory copy's list can't be read: " + e.Message);
            return null;
        }
    }

    /// <summary>When the files a build uses were added (<see cref="BuildRecord.AddedKey"/>).</summary>
    public string? FilesAdded() => Osm is { } osm ? BuildRecord.AddedKey(osm, SpeedZones, Gnaf) : null;

    /// <summary>The finished map build to write (set by the Build Maps step).</summary>
    public BuildRecord? Build { get; set; }

    /// <summary>Reads the drives connected right now.</summary>
    public Func<List<DriveSnapshot>> ReadDrives { get; }

    public Session(Func<List<DriveSnapshot>>? readDrives = null, AppState? state = null) : base(state ?? AppState.Load())
    {
        ReadDrives = readDrives ?? DriveService.GetDrives;
        FactoryRecord = State.UsableFactoryCopy();
    }

    /// <summary>Back to the factory card copied in an earlier run (null if there's no usable copy):
    /// for "Use this copy", and after a copy that was stopped or failed.</summary>
    public void UseSavedFactoryCopy()
    {
        FactoryRecord = State.UsableFactoryCopy();
        FactoryCopy = null;
    }

    /// <summary>OpenLion's copy of the factory card turned out to be damaged: the card has to be copied again.</summary>
    public void DistrustFactoryCopy()
    {
        State.DistrustFactoryCopy();
        UseSavedFactoryCopy();
        (FactoryDrive, FactoryCard) = (null, null);     // the reader can hold another card by now: it's chosen again
        SaveState();
    }

    /// <summary>The finished build turned out to be damaged: the maps have to be built again.</summary>
    public void ForgetBuild()
    {
        State.Build = Build = null;
        SaveState();
    }

    void SaveState()
    {
        try { State.Save(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { AppLog.Write("session: state not saved: " + e.Message); }
    }

    public GuardOptions GuardOptions => new() { WrittenByOpenLion = State.WrittenByOpenLion };

    /// <summary>Space the finished navigation/ folder needs; refined once the build has run.</summary>
    public long RequiredBytes { get; set; } = 1_000_000_000;
}

public abstract class StepViewModel(string title) : ObservableObject
{
    bool _isCurrent, _isPassed;
    public string Title { get; } = title;
    /// <summary>Heading above this step in the list of steps, or "" when it carries on under the one before.</summary>
    public string Section { get; init; } = "";
    public bool HasSection => Section.Length > 0;
    public bool IsCurrent { get => _isCurrent; set { if (Set(ref _isCurrent, value)) Raise(nameof(Progress)); } }
    /// <summary>The wizard is past this step.</summary>
    public bool IsPassed { get => _isPassed; set { if (Set(ref _isPassed, value)) { Raise(nameof(Progress)); Raise(nameof(Marker)); } } }
    /// <summary>What's in the circle beside the step: a tick once it's done.</summary>
    public string Marker => IsPassed ? "✓" : "";
    /// <summary>"Copy Card, done": what a screen reader says for this step's entry in the list.</summary>
    public string Progress => $"{Title}{(IsCurrent ? ", current step" : IsPassed ? ", done" : "")}";
    public abstract bool CanGoNext { get; }
    /// <summary>What to do before Next can be pressed, shown beside it ("" when the page already says so).</summary>
    public virtual string NextHint => "";
    /// <summary>True while the step runs something that must not be left half-done (Back is disabled).</summary>
    public virtual bool IsWorking => false;
    /// <summary>What closing OpenLion would do while the step is working.</summary>
    public virtual string CloseWarning => "If you close it now, this step stops and has to start again next time.";
    /// <summary>There's nothing left to do in the app: Quit is shown where Next was.</summary>
    public virtual bool IsFinished => false;
    public virtual void OnEnter() { }
    public virtual void OnLeave() { }
    /// <summary>OpenLion is being closed while the step is working.</summary>
    public virtual void OnClosing() { }
}

public sealed class WelcomeStep() : StepViewModel("Welcome")
{
    bool _accepted;
    public bool Accepted { get => _accepted; set => Set(ref _accepted, value); }
    public override bool CanGoNext => Accepted;
    public override string NextHint => "Tick the box to continue.";
}

public sealed record TargetCandidate(GuardResult Guard, bool WrittenByOpenLion)
{
    public string Heading => Guard.Target.ToString() + (Guard.Target.FileSystem.Length > 0 ? "  " + Guard.Target.FileSystem : "");
    public bool Allowed => Guard.Allowed;
    public string Verdict => !Guard.Allowed ? "OpenLion won't write to this drive" :
        WrittenByOpenLion ? "Ready to write. This is an OpenLion card: its old maps will be replaced." : "Ready to write";
    public IEnumerable<string> Reasons => Guard.Findings.Select(f => f.Message);
    /// <summary>What the user types to confirm: the drive letter ("E") on Windows, the card's name on macOS.</summary>
    public string Letter => Guard.Target.ConfirmName;

    /// <summary>The card in a sentence: "E:" on Windows, "“NO NAME”" on macOS.</summary>
    public string Where => Guard.Target.HasDriveLetter ? Guard.Target.DisplayRoot : $"“{Guard.Target.DisplayRoot}”";

    /// <summary>Everything shown for a drive; equal keys mean nothing on screen would change.</summary>
    public static string Key(TargetCandidate t) =>
        $"{t.Guard.Target}|{t.Guard.Target.VolumeSerial:X8}|{t.Guard.Target.FileSystem}|{t.Guard.Target.RootEntryCount}|" +
        $"{t.WrittenByOpenLion}|{t.Allowed}|{string.Join("|", t.Reasons)}";

    // Screen readers and UI Automation read the item's name from this.
    public override string ToString() => $"{Heading}: {Verdict}";
}
