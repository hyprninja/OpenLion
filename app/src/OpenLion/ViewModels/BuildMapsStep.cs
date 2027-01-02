using System.Diagnostics;
using System.IO;
using System.Windows.Input;
using OpenLion.Core;
using OpenLion.Core.Cards;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Flow;
using OpenLion.Core.Osm;
using OpenLion.Core.Reports;
using OpenLion.Core.Speed;

namespace OpenLion.ViewModels;

public enum BuildPhase { Ready, Building, Done, Failed, Cancelled, Blocked }

/// <summary>One line of what's going on the card ("Voice", "Elodie").</summary>
public sealed record SummaryRow(string Label, string Value);

/// <summary>Runs the map engine: see <see cref="MapBuild.RunAsync"/>.</summary>
public delegate Task<BuildResult> MapBuilder(EnginePaths engine, BuildRequest request, IProgress<BuildProgress>? progress,
    CancellationToken ct, IProgress<IReadOnlyList<CameraState>>? cameras, IProgress<GovDataReport>? govData);

/// <summary>What builds a card's maps. Tests give their own.</summary>
public sealed record MapEngine
{
    public Func<EnginePaths?> Find { get; init; } = () => EngineLocator.Locate();
    public MapBuilder Build { get; init; } = MapBuild.RunAsync;
}

/// <summary>Run the engine (openlion.make_card) to turn the OSM extract and the factory
/// copy into a finished, checked navigation/ folder.</summary>
public sealed class BuildMapsStep : StepViewModel
{
    /// <summary>Free space the engine needs: cached OSM reads (~1.3 GB), new tables, the card folder and,
    /// on PCs short of memory, osmium's node-location file for one read at a time (up to ~2.2 GB).</summary>
    const long NeededBytes = 6_000_000_000;
    /// <summary>The engine's memory-saving plan fits in about 4 GB (report 20), so an 8 GB PC works.</summary>
    const long MinimumMemory = 8L << 30;
    /// <summary>From about here the engine runs reads and map stages side by side (resources.py).</summary>
    const long FastMemory = 16L << 30;

    static long Memory => GC.GetGCMemoryInfo().TotalAvailableMemoryBytes;
    static bool FastPc => Memory >= FastMemory && Environment.ProcessorCount >= 8;

    readonly Session _session;
    readonly MapEngine _engine;
    readonly IUiTimer _timer;
    readonly Stopwatch _clock = new(), _stageClock = new();
    CancellationTokenSource? _cts;
    BuildProgress? _progress;
    readonly StateMachine<BuildPhase> _flow = new(Flows.Build);
    double _percent;
    string _status = "", _detail = "", _elapsed = "", _summary = "", _intro = "", _warning = "", _failedDownloads = "";
    string? _reportPath;

    public BuildMapsStep(Session session, MapEngine? engine = null) : base("Build Maps")
    {
        _session = session;
        _engine = engine ?? new MapEngine();
        _timer = Platform.CreateTimer(TimeSpan.FromSeconds(1), Tick);
        StartCommand = new RelayCommand(() => _ = RunAsync(), () => Phase is not BuildPhase.Building and not BuildPhase.Blocked);
        CancelCommand = new RelayCommand(() => _cts?.Cancel(), () => IsBusy);
        OpenIssueCommand = new RelayCommand(() => Process.Start(new ProcessStartInfo(ErrorReport.IssueUrl) { UseShellExecute = true }));
        ShowReportCommand = new RelayCommand(() => Platform.RevealFile(_reportPath!),
            () => _reportPath is not null);
        CopySummaryCommand = new RelayCommand(() => Platform.CopyText(_summary), () => _summary.Length > 0);
    }

    public ICommand StartCommand { get; }
    public ICommand CancelCommand { get; }
    public ICommand OpenIssueCommand { get; }
    public ICommand ShowReportCommand { get; }
    public ICommand CopySummaryCommand { get; }

