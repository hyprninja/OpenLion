using System.Collections.ObjectModel;
using System.IO;
using OpenLion.Core;
using OpenLion.Core.Cards;
using OpenLion.Core.Drives;

namespace OpenLion.ViewModels;

/// <summary>State shared between wizard steps.</summary>
public sealed class Session
{
    public AppState State { get; } = AppState.Load();
    public DriveSnapshot? FactoryDrive { get; set; }
    public NavigationCard? FactoryCard { get; set; }

    /// <summary>Set by the copy step once every file is hash-verified and the map format check passed.
    /// Starts as the card verified in an earlier run, if any.</summary>
    public FactoryCardRecord? FactoryRecord { get; set; }
    public CopyResult? FactoryCopy { get; set; }

    /// <summary>The countries to put on the card (chosen on the Maps step).</summary>
    public IReadOnlyList<OpenLion.Core.Osm.MapCountry> Countries { get; set; } = [OpenLion.Core.Osm.MapCountry.Australia];

    /// <summary>One OSM extract per country in <see cref="Countries"/>, in the same order (set by the
    /// Maps step once every one is on this PC).</summary>
    public IReadOnlyList<OpenLion.Core.Osm.OsmExtract>? Osm { get; set; }

    /// <summary>"Australia (13 November 2026) and New Zealand (3 November 2026)": each country's map and its date.</summary>
    public string DescribeOsm() => string.Join(" and ", Countries.Zip(Osm ?? [], (c, e) =>
        e.DataDate is { } d ? $"{c.Title} ({d:d MMMM yyyy})" : c.Title));

    /// <summary>Prepared speed zone data to add (set by the Speed Limits step; empty when none is chosen,
    /// or when Australia isn't on the card).</summary>
    public IReadOnlyList<OpenLion.Core.Speed.SpeedZoneData> SpeedZones { get; set; } = [];

    /// <summary>The G-NAF release to add house numbers from (set by the House Numbers step; null when
    /// not wanted, or when Australia isn't on the card).</summary>
    public OpenLion.Core.Addresses.GnafData? Gnaf { get; set; }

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

    /// <summary>What a build is keyed on: the OSM extracts, the speed data, the G-NAF release, the voice,
    /// the map program repair and the warnings.</summary>
    public string? BuildKey() => Osm is { } osm
        ? BuildRecord.Key(osm, SpeedZones, Gnaf, Voice?.Pack.Id, RepairMapProgram, SpeedCameras, RoadAlerts)
        : null;

    /// <summary>"G-NAF August 2026", or "" when not used.</summary>
    public string DescribeGnaf() => Gnaf is null ? "" :
        OpenLion.Core.Addresses.GnafDownloader.Describe(Gnaf.FileName);

    /// <summary>The finished map build to write (set by the Build Maps step).</summary>
    public BuildRecord? Build { get; set; }

    /// <summary>Reads the drives connected right now.</summary>
    public Func<List<DriveSnapshot>> ReadDrives { get; }

    public Session(Func<List<DriveSnapshot>>? readDrives = null)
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
    /// <summary>There's nothing left to do in the app: Quit is shown where Next was.</summary>
    public virtual bool IsFinished => false;
    public virtual void OnEnter() { }
    public virtual void OnLeave() { }
}

public sealed class WelcomeStep() : StepViewModel("Welcome")
{
    bool _accepted;
    public bool Accepted { get => _accepted; set => Set(ref _accepted, value); }
    public override bool CanGoNext => Accepted;
    public override string NextHint => "Tick the box to continue.";
}

public sealed record FactoryCandidate(DriveSnapshot Drive, NavigationCard? Card)
{
    public string Heading => Drive.ToString();
    public string Version => Card?.DisplayName ?? "Navigation folder found, but the card's version file is missing";
    public string Databases => Card is null ? "" :
        string.Join(Environment.NewLine, Card.Databases.Select(d =>
            $"{d.Folder}: {d.Name}, {d.Area}{(d.FolderExists ? "" : " (folder missing)")}"));
    public string LockHint => Drive.IsReadOnly
        ? $"Write-protected. Good: {Os.Name} can't change this card."
        : Os.IsMac
            ? "Not write-protected. OpenLion mounts it read-only before copying, but macOS may already have put hidden " +
              "index folders on it. For extra safety, eject it, slide its lock switch away from the gold contacts, and put it back."
            : "Not write-protected. For extra safety, take the card out, slide its lock switch away from the gold contacts, and put it back.";
}

