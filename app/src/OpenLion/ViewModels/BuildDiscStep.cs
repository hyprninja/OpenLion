using System.Diagnostics;
using System.IO;
using OpenLion.Core;
using OpenLion.Core.Engine;
using OpenLion.Core.Flow;
using OpenLion.Core.Reports;

namespace OpenLion.ViewModels;

/// <summary>Run the engine (openlion.make_disc) to turn the OSM extract and the factory disc's copy into the finished,
/// checked image of a new map disc.</summary>
public sealed class BuildDiscStep : DiscJobStep
{
    /// <summary>What the engine asks for: cached OSM reads, and the new image twice while it's checked.</summary>
    const long NeededBytes = 6_000_000_000;
    /// <summary>It peaked at 6.1 GB. Nobody has tried it on a computer with 8.</summary>
    const long MinimumMemory = 8L << 30;
    const long ReportedShort = 512L << 20;      // an "8 GB" computer reports a little under 8

    readonly StateMachine<BuildPhase> _flow = new(Flows.Build, "build disc");
    readonly IUiTimer _timer;
    readonly Stopwatch _clock = new(), _stageClock = new();
    BuildProgress? _progress;
    string _elapsed = "";
    IReadOnlyList<SummaryRow> _summary = [];

    public BuildDiscStep(DiscSession session) : base("Build Maps", session) =>
        _timer = Platform.CreateTimer(TimeSpan.FromSeconds(1), Tick);

    /// <summary>Where the step is in <see cref="Flows.Build"/>.</summary>
    public BuildPhase Phase
    {
        get => _flow.State;
        private set
        {
            if (!_flow.Move(value)) return;
            Raise(); Raise(nameof(IsBusy)); Raise(nameof(IsDone)); Raise(nameof(IsFailed)); Raise(nameof(IsCancelled));
            Raise(nameof(ShowStart)); Raise(nameof(ShowRebuild)); Raise(nameof(StartLabel)); Raise(nameof(IsWorking)); Raise(nameof(CanGoNext));
            Platform.RequeryCommands();
        }
    }

    public bool IsBusy => Phase == BuildPhase.Building;
    public bool IsDone => Phase == BuildPhase.Done;
    public bool IsFailed => Phase == BuildPhase.Failed;
    public bool IsCancelled => Phase == BuildPhase.Cancelled;
    /// <summary>The main button: nothing built yet, or the build was stopped.</summary>
    public bool ShowStart => Phase is BuildPhase.Ready or BuildPhase.Cancelled;
    /// <summary>The smaller one: there's a finished build, or a failed one.</summary>
    public bool ShowRebuild => Phase is BuildPhase.Done or BuildPhase.Failed;
    public string StartLabel => IsCancelled ? "Build Again" : "Start Building";
    public string Elapsed { get => _elapsed; private set => Set(ref _elapsed, value); }
    public string Intro => $"This takes about half an hour on a fast {Os.Computer}, and longer on an older one. You can keep using it, and " +
                           "OpenLion stops it going to sleep until the maps are done" + (Os.IsMac ? " (on a laptop, keep the lid open)." : ".");
    /// <summary>What's going on the disc: every choice from the steps before.</summary>
    public IReadOnlyList<SummaryRow> Summary { get => _summary; private set => Set(ref _summary, value); }

    public override bool IsWorking => IsBusy;
    public override bool CanGoNext => IsDone;
    public override string NextHint => IsBusy || Phase == BuildPhase.Blocked ? "" : "Build the maps to continue.";
    protected override bool CanStart => Phase != BuildPhase.Blocked;

    public override void OnEnter()
    {
        Summary =
        [
            new("Factory Disc", Session.Copy?.Describe() ?? ""),
            new("Maps", Session.DescribeOsm()),
            new("House Numbers", Session.Gnaf is null ? "From OpenStreetMap only" : "OpenStreetMap, plus " + Session.DescribeGnaf()),
        ];
        Percent = 0;
        Status = Detail = "";
        Session.Build = null;
        if (Session.State.DiscBuild is { } build && build.Matches(Session.Copy, Session.Sources()))
            ShowDone(build, $"Built {build.BuiltUtc.ToLocalTime():d MMMM 'at' h:mm tt}.");
        else if (Session.Copy is not { IsThere: true } || Session.Osm is null)
            Block();
        else
        {
            Phase = BuildPhase.Ready;
            Warning = CheckResources();
        }
    }

    void Block()
    {
        Phase = BuildPhase.Ready;
        Phase = BuildPhase.Blocked;
        Warning = "Go back and finish copying your factory disc and downloading the maps first.";
    }

    void ShowDone(DiscBuildRecord build, string when)
    {
        Session.Build = build;
        Percent = 100;
        Status = "Your new maps are ready.";
        Detail = $"{when} {build.Roads:N0} roads, {build.HouseNumbers:N0} house numbers and {build.Places:N0} places, {build.Bytes / 1e6:N0} MB. " +
                 "The new disc passed its checks.";
        Warning = build.States is { } states ? $"This is a TEST build: only {states} has all its streets." : "";
        Phase = BuildPhase.Done;
    }