    /// <summary>Where the step is in <see cref="Flows.Build"/>.</summary>
    public BuildPhase Phase
    {
        get => _flow.State;
        private set
        {
            if (!_flow.Move(value)) return;
            Raise(); Raise(nameof(IsBusy)); Raise(nameof(IsReady)); Raise(nameof(IsDone)); Raise(nameof(IsFailed));
            Raise(nameof(IsCancelled)); Raise(nameof(CanGoNext)); Raise(nameof(StartLabel)); Raise(nameof(CanStart)); Raise(nameof(CanRebuild));
            Raise(nameof(ShowRepair));
            Platform.RequeryCommands();
        }
    }

    public bool IsBusy => Phase == BuildPhase.Building;
    /// <summary>Not started (or stopped): show what will be built.</summary>
    public bool IsReady => Phase is BuildPhase.Ready or BuildPhase.Cancelled or BuildPhase.Blocked;
    public bool IsDone => Phase == BuildPhase.Done;
    /// <summary>Something can be started or changed.</summary>
    public bool IsIdleOrFailed => Phase is not BuildPhase.Building and not BuildPhase.Blocked;
    public bool IsFailed => Phase == BuildPhase.Failed;
    public bool IsCancelled => Phase == BuildPhase.Cancelled;
    /// <summary>Show the main button: nothing built yet, or the build was stopped.</summary>
    public bool CanStart => Phase is BuildPhase.Ready or BuildPhase.Cancelled;
    public string StartLabel => IsCancelled ? "Build Again" : "Start Building";
    /// <summary>Show the smaller button: there's a finished build, or a failed one.</summary>
    public bool CanRebuild => Phase is BuildPhase.Done or BuildPhase.Failed;

    public double Percent { get => _percent; private set => Set(ref _percent, value); }
    public string Status { get => _status; private set => Set(ref _status, value); }
    public string Detail { get => _detail; private set => Set(ref _detail, value); }
    public string Elapsed { get => _elapsed; private set => Set(ref _elapsed, value); }
    /// <summary>How long it takes and what to expect, shown before starting.</summary>
    public string Intro { get => _intro; private set => Set(ref _intro, value); }
    /// <summary>What's going on the card: every choice from the steps before.</summary>
    public IReadOnlyList<SummaryRow> Summary { get => _summaryRows; private set => Set(ref _summaryRows, value); }
    IReadOnlyList<SummaryRow> _summaryRows = [];
    /// <summary>Low memory / disk space, or a test-area build.</summary>
    public string Warning { get => _warning; private set { if (Set(ref _warning, value)) Raise(nameof(HasWarning)); } }
    public bool HasWarning => Warning.Length > 0;
    /// <summary>Official lists the build couldn't download, and what it uses instead. Where each list comes from
    /// is on the Road Warnings step.</summary>
    public string FailedDownloads { get => _failedDownloads; private set { if (Set(ref _failedDownloads, value)) Raise(nameof(HasFailedDownloads)); } }
    public bool HasFailedDownloads => FailedDownloads.Length > 0;
    public const string RepairOffer =
        "MY13 cards have a bug in the factory's own map program (not in the maps): when it looks up a road it already " +
        "remembers, it can use up a little of the unit's memory and never give it back. OpenLion can repair that on the " +
        "new card. The bug hasn't been shown to cause lock-ups or any other fault, so leave this off unless you want to try it.";
    public const string RepairDisclaimer =
        "Experimental and unsupported. This changes a program on your new card, not just its maps. It has only been checked " +
        "on a computer, never in a car: it may make no difference, or stop the navigation working. You use it at your own " +
        "risk: neither OpenLion's author nor Claude, the AI that wrote the repair, accepts any liability. Your factory card " +
        "isn't changed, so you can always go back to it.";

    /// <summary>The factory card has the map program bug, so its repair is offered.</summary>
    public bool OffersRepair { get => _offersRepair; private set { if (Set(ref _offersRepair, value)) Raise(nameof(ShowRepair)); } }
    bool _offersRepair;
    public bool ShowRepair => OffersRepair && IsIdleOrFailed;