public sealed class FactoryCardStep : StepViewModel
{
    readonly Session _session;
    readonly DrivePoller _poller;
    FactoryCandidate? _selected;

    public ObservableCollection<FactoryCandidate> Candidates { get; } = [];
    public FactoryCandidate? Selected
    {
        get => _selected;
        set { if (Set(ref _selected, value)) { Raise(nameof(CanGoNext)); UpdateHasSource(); } }
    }
    /// <summary>There are maps to work from, a card or the copy from an earlier run, so the steps for them can be listed.</summary>
    public bool HasSource { get => _hasSource; private set => Set(ref _hasSource, value); }
    bool _hasSource, _usesSavedCopy, _refreshing;
    public bool NoneFound => Candidates.Count == 0;
    public override bool CanGoNext => Selected is not null;
    public override string NextHint => NoneFound ? "Insert your factory card to continue." : "Choose your factory card to continue.";

    /// <summary>Why an inserted card isn't in the list: OpenLion wrote it, or macOS won't let OpenLion
    /// read it ("" when there are none).</summary>
    public string LeftOutNote { get => _leftOutNote; private set { if (Set(ref _leftOutNote, value)) Raise(nameof(HasLeftOut)); } }
    public bool HasLeftOut => LeftOutNote.Length > 0;
    string _leftOutNote = "";

    public FactoryCardStep(Session session) : base("Factory Card")
    {
        _session = session;
        _poller = new DrivePoller(session.ReadDrives);
        _poller.Updated += Refresh;
        UseSavedCopyCommand = new RelayCommand(() =>
        {
            _session.UseSavedFactoryCopy();
            _usesSavedCopy = true;
            UpdateHasSource();
            SkipCopyRequested?.Invoke();
        }, () => HasSavedCopy);
    }

    /// <summary>Raised when the user picks the copy made in an earlier run: go straight to the Maps step.</summary>
    public event Action? SkipCopyRequested;
    public System.Windows.Input.ICommand UseSavedCopyCommand { get; }

    /// <summary>A verified copy of a factory card from an earlier run is still on this PC, made by
    /// OpenLion 1.3 or later (older copies left out the card's config/ and other root folders).</summary>
    public bool HasSavedCopy => _session.State.UsableFactoryCopy() is not null;
    public string SavedCopyText => _session.State.Factory is { } f
        ? $"{CardNames.Display(f.CardVersion) ?? "Factory card"}{(f.Label.Length > 0 ? $" (label {f.Label})" : "")}, {f.TotalBytes / 1e9:N1} GB card, copied and checked."
        : "";

    void Refresh(IReadOnlyList<DriveSnapshot> drives)
    {
        var (factory, openLion) = FactoryCards.Split(drives, _session.State.WrittenByOpenLion);
        var found = factory.Select(d => new FactoryCandidate(d, SafeRead(d.Root))).ToList();
        LeftOutNote = string.Join(" ", new[] { FactoryCards.OpenLionNote(openLion), FactoryCards.NoAccessNote(drives) }
            .Where(n => n.Length > 0));
        var keep = Selected?.Drive.VolumeGuidPath;
        _refreshing = true;             // emptying the list deselects the card for a moment
        Candidates.Clear();
        foreach (var c in found)
            Candidates.Add(c);
        Selected = found.FirstOrDefault(c => c.Drive.VolumeGuidPath == keep) ?? (found.Count == 1 ? found[0] : null);
        _refreshing = false;
        UpdateHasSource();
        Raise(nameof(NoneFound));
    }

    void UpdateHasSource()
    {
        if (!_refreshing)
            HasSource = Selected is not null || _usesSavedCopy;
    }

    static NavigationCard? SafeRead(string root)
    {
        try { return NavigationCard.TryRead(root); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    public override void OnEnter()
    {
        _usesSavedCopy = false;
        UpdateHasSource();
        _poller.Start();
    }

    public override void OnLeave()
    {
        _poller.Stop();
        _session.FactoryDrive = Selected?.Drive;
        _session.FactoryCard = Selected?.Card;
    }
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