    static string CheckResources()
    {
        var notes = new List<string>();
        try
        {
            var root = Path.GetPathRoot(Path.GetFullPath(AppPaths.Root))!;
            var free = new DriveInfo(root).AvailableFreeSpace + EarlierBuildBytes();
            if (free < NeededBytes)
                notes.Add($"Only {free / 1e9:N1} GB free on {Os.DiskName(root)}; the build needs about {NeededBytes / 1e9:N0} GB.");
        }
        catch (Exception e) when (e is IOException or ArgumentException or UnauthorizedAccessException) { }
        var memory = GC.GetGCMemoryInfo().TotalAvailableMemoryBytes;
        if (memory < MinimumMemory - ReportedShort)
            notes.Add($"This {Os.Computer} has {memory / (double)(1L << 30):N0} GB of memory. OpenLion needs about 8 GB; with less, the build may " +
                      "be very slow or run out of memory. Close other programs before you start.");
        if (DiscBuild.StatesFromEnvironment() is { } states)
            notes.Add($"OPENLION_STATES is set: only {states} gets all its streets.");
        return string.Join(Environment.NewLine + Environment.NewLine, notes);
    }

    static long EarlierBuildBytes()
    {
        var work = new DirectoryInfo(AppPaths.DiscBuildWorkFolder);
        return work.Exists ? work.EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => f.Length) : 0;
    }

    void Tick()
    {
        Elapsed = "Running for " + Format(_clock.Elapsed);
        if (_progress is { } p)
            Percent = 100 * p.Fraction(_stageClock.Elapsed);
    }

    static string Format(TimeSpan t) => t.TotalHours >= 1 ? $"{(int)t.TotalHours} h {t.Minutes} min" :
        t.TotalMinutes >= 1 ? $"{(int)t.TotalMinutes} min" : $"{t.Seconds} s";

    protected override async Task WorkAsync(CancellationToken ct)
    {
        if (Session.Copy is not { IsThere: true } copy || Session.Osm is not { } osm)
        {
            Block();                        // it has gone since the page was opened
            return;
        }
        Session.Build = null;
        _progress = null;
        Warning = CheckResources();
        Status = "Starting the map engine…";
        Phase = BuildPhase.Building;
        _clock.Restart();
        _stageClock.Restart();
        _timer.Start();
        Tick();
        try
        {
            // The old image goes first, so that it can't be taken for the new one.
            Session.State.DiscBuild = null;
            Session.SaveState();
            await Task.Run(() =>
            {
                Directory.CreateDirectory(AppPaths.DiscBuildWorkFolder);
                File.Delete(AppPaths.DiscBuildOutput);
            }, ct);
            var states = DiscBuild.StatesFromEnvironment();
            AppLog.Write($"build disc: {copy.Describe()}, {Session.DescribeOsm()}, G-NAF {Session.Gnaf is not null}{(states is null ? "" : ", only " + states)}");
            var request = new DiscBuildRequest(osm[0].Path, copy.Path, AppPaths.DiscBuildWorkFolder, AppPaths.DiscBuildOutput, Session.Gnaf?.Path, states);
            var result = await Session.Tools.Build(request, new Progress<BuildProgress>(ShowStage), ct);
            AppLog.Write($"build disc: ok={result.Ok}, exit {result.ExitCode}, {result.Bytes} bytes" + (result.Ok ? "" : $", during {result.FailedStage}: {Nameless(result.Reason)}"));
            if (!result.Ok)
            {
                Fail(result.Error, result.FailedStage, result.Reason, result.Log);
                return;
            }
            var build = new DiscBuildRecord(AppPaths.DiscBuildOutput, copy.Sha256, Session.Sources()!, osm[0].DataDate, result.Sha256, result.Bytes,
                result.Roads, result.HouseNumbers, result.Places, DateTime.UtcNow, states, ErrorReport.AppVersion);
            Session.State.DiscBuild = build;
            Session.SaveState();
            ShowDone(build, $"Built in {Format(_clock.Elapsed)}.");
        }
        catch (Exception e) when (e is not OperationCanceledException)
        {
            AppLog.Write("build disc: failed: " + Describe(e));
            Fail(DiscSession.Explain(e), null, Describe(e), []);
        }
        finally
        {
            _timer.Stop();
            _clock.Stop();
        }
    }

    void ShowStage(BuildProgress p)
    {
        if (!IsBusy)
            return;                         // it can arrive after the build was stopped
        _progress = p;
        _stageClock.Restart();
        Status = p.Stage.Label + "…";
        Detail = $"Stage {p.Index + 1} of {p.Count}";
        AppLog.Write($"build disc: stage {p.Stage.Id} at {_clock.Elapsed:hh\\:mm\\:ss}");
        Tick();
    }

    protected override void Stopped()
    {
        AppLog.Write("build disc: stopped");
        Phase = BuildPhase.Cancelled;
        Status = "Stopped. Press Build Again to start over. Data already read is reused, so it'll be quicker.";
        Detail = "";
    }

    void Fail(string message, string? stage, string reason, IReadOnlyList<string> log)
    {
        Report("build disc" + (stage is null ? "" : $" ({stage})"), Nameless(reason), [.. log.Select(Nameless)]);
        Status = $"The map build failed{(stage is null ? "" : $" at the stage “{stage}”")}: {message}";
        Phase = BuildPhase.Failed;
    }
}