    /// <summary>The user's choice. A finished build without it (or with it) no longer fits, so look again.</summary>
    public bool WantsRepair
    {
        get => _session.State.RepairMapProgram;
        set
        {
            if (_session.State.RepairMapProgram == value) return;
            _session.State.RepairMapProgram = value;
            try { _session.State.Save(); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { AppLog.Write("build: state not saved: " + e.Message); }
            AppLog.Write("build: map program repair " + (value ? "chosen" : "not wanted"));
            Raise();
            OnEnter();
        }
    }

    public string? ReportPath { get => _reportPath; private set => Set(ref _reportPath, value); }

    public override bool CanGoNext => Phase == BuildPhase.Done;
    public override string NextHint => IsIdleOrFailed ? "Build the maps to continue." : "";
    public override bool IsWorking => IsBusy;

    string? FactoryNavigation => _session.FactoryNavigation;
    string? FactoryManifest => _session.FactoryManifest;
    string CopyDamaged => $"OpenLion's copy of your factory card on this {Os.Computer} has been damaged. Go back to Factory Maps, " +
                          "put the card in and copy it again.";

    public override void OnEnter()
    {
        if (IsBusy)
            return;
        OffersRepair = HasFaultyMapProgram();
        _session.RepairMapProgram = OffersRepair && WantsRepair;
        Summary = Summarise();
        var osm = _session.Osm;
        var build = _session.State.Build;
        if (build is not null && osm is not null && build.Matches(_session.FactoryRecord, _session.BuildKey(), _session.FilesAdded(), _session.FactoryFiles()))
        {
            _session.Build = build;
            _session.RequiredBytes = build.Bytes;
            Status = "Your new maps are ready.";
            Detail = $"Built {build.BuiltUtc.ToLocalTime():d MMMM 'at' h:mm tt}. {build.Files:N0} files, {build.Bytes / 1e6:N0} MB, checked.";
            Warning = build.Partial ? $"This is a TEST build of a small area only, not all of {Places}." : "";
            FailedDownloads = build.FailedDownloads ?? "";
            Phase = BuildPhase.Done;
            return;
        }
        _session.Build = null;
        Status = Detail = "";
        FailedDownloads = "";
        Phase = BuildPhase.Ready;
        Intro = osm is null ? "" :
            $"This takes {Duration}. You can keep using the {Os.Computer}, " +
            (Os.IsMac ? "and OpenLion stops it going to sleep until the maps are done (on a laptop, keep the lid open)."
                      : "and OpenLion stops it going to sleep until the maps are done.") +
            (_session.Countries.Count == 1
                ? $" The new card only covers {Places}."
                : "");
        Warning = CheckResources();
        if (_session.FactoryRecord is null || FactoryNavigation is null || !Directory.Exists(FactoryNavigation) || osm is null)
        {
            Warning = "Go back and finish copying your factory card and downloading the maps first.";
            Phase = BuildPhase.Blocked;
        }
    }

    bool HasFaultyMapProgram()
    {
        try
        {
            return FactoryManifest is { } m && File.Exists(m) && MapProgramRepair.Fits(FileManifest.Read(m));
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            AppLog.Write("build: map program not checked: " + e.Message);
            return false;
        }
    }

    string Places => MapCountry.Describe(_session.Countries);

    static string Failures(IReadOnlyList<CameraState> cameras, GovDataReport? lists) =>
        string.Join(Environment.NewLine, new[] { SpeedCameras.FailedDownloads(cameras), lists is null ? "" : RoadAlerts.FailedDownloads(lists) }
            .Where(t => t.Length > 0));

    const string OsmOnly = "From OpenStreetMap only";

    List<SummaryRow> Summarise()
    {
        static string Included(bool on) => on ? "Included" : "Not included";
        var zones = _session.SpeedZones.Select(z => SpeedZoneSource.ByCode(z.Code)?.Title ?? z.Code).ToList();
        var numbers = new List<string>();
        if (_session.Gnaf is not null)
            numbers.Add(_session.DescribeGnaf());
        if (_session.Countries.Contains(MapCountry.NewZealand))
            numbers.Add("LINZ (New Zealand)");
        var rows = new List<SummaryRow>
        {
            new("Factory Card", CardNames.Display(_session.FactoryRecord?.CardVersion) ?? "Copied and checked"),
            new("Maps", _session.DescribeOsm()),
            new("Speed Limits", zones.Count == 0 ? OsmOnly : "OpenStreetMap, plus " + SpeedCameras.JoinAnd(zones)),
            new("Speed Cameras", Included(_session.SpeedCameras)),
            new("School Zones and Level Crossings", Included(_session.RoadAlerts)),
            new("House Numbers", numbers.Count == 0 ? OsmOnly : "OpenStreetMap, plus " + SpeedCameras.JoinAnd(numbers)),
            new("Voice", _session.Voice?.Pack.Name ?? "Factory Voice"),
        };
        if (OffersRepair)
            rows.Add(new("Map Program Repair", _session.RepairMapProgram ? "On (experimental)" : "Off"));
        return rows;
    }

    /// <summary>Rough build time, by extract size and PC (Australia + New Zealand, 1.4 GB of extracts:
    /// 25 minutes on a 44-thread PC with 64 GB, about an hour and a half in the memory-saving plan).</summary>
    string Duration
    {
        get
        {
            var gb = (_session.Osm ?? []).Sum(e => e.Bytes) / 1e9;
            if (FastPc)
                return gb < 0.6 ? "10 to 15 minutes" : "half an hour or so";
            return gb < 0.6 ? "about half an hour" : gb < 1.2 ? "about an hour" : "an hour and a half or so";
        }
    }

    string CheckResources()
    {
        var notes = new List<string>();
        try
        {
            var root = Path.GetPathRoot(Path.GetFullPath(AppPaths.Root))!;
            var free = new DriveInfo(root).AvailableFreeSpace + ExistingBuildBytes();
            if (free < NeededBytes)
                notes.Add($"Only {free / 1e9:N1} GB free on {Os.DiskName(root)}; the build needs about {NeededBytes / 1e9:N1} GB.");
        }
        catch (Exception e) when (e is IOException or ArgumentException) { }
        var mem = Memory;
        var gbMem = mem / (double)(1L << 30);
        if (mem < MinimumMemory - (512L << 20))     // "8 GB" PCs report a little under 8
            notes.Add($"This {Os.Computer} has {gbMem:N0} GB of memory. OpenLion needs about 8 GB; with less, the build may be " +
                      "very slow or run out of memory. Close other programs before you start.");
        else if (mem < FastMemory)
            notes.Add($"This {Os.Computer} has {gbMem:N0} GB of memory, so OpenLion builds in its memory-saving mode: one step " +
                      "at a time, which takes longer. Close other programs before you start.");
        if (MapBuild.BboxFromEnvironment() is { } b)
            notes.Add($"OPENLION_BBOX is set: only the test area {string.Join(" ", b)} will be built.");
        return string.Join(Environment.NewLine + Environment.NewLine, notes);
    }

    static long ExistingBuildBytes()
    {
        var d = new DirectoryInfo(Path.Combine(AppPaths.Root, "build"));
        return d.Exists ? d.EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => f.Length) : 0;
    }

    public override void OnLeave() => _cts?.Cancel();

    void Tick()
    {
        Elapsed = $"Running for {Format(_clock.Elapsed)}";
        if (_progress is { } p)
            Percent = 100 * p.Fraction(_stageClock.Elapsed);
    }

    static string Format(TimeSpan t) => t.TotalHours >= 1 ? $"{(int)t.TotalHours} h {t.Minutes} min" :
        t.TotalMinutes >= 1 ? $"{(int)t.TotalMinutes} min" : $"{t.Seconds} s";

    async Task RunAsync()
    {
        var osm = _session.Osm;
        var nav = FactoryNavigation;
        if (IsBusy || osm is null || nav is null)
            return;
        if (_session.FactoryRecord is null)
        {
            // A build is tied to the factory card it came from; without one the write step would refuse it.
            Warning = "There's no checked copy of your factory card in this session. Go back to Factory Maps and " +
                      $"copy it, or choose the copy already on this {Os.Computer}.";
            AppLog.Write("build: not started, no factory card record");
            return;
        }
        _cts = new CancellationTokenSource();
        var ct = _cts.Token;
        ReportPath = null;
        _summary = "";
        _progress = null;
        _session.Build = null;
        Percent = 0;
        Detail = "";
        FailedDownloads = "";
        Warning = CheckResources();
        Phase = BuildPhase.Building;
        _clock.Restart();
        _stageClock.Restart();
        _timer.Start();
        Tick();
        using var awake = new KeepAwake();
        BuildResult? result = null;
        try
        {
            Status = "Checking the copy of your factory card…";
            if (await Task.Run(() => DamageToCopy(ct), ct) is { } damage)
            {
                AppLog.Write("build: the factory copy is damaged: " + damage);
                _session.DistrustFactoryCopy();
                Status = "";
                Warning = CopyDamaged;
                Phase = BuildPhase.Blocked;
                return;
            }
            Status = "Starting the map engine…";
            var engine = _engine.Find() ?? throw new InvalidOperationException(
                "The map engine (Python) wasn't found. Please reinstall OpenLion.");
            // Old output goes first: it belongs to OpenLion and is rebuilt every time.
            await Task.Run(() =>
            {
                foreach (var d in new[] { AppPaths.BuildOutput, AppPaths.BuildOutput + ".partial" })
                    if (Directory.Exists(d))
                        Directory.Delete(AppPaths.EnsureInside(d, AppPaths.Root), true);
                Directory.CreateDirectory(AppPaths.BuildWorkFolder);        // on a new install nothing's there yet
                File.Delete(FileManifest.PathFor(AppPaths.BuildOutput));
            }, ct);
            _session.State.Build = null;
            _session.State.Save();

            var bbox = MapBuild.BboxFromEnvironment();
            var extracts = _session.Countries.Zip(osm, (c, e) => (c.Code, e.Path)).ToList();
            var zones = _session.SpeedZones.Select(z => z.Path).ToList();
            var req = new BuildRequest(extracts, nav, FactoryManifest,
                AppPaths.BuildWorkFolder, AppPaths.BuildOutput, bbox, zones, AppPaths.CamerasFolder, _session.Gnaf?.Path,
                _session.Voice?.Path, AppPaths.GovDataFolder, _session.RepairMapProgram, _session.SpeedCameras, _session.RoadAlerts);
            AppLog.Write($"build: engine {engine.Python} ({(engine.Bundled ? "bundled" : "dev")}), " +
                         $"extracts {string.Join(", ", extracts.Select(x => $"{x.Code}={x.Path}"))}, " +
                         $"factory {nav}{(bbox is null ? "" : ", bbox " + string.Join(" ", bbox))}" +
                         (zones.Count == 0 ? "" : ", speed zones " + string.Join(", ", zones)) +
                         (_session.Gnaf is { } g ? ", G-NAF " + g.Path : "") +
                         (_session.Voice is { } v ? ", voice " + v.Path : "") +
                         (_session.RepairMapProgram ? ", map program repair" : "") +
                         (_session.SpeedCameras ? "" : ", no speed cameras") + (_session.RoadAlerts ? "" : ", no road alerts"));
            var progress = new Progress<BuildProgress>(p =>
            {
                _progress = p;
                _stageClock.Restart();
                Status = p.Stage.Label + "…";
                Detail = $"Stage {p.Index + 1} of {p.Count}";
                AppLog.Write($"build: stage {p.Stage.Id} at {_clock.Elapsed:hh\\:mm\\:ss}");
                Tick();
            });
            IReadOnlyList<CameraState> cameraLists = [];
            GovDataReport? otherLists = null;
            var cameras = new Progress<IReadOnlyList<CameraState>>(states =>
            {
                cameraLists = states;
                FailedDownloads = Failures(cameraLists, otherLists);
                AppLog.Write("build: speed cameras " + string.Join(", ", states.Select(s =>
                    $"{s.Code} {s.Source}{(s.Cameras is { } n ? " " + n : "")}{(s.DownloadFailed ? " (download failed)" : "")}")));
            });
            var govData = new Progress<GovDataReport>(r =>
            {
                otherLists = r;
                FailedDownloads = Failures(cameraLists, otherLists);
                AppLog.Write("build: official lists " + string.Join(", ", r.Sources.Select(s =>
                    $"{s.Id} {s.Download ?? "-"} {s.Fetched?.ToString("yyyy-MM-dd") ?? "none"} {s.Count}")) +
                    (r.States.Count == 0 ? "" : $"; {r.States.Sum(s => s.Zones)} school zones, {r.States.Sum(s => s.Crossings)} level crossing warnings"));
            });
            result = await _engine.Build(engine, req, progress, ct, cameras, govData);
            AppLog.Write($"build: ok={result.Ok}, exit {result.ExitCode}, {result.Files} files, {result.Bytes} bytes, " +
                         $"error {result.Error}");
            if (!result.Ok)
            {
                Fail(result.Error ?? "unknown error", result, null);
                return;
            }
            // The engine has just checked these files. Their list shows later whether they're still the same.
            var built = result.CardPath ?? AppPaths.BuildOutput;
            await Task.Run(() => FileManifest.Write(FileManifest.PathFor(built), FileManifest.Of(built, FileManifest.Navigation, ct)), ct);
            var record = new BuildRecord(built, _session.FactoryRecord?.VolumeSerial ?? 0,
                _session.BuildKey()!, osm.Min(e => e.DataDate), result.Files, result.Bytes, DateTime.UtcNow, bbox is not null,
                Failures(result.Cameras, result.GovData), ErrorReport.AppVersion, _session.FilesAdded(), _session.FactoryFiles());
            FailedDownloads = record.FailedDownloads ?? "";
            _session.State.Build = record;
            _session.State.Save();
            _session.Build = record;
            _session.RequiredBytes = record.Bytes;
            Percent = 100;
            Status = "Your new maps are ready.";
            Detail = $"Built in {Format(_clock.Elapsed)}. {result.Files:N0} files, {result.Bytes / 1e6:N0} MB: {result.Replaced} replaced, " +
                     "and the rest identical to your factory card. The new card passed its checks.";
            Warning = bbox is not null ? $"This is a TEST build of a small area only, not all of {Places}." : "";
            Phase = BuildPhase.Done;
        }
        catch (OperationCanceledException)
        {
            AppLog.Write("build: cancelled");
            Status = "Stopped. Press Build Again to start over. Data already read is reused, so it'll be quicker.";
            Detail = "";
            Phase = BuildPhase.Cancelled;
        }
        catch (Exception e)
        {
            Fail(e.Message, result, e);
        }
        finally
        {
            _timer.Stop();
            _clock.Stop();
        }
    }

    string? DamageToCopy(CancellationToken ct)
    {
        try
        {
            return CardCopier.Damage(_session.State.FactoryCopyPath!, ct);
        }
        catch (Exception e) when (FileManifest.IsDamage(e))
        {
            return e.Message;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new IOException($"OpenLion couldn't read its copy of your factory card on this {Os.Computer}. Try again. If it keeps " +
                                  "happening, quit OpenLion, open it again and copy your factory card again.", e);
        }
    }

    void Fail(string message, BuildResult? result, Exception? e)
    {
        var stage = result?.FailedStage;
        AppLog.Write($"build failed{(stage is null ? "" : " during " + stage)}: {message}{(e is null ? "" : Environment.NewLine + e)}");
        Status = "The map build failed" + (stage is null ? ": " : $" at the stage “{stage}”: ") + message;
        Detail = "";
        Phase = BuildPhase.Failed;
        try
        {
            ReportPath = ErrorReport.Write(new ReportInput
            {
                Step = "build maps" + (stage is null ? "" : $" ({stage})"),
                Message = message,
                Drive = _session.FactoryDrive,
                Card = _session.FactoryCard,
                NavigationPath = FactoryNavigation,
                ManifestPath = FactoryManifest,
                EngineLog = result?.Log,
                Exception = e,
            });
            Detail = $"A report was saved to {ReportPath}";
        }
        catch (Exception re) when (re is IOException or UnauthorizedAccessException)
        {
            Detail = "The error report couldn't be saved: " + re.Message;
        }
        _summary = ErrorReport.Sanitize($"OpenLion {ErrorReport.AppVersion}: map build failed{(stage is null ? "" : " during " + stage)}.\n{message}\n" +
                   $"OSM data: {_session.BuildKey() ?? "none"}\nMemory: {GC.GetGCMemoryInfo().TotalAvailableMemoryBytes / (double)(1L << 30):N0} GB", _session.FactoryDrive);
    }
}
