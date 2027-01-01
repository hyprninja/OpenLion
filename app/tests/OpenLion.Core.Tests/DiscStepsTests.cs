using System.IO.Compression;
using System.Security.Cryptography;
using OpenLion.Core.Addresses;
using OpenLion.Core.Discs;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Osm;
using OpenLion.Core.Reports;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>The map disc's own steps run headless, with a made-up disc, engine and burner.</summary>
[Collection("state.json")]
public sealed class DiscStepsTests : IDisposable, IDiscBurner
{
    const string Root = "/Volumes/NAV_DB";
    static readonly MapDisc Inserted = new(Root, 11175, 2004);
    static readonly BurnerStatus BlankCd = new(1, HasDisc: true, IsCd: true, IsBlank: true, FreeBytes: 700_000_000);

    readonly TempDir _t = new();
    readonly byte[] _factory = FakeDisc.Content(100);
    readonly byte[] _new = FakeDisc.Content(120, seed: 2);
    readonly List<MapDisc> _inDrives = [];
    readonly AppState _state = new();
    readonly DiscSession _session;
    readonly List<DiscBuildRequest> _builds = [];
    Func<string, FakeDisc> _drive;
    Func<string, DiscCheckResult>? _refuse;
    Func<CancellationToken, Task<DiscBuildResult?>> _build = _ => Task.FromResult<DiscBuildResult?>(null);
    Queue<BurnerStatus> _burner = new();
    Func<CancellationToken, Task> _burn = _ => Task.CompletedTask;
    readonly List<string> _burned = [];
    bool _noBurner;
    int _looks;
    ManualResetEventSlim? _burnerHangs;

    public DiscStepsTests()
    {
        Assert.StartsWith(Path.GetTempPath(), AppPaths.Root);       // never the real folder: this clears it
        Directory.CreateDirectory(AppPaths.Root);
        ErrorReport.DefaultFolder = _t.Sub("reports");
        foreach (var folder in new[] { AppPaths.DiscsFolder, Path.GetDirectoryName(AppPaths.DiscBuildOutput)! })
            if (Directory.Exists(folder))
                Directory.Delete(folder, true);
        File.Delete(AppLog.FilePath);
        File.Delete(AppPaths.StateFile);
        _drive = _ => new FakeDisc(_factory);
        _session = new DiscSession(_state, new DiscTools
        {
            ReadDiscs = () =>
            {
                Interlocked.Increment(ref _looks);
                return [.. _inDrives];
            },
            OpenDisc = root => _drive(root),
            Save = SaveAsync,
            Build = BuildAsync,
            Burner = this,
        });
    }

    public void Dispose()
    {
        _t.Dispose();
        File.Delete(AppPaths.StateFile);
        Assert.DoesNotContain("UNDECLARED", File.Exists(AppLog.FilePath) ? File.ReadAllText(AppLog.FilePath) : "");
    }

    // ---- stand-ins for what's outside the app ----

    /// <summary>As carin_disc --save: an image that passes is saved, and no other.</summary>
    Task<DiscCheckResult> SaveAsync(string image, string copy, CancellationToken ct)
    {
        Assert.False(File.Exists(copy));
        if (_refuse?.Invoke(image) is { } refused)
            return Task.FromResult(refused);
        File.Copy(image, copy);
        return Task.FromResult(new DiscCheckResult { Ok = true, Number = 11175, Year = 2004, Sha256 = Sha256(image), Bytes = new FileInfo(image).Length });
    }

    /// <summary>As make_disc: it never writes over a file, and only a good disc gets the name.</summary>
    async Task<DiscBuildResult> BuildAsync(DiscBuildRequest req, IProgress<BuildProgress>? progress, CancellationToken ct)
    {
        Assert.False(File.Exists(req.Output));
        _builds.Add(req);
        if (await _build(ct) is { } other)
            return other;
        File.WriteAllBytes(req.Output, _new);
        return new DiscBuildResult { Ok = true, Bytes = _new.Length, Sha256 = Sha256(req.Output), Roads = 2_011_306, HouseNumbers = 10_172_140, Places = 119_895 };
    }

    BurnerStatus IDiscBurner.Status()
    {
        _burnerHangs?.Wait();
        return _noBurner ? throw new IOException("/Users/pat") : _burner.Count > 1 ? _burner.Dequeue() : _burner.Count == 1 ? _burner.Peek() : new(0);
    }

    Task IDiscBurner.BurnAsync(string image, IProgress<double?>? progress, CancellationToken ct)
    {
        _burned.Add(image);
        return _burn(ct);
    }

    /// <summary>Until the drives have been looked at from start to finish once more.</summary>
    Task LookedAgain()
    {
        int looks = _looks;
        return Until(() => _looks >= looks + 2);
    }

    static string Sha256(string path) => Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path)));

    static async Task Until(Func<bool> done)
    {
        for (var clock = System.Diagnostics.Stopwatch.StartNew(); !done(); await Task.Delay(5))
            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(20), "it didn't get there in 20 s");
    }

    string Image(string name = "Pat's disc.iso")
    {
        var path = _t.Sub(name);
        File.WriteAllBytes(path, _factory);
        return path;
    }

    static DiscCandidate FromImage(string path) => new(path, IsImage: true, 11175, 2004);

    async Task<CopyDiscStep> Copy(DiscCandidate source)
    {
        _session.Source = source;
        var step = new CopyDiscStep(_session);
        step.OnEnter();
        await Until(() => !step.IsBusy);
        return step;
    }

    static string[] InDiscsFolder() => !Directory.Exists(AppPaths.DiscsFolder) ? [] : [.. Directory.GetFiles(AppPaths.DiscsFolder).Select(f => Path.GetFileName(f)!)];
    string InLogAndReports()
    {
        var all = File.ReadAllText(AppLog.FilePath);
        if (Directory.Exists(ErrorReport.DefaultFolder))
            foreach (var zip in Directory.GetFiles(ErrorReport.DefaultFolder))
            {
                using var z = ZipFile.OpenRead(zip);
                all += string.Concat(z.Entries.Select(e => new StreamReader(e.Open()).ReadToEnd()));
            }
        return all;
    }

    // ---- Copy Disc ----

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task ACheckedCopyLetsTheOwnerGoOn(bool isImage)
    {
        var step = await Copy(isImage ? FromImage(Image()) : new DiscCandidate(Root, false, 11175, 2004));
        Assert.Equal((CopyPhase.Verified, true, !isImage), (step.Phase, step.CanGoNext, step.CanTakeOut));
        Assert.Contains("VY/VZ map disc, 2004 (number 11175)", step.Detail);
        Assert.Equal(_factory, File.ReadAllBytes(_session.Copy!.Path));
        Assert.Equal(_session.Copy, AppState.Load().UsableDiscCopy());      // and it's offered next time
        Assert.Single(InDiscsFolder());
    }

    [Fact]
    public async Task ACopyIsOnlyMadeOnceForEachDisc()
    {
        var image = Image();
        var step = await Copy(FromImage(image));
        int copies = 0;
        step.PropertyChanged += (_, e) => copies += e.PropertyName == nameof(step.Phase) && step.Phase == CopyPhase.Copying ? 1 : 0;
        step.OnEnter();
        Assert.Equal((CopyPhase.Verified, 0), (step.Phase, copies));

        File.SetLastWriteTimeUtc(image, DateTime.UtcNow.AddMinutes(5));     // it's another image now
        step.OnEnter();
        await Until(() => step.Phase == CopyPhase.Verified && copies == 1);
        _session.Source = new DiscCandidate(Root, false, 11175, 2004);
        step.OnEnter();
        await Until(() => step.Phase == CopyPhase.Verified && copies == 2);
        File.Delete(_session.Copy!.Path);
        step.OnEnter();
        await Until(() => step.Phase == CopyPhase.Verified && copies == 3);
        Assert.True(_session.Copy.IsThere);
    }

    [Fact]
    public async Task AnEarlierCopyIsUsedWithoutTheDisc()
    {
        await Copy(FromImage(Image()));
        _session.Source = null;
        _session.Copy = null;
        _session.UseSavedCopy();
        var step = new CopyDiscStep(_session);
        step.OnEnter();
        Assert.Equal((CopyPhase.Verified, true, false), (step.Phase, step.CanGoNext, step.CanTakeOut));
    }

    [Fact]
    public async Task AnEarlierCopyThatHasGoneIsntDone()
    {
        await Copy(FromImage(Image()));
        _session.UseSavedCopy();
        _session.Copy = _session.Copy! with { Warning = "We haven't seen this one." };
        var step = new CopyDiscStep(_session);
        step.OnEnter();
        Assert.Equal((CopyPhase.Verified, 100, true), (step.Phase, step.Percent, step.HasWarning));
        File.Delete(_session.Copy!.Path);
        step.OnEnter();
        Assert.Equal((CopyPhase.Failed, false, false), (step.Phase, step.CanGoNext, step.CanRetry));
        Assert.Equal((0, false), (step.Percent, step.HasWarning));
        Assert.Contains("Factory Maps", step.Status);
    }

    [Fact]
    public async Task AWarningAboutAnUnseenVersionIsShownAndKept()
    {
        var image = Image();
        var tools = _session.Tools with
        {
            Save = async (i, c, ct) => await SaveAsync(i, c, ct) with { Warning = "We haven't seen this one." },
        };
        var session = new DiscSession(_state, tools) { Source = FromImage(image) };
        var step = new CopyDiscStep(session);
        step.OnEnter();
        await Until(() => !step.IsBusy);
        Assert.Equal((CopyPhase.Verified, true, "We haven't seen this one."), (step.Phase, step.HasWarning, step.Warning));
        Assert.Equal("We haven't seen this one.", AppState.Load().DiscCopy!.Warning);
    }

    [Theory]
    [InlineData("damaged", true)]
    [InlineData("ours", false)]
    public async Task ARefusedDiscLeavesNothingAndOffersAReportWhenItHelps(string reason, bool report)
    {
        _refuse = image => DiscCheck.Read([EngineRunner.StderrPrefix + $"reading {image}", $$"""{"event": "result", "ok": false, "reason": "{{reason}}", "error": "Because.", "detail": "sector 5"}"""], 1);
        _session.Copy = new DiscCopyRecord(Image("another disc.iso"), 21373, 2012, "", 1, "");
        var step = await Copy(FromImage(Image()));
        Assert.Equal((CopyPhase.Failed, false, true, report, "Because."), (step.Phase, step.CanGoNext, step.CanRetry, step.HasReport, step.Status));
        Assert.Empty(InDiscsFolder());
        Assert.Null(_session.Copy);
        Assert.Null(AppState.Load().DiscCopy);
        Assert.Contains($"{reason}: sector 5", InLogAndReports());
        Assert.DoesNotContain("Pat", InLogAndReports());

        _refuse = null;
        step.StartCommand.Execute(null);
        await Until(() => step.IsSuccess);
        Assert.False(step.HasReport);
    }

    /// <summary>The first copy is still clearing up when the second one starts.</summary>
    [Fact]
    public async Task StopWorksAfterTryingAgainAtOnce()
    {
        int copies = 0;
        var session = new DiscSession(_state, _session.Tools with
        {
            Save = async (_, _, ct) =>
            {
                if (++copies == 2)
                    await Task.Delay(Timeout.Infinite, ct);
                return new DiscCheckResult { Error = "Because." };
            },
        })
        { Source = FromImage(Image()) };
        var step = new CopyDiscStep(session);
        step.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(step.Phase) && step.Phase == CopyPhase.Failed && copies == 1)
                step.StartCommand.Execute(null);
        };
        step.OnEnter();
        await Until(() => copies == 2);
        await Task.Delay(200);                                          // long enough for the first one to be over
        step.CancelCommand.Execute(null);
        await Until(() => !step.IsBusy);
        Assert.Equal(CopyPhase.Cancelled, step.Phase);
    }

    [Fact]
    public async Task AScratchedDiscOneTakenOutAndAFullDiskSaySo()
    {
        _drive = _ => new FakeDisc(_factory) { Scratched = [50] };
        var step = await Copy(new DiscCandidate(_t.Sub("taken out"), false, 11175, 2004));
        Assert.Equal(CopyPhase.Failed, step.Phase);
        Assert.Contains("taken out", step.Status);

        step = await Copy(new DiscCandidate(_t.Path, false, 11175, 2004));
        Assert.Contains("Wipe it clean", step.Status);

        _drive = _ => throw new IOException("No space left on device : '/a/b.partial'", OperatingSystem.IsWindows() ? unchecked((int)0x80070070) : 28);
        step = await Copy(new DiscCandidate(_t.Path, false, 11175, 2004));
        Assert.Equal("The disk is full. Free some space and try again.", step.Status);
        await Until(() => InDiscsFolder().Length == 0);
    }

    [Fact]
    public async Task AStoppedCopyIsThrownAway()
    {
        using var stuck = new ManualResetEventSlim();
        _drive = _ => new FakeDisc(_factory) { OnRead = at => { if (at > 0) stuck.Wait(); } };
        _session.Source = new DiscCandidate(Root, false, 11175, 2004);
        var step = new CopyDiscStep(_session);
        step.OnEnter();
        Assert.Equal((CopyPhase.Copying, true, false), (step.Phase, step.IsWorking, step.CanGoNext));
        Assert.False(step.StartCommand.CanExecute(null));
        await Until(() => InDiscsFolder().Length == 1);
        step.CancelCommand.Execute(null);
        await Until(() => step.Phase == CopyPhase.Cancelled);       // though the drive is still stuck
        Assert.True(step.CanRetry);
        stuck.Set();
        await Until(() => InDiscsFolder().Length == 0);
        Assert.Null(AppState.Load().DiscCopy);

        _drive = _ => new FakeDisc(_factory);
        step.StartCommand.Execute(null);
        await Until(() => step.IsSuccess);
    }

    /// <summary>The engine is killed halfway through writing its own unfinished file.</summary>
    [Fact]
    public async Task StoppingTheCheckLeavesNothingEither()
    {
        var checking = new TaskCompletionSource();
        var session = new DiscSession(_state, _session.Tools with
        {
            Save = async (_, copy, ct) =>
            {
                File.WriteAllText(copy + ".partial", "half");
                checking.SetResult();
                await Task.Delay(Timeout.Infinite, ct);
                return new DiscCheckResult();
            },
        })
        { Source = FromImage(Image()) };
        var step = new CopyDiscStep(session);
        step.OnEnter();
        await checking.Task;
        Assert.Equal(CopyPhase.Checking, step.Phase);
        step.CancelCommand.Execute(null);
        await Until(() => step.Phase == CopyPhase.Cancelled);
        Assert.Empty(InDiscsFolder());
    }

    [Fact]
    public async Task ACopyThatCantBeKeptAnywhereIsAProblemNotADeadEnd()
    {
        File.WriteAllText(AppPaths.DiscsFolder, "a file where the folder should be");
        try
        {
            var step = await Copy(FromImage(Image()));
            Assert.Equal((CopyPhase.Failed, true, false), (step.Phase, step.CanRetry, step.IsWorking));
        }
        finally
        {
            File.Delete(AppPaths.DiscsFolder);
        }
    }

    [Fact]
    public async Task WhatACrashLeftIsClearedAndOtherCopiesAreKept()
    {
        Directory.CreateDirectory(AppPaths.DiscsFolder);
        File.WriteAllText(Path.Combine(AppPaths.DiscsFolder, "old.partial"), "half");
        File.WriteAllText(Path.Combine(AppPaths.DiscsFolder, "21373-abcdef12.iso"), "another car's");
        await Copy(FromImage(Image()));
        Assert.Equal(["11175-" + _session.Copy!.Sha256[..8] + ".iso", "21373-abcdef12.iso"], InDiscsFolder().Order());
    }

    // ---- Build Maps ----

    async Task<BuildDiscStep> ReadyToBuild()
    {
        await Copy(FromImage(Image()));
        _session.Osm = [new OsmExtract(_t.Sub("au.osm.pbf"), "australia-261230.osm.pbf", new DateOnly(2026, 12, 30), 1, null, DateTime.UtcNow, "")];
        _session.Gnaf = new GnafData(_t.Sub("g.zip"), "g-naf_nov26_allstates.zip", "", 1, null, DateTime.UtcNow);
        var step = new BuildDiscStep(_session);
        step.OnEnter();
        return step;
    }

    static async Task Run(BuildDiscStep step)
    {
        step.StartCommand.Execute(null);
        await Until(() => !step.IsBusy);
    }

    [Fact]
    public async Task ABuildGivesAnImageAndRemembersWhatItCameFrom()
    {
        var step = await ReadyToBuild();
        Assert.Equal((BuildPhase.Ready, true, false), (step.Phase, step.ShowStart, step.CanGoNext));
        Assert.Equal(["Factory Disc", "Maps", "House Numbers"], step.Summary.Select(r => r.Label));
        await Run(step);
        Assert.Equal((BuildPhase.Done, true), (step.Phase, step.CanGoNext));
        Assert.Contains($"{2_011_306:N0} roads, {10_172_140:N0} house numbers and {119_895:N0} places", step.Detail);
        var req = Assert.Single(_builds);
        Assert.Equal((_session.Copy!.Path, _session.Gnaf!.Path, AppPaths.DiscBuildOutput), (req.FactoryImage, req.Addresses, req.Output));
        Assert.NotEqual(AppPaths.BuildWorkFolder, req.WorkFolder);

        var later = new BuildDiscStep(_session);
        later.OnEnter();
        Assert.Equal((BuildPhase.Done, _session.State.DiscBuild), (later.Phase, _session.Build));
    }

    [Fact]
    public async Task ABuildFromOtherChoicesIsntOffered()
    {
        var step = await ReadyToBuild();
        await Run(step);
        var gnaf = _session.Gnaf;
        _session.Gnaf = null;
        step.OnEnter();
        Assert.Equal((BuildPhase.Ready, false, null), (step.Phase, step.CanGoNext, _session.Build));
        _session.Gnaf = gnaf;
        step.OnEnter();
        Assert.Equal(BuildPhase.Done, step.Phase);
        _session.Copy = _session.Copy! with { Sha256 = "another disc" };
        step.OnEnter();
        Assert.Equal((BuildPhase.Ready, null), (step.Phase, _session.Build));
    }

    /// <summary>Geofabrik's own name for its newest file is always the same.</summary>
    [Fact]
    public async Task ANewerFileWithTheSameNameNeedsANewBuild()
    {
        var step = await ReadyToBuild();
        await Run(step);
        _session.Osm = [_session.Osm![0] with { AddedUtc = DateTime.UtcNow.AddDays(1) }];
        step.OnEnter();
        Assert.Equal((BuildPhase.Ready, null), (step.Phase, _session.Build));
        await Run(step);
        _session.Gnaf = _session.Gnaf! with { AddedUtc = DateTime.UtcNow.AddDays(1) };
        step.OnEnter();
        Assert.Equal(BuildPhase.Ready, step.Phase);
        Assert.DoesNotContain("g-naf", InLogAndReports());
        Assert.DoesNotContain("osm.pbf", InLogAndReports());
    }

    /// <summary>Python's own errors name the file, and a file of the owner's own keeps its name.</summary>
    [Fact]
    public async Task AFailedBuildOrCopyNamesNoFiles()
    {
        var image = _t.Sub("Pat Lee", "Pat's disc.cue");
        Directory.CreateDirectory(Path.GetDirectoryName(image)!);
        File.WriteAllBytes(image, _factory);
        var bin = Path.ChangeExtension(image, ".bin");
        _refuse = _ => new DiscCheckResult { Error = "Because.", Reason = $"failed: {bin}", WorthReporting = true, Log = [$"reading {bin}", "then Pat's disc.bin"] };
        await Copy(FromImage(image));
        NoneAreNamed("failed: %IMAGE%.bin");

        _refuse = null;
        ErrorReport.DefaultFolder = _t.Sub("more reports");             // they're named to the second
        var step = await ReadyToBuild();
        _session.Osm = [_session.Osm![0] with { Path = _t.Sub("Pat's map.osm.pbf"), FileName = "Pat's map.osm.pbf" }];
        step.OnEnter();
        var said = $"PermissionError: '{_session.Osm[0].Path}', {_session.Gnaf!.Path}, {_session.Copy!.Path}";
        _build = _ => Task.FromResult<DiscBuildResult?>(new DiscBuildResult { Error = "It can't be read.", Reason = said, Log = [said] });
        await Run(step);
        Assert.Equal((BuildPhase.Failed, true), (step.Phase, step.HasReport));
        NoneAreNamed("PermissionError");

        void NoneAreNamed(string but)
        {
            var all = InLogAndReports();
            Assert.Contains(but, all);
            foreach (var name in new[] { "Pat's", "Pat Lee", "g.zip", _t.Path })
                Assert.DoesNotContain(name, all);
        }
    }

    [Fact]
    public async Task BuildAgainSaysWhatsMissing()
    {
        var step = await ReadyToBuild();
        await Run(step);
        File.Delete(_session.Copy!.Path);
        step.StartCommand.Execute(null);
        Assert.Equal((BuildPhase.Blocked, true), (step.Phase, step.HasWarning));
        Assert.Single(_builds);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task AFailedOrStoppedBuildLeavesNothingToSave(bool stopped)
    {
        var step = await ReadyToBuild();
        await Run(step);
        _build = async ct =>
        {
            Assert.False(File.Exists(AppPaths.DiscBuildOutput));        // nor the old one
            if (stopped)
                await Task.Delay(Timeout.Infinite, ct);
            return new DiscBuildResult { Error = "The disk is full.", FailedStage = "Laying out the disc", Reason = "OSError: 28" };
        };
        step.StartCommand.Execute(null);
        Assert.Equal((BuildPhase.Building, true, false), (step.Phase, step.IsWorking, step.CanGoNext));
        await Until(() => _builds.Count == 2);
        if (stopped)
            step.CancelCommand.Execute(null);
        await Until(() => !step.IsBusy);
        Assert.Equal((stopped ? BuildPhase.Cancelled : BuildPhase.Failed, false, !stopped), (step.Phase, step.CanGoNext, step.HasReport));
        Assert.Equal((null, null), (_session.Build, AppState.Load().DiscBuild));
        Assert.False(new SaveDiscStep(_session).SaveCommand.CanExecute(null));
        if (!stopped)
            Assert.Contains("“Laying out the disc”: The disk is full.", step.Status);
        step.OnEnter();
        Assert.Equal(BuildPhase.Ready, step.Phase);
    }

    [Fact]
    public async Task ABuildNeedsTheCopyAndTheMaps()
    {
        var step = await ReadyToBuild();
        var osm = _session.Osm;
        _session.Osm = null;
        step.OnEnter();
        Assert.Equal((BuildPhase.Blocked, false, true), (step.Phase, step.StartCommand.CanExecute(null), step.HasWarning));
        _session.Osm = osm;
        step.OnEnter();
        Assert.Equal(BuildPhase.Ready, step.Phase);
        File.Delete(_session.Copy!.Path);
        step.StartCommand.Execute(null);                                // it went while the page was open
        Assert.Equal(BuildPhase.Blocked, step.Phase);
        step = new BuildDiscStep(_session);
        step.OnEnter();
        Assert.Equal(BuildPhase.Blocked, step.Phase);
        Assert.Empty(_builds);
    }

    // ---- Save Disc ----

    async Task<SaveDiscStep> ReadyToSave()
    {
        await Run(await ReadyToBuild());
        var step = new SaveDiscStep(_session) { IsCurrent = true };
        step.OnEnter();
        await step.LookAsync();
        return step;
    }

    [Fact]
    public async Task ASavedImageIsTheNewDisc()
    {
        var step = await ReadyToSave();
        var path = _t.File("new.iso", "an older one, which the dialog asked about");
        await step.SaveAsync(path);
        Assert.Equal((SavePhase.Done, true), (step.Phase, step.IsFinished));
        Assert.Equal(_new, File.ReadAllBytes(path));
        Assert.Empty(Directory.GetFiles(_t.Path, "*.partial"));
        Assert.Contains("image", step.Result);
        step.AgainCommand.Execute(null);
        await step.SaveAsync(_t.Sub("second.iso"));
        Assert.Equal(_new, File.ReadAllBytes(_t.Sub("second.iso")));
    }

    [Theory]
    [InlineData("Pat's disc.iso")]          // the one that was chosen
    [InlineData("PAT'S DISC.ISO")]
    [InlineData("a copy.iso")]
    public async Task TheFactoryDiscsImageIsNeverReplaced(string name)
    {
        var step = await ReadyToSave();
        var path = Image(name);
        await step.SaveAsync(path);
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Contains("factory disc's image", step.Error);
        Assert.Equal(_factory, File.ReadAllBytes(path));
    }

    /// <summary>The disc's data is in the .bin beside the .cue that was chosen, or the copy was made in an earlier run.</summary>
    [Fact]
    public async Task OnlyAnIsoIsEverReplaced()
    {
        var step = await ReadyToSave();
        var bin = _t.File("disc.bin", "a disc");
        await step.SaveAsync(bin);
        Assert.Equal((SavePhase.Failed, "a disc"), (step.Phase, File.ReadAllText(bin)));
        step.AgainCommand.Execute(null);
        await step.SaveAsync(_t.Sub("new.img"));
        Assert.Equal(SavePhase.Done, step.Phase);
    }

    /// <summary>A .bin of the factory disc isn't the same as OpenLion's copy of it, byte for byte.</summary>
    [Fact]
    public async Task NorIsTheChosenImageInAnotherFormat()
    {
        var step = await ReadyToSave();
        var bin = _t.File("disc.bin", "the same disc, with whole sectors");
        _session.Source = FromImage(bin);
        await step.SaveAsync(bin);
        Assert.Equal((SavePhase.Failed, "the same disc, with whole sectors"), (step.Phase, File.ReadAllText(bin)));
    }

    [Fact]
    public async Task ADamagedBuildIsntSaved()
    {
        var step = await ReadyToSave();
        var broken = _new.ToArray();
        broken[5000] ^= 1;
        File.WriteAllBytes(AppPaths.DiscBuildOutput, broken);
        var path = _t.File("new.iso", "older");
        await step.SaveAsync(path);
        Assert.Equal((SavePhase.Failed, "older"), (step.Phase, File.ReadAllText(path)));
        Assert.Contains("build it again", step.Error);
        Assert.Empty(Directory.GetFiles(_t.Path, "*.partial"));
    }

    [Fact]
    public async Task AFolderThatCantBeWrittenToIsAProblemNotACrash()
    {
        var step = await ReadyToSave();
        await step.SaveAsync(_t.Sub("gone", "Pat.iso"));
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.DoesNotContain("Pat", InLogAndReports());
        step.OnLeave();
        step.OnEnter();
        Assert.Equal(SavePhase.Choosing, step.Phase);
    }

    /// <summary>Stopped, or closed, on a slow USB stick.</summary>
    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task AStoppedSaveLeavesNothing(bool closing)
    {
        var step = await ReadyToSave();
        using (var big = File.OpenWrite(AppPaths.DiscBuildOutput))
            big.SetLength(400_000_000);                                  // takes a moment to save
        var path = _t.File("new.iso", "older");
        var save = step.SaveAsync(path);
        Assert.True(step.CanStop);
        if (closing)
            step.OnClosing();
        else
            step.StopCommand.Execute(null);
        if (closing)
            Assert.Empty(Directory.GetFiles(_t.Path, "*.partial"));     // before OpenLion is gone
        await save;
        Assert.Equal((SavePhase.Failed, "Stopped. Nothing was saved."), (step.Phase, step.Error));
        Assert.Equal("older", File.ReadAllText(path));
        Assert.Empty(Directory.GetFiles(_t.Path, "*.partial"));
    }

    // ---- burning ----

    async Task<SaveDiscStep> ReadyToBurn(params BurnerStatus[] later)
    {
        _burner = new([BlankCd, .. later]);
        var step = await ReadyToSave();
        return step;
    }

    /// <summary>A burned CD turns up in the drive.</summary>
    void Burns(byte[] content) => _burn = _ =>
    {
        var factory = _drive;
        _inDrives.Add(new MapDisc("/Volumes/NAV_DB 1", 11175, 2027));
        _drive = root => root.EndsWith(" 1") ? new FakeDisc(content) : factory(root);
        return Task.CompletedTask;
    };

    [Fact]
    public async Task ABurnedDiscIsReadBackBeforeItsDone()
    {
        _inDrives.Add(Inserted);                                        // the factory disc, in another drive
        var step = await ReadyToBurn();
        Assert.True(step.HasBurner && step.CanBurn);
        Burns(_new);
        await step.BurnAsync();
        Assert.Equal((SavePhase.Done, true), (step.Phase, step.IsFinished));
        Assert.Equal([AppPaths.DiscBuildOutput], _burned);
        Assert.Contains("read back and matches", step.Result);
    }

    [Fact]
    public async Task ADiscThatIsntTheSameIsntDone()
    {
        var step = await ReadyToBurn();
        var wrong = _new.ToArray();
        wrong[^1] ^= 1;
        Burns(wrong);
        await step.BurnAsync();
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Contains("don't use it", step.Error);
    }

    [Fact]
    public async Task OnlyABlankCdIsEverWrittenTo()
    {
        var step = await ReadyToBurn(BlankCd with { IsBlank = false });     // swapped since the page last looked
        Assert.True(step.CanBurn);
        await step.BurnAsync();
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Contains("isn't blank", step.Error);
        Assert.Contains("Nothing was written", step.Error);
        Assert.Empty(_burned);

        step.AgainCommand.Execute(null);
        await step.LookAsync();
        Assert.Equal((true, false), (step.HasBurner, step.CanBurn));
        await step.BurnAsync();
        Assert.Empty(_burned);
    }

    [Fact]
    public async Task ADamagedBuildIsntBurned()
    {
        var step = await ReadyToBurn();
        File.AppendAllText(AppPaths.DiscBuildOutput, "x");
        await step.BurnAsync();
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Empty(_burned);
    }

    [Theory]
    [InlineData(true, "still blank")]
    [InlineData(false, "spoiled")]
    public async Task AFailedBurnSaysWhetherTheCdIsSpoiled(bool stillBlank, string says)
    {
        var step = await ReadyToBurn(BlankCd, BlankCd with { IsBlank = stillBlank });
        _burn = _ => throw new DiscException("macOS couldn't burn the CD (error 1).");
        await step.BurnAsync();
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Contains(says, step.Error);
    }

    /// <summary>An unplugged burner mustn't leave the owner stuck on the page.</summary>
    [Theory]
    [InlineData(true, "still blank")]
    [InlineData(false, "spoiled")]
    public async Task ABurnCanBeStopped(bool stillBlank, string says)
    {
        var step = await ReadyToBurn(BlankCd, BlankCd with { IsBlank = stillBlank });
        _burn = ct => Task.Delay(Timeout.Infinite, ct);
        var burn = step.BurnAsync();
        await Until(() => _burned.Count == 1);
        Assert.Equal((true, true), (step.IsBurning, step.IsWorking));
        step.StopCommand.Execute(null);
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.StartsWith("Stopped.", step.Error);
        Assert.Contains(says, step.Error);
    }

    /// <summary>Even while the burner doesn't answer.</summary>
    [Fact]
    public async Task StoppingBeforeTheBurnWritesNothing()
    {
        var step = await ReadyToBurn();
        using var hangs = _burnerHangs = new ManualResetEventSlim();
        var burn = step.BurnAsync();
        Assert.Equal((true, false), (step.CanStop, step.IsWriting));
        step.StopCommand.Execute(null);
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        hangs.Set();
        Assert.Empty(_burned);
        Assert.Equal("Stopped. Nothing was written.", step.Error);
    }

    /// <summary>It was unplugged, so nobody can say that the CD is blank.</summary>
    [Fact]
    public async Task ABurnerThatDoesntAnswerAfterwardsCountsAsSpoiled()
    {
        var step = await ReadyToBurn();
        _burn = _ =>
        {
            _noBurner = true;
            throw new IOException("/Users/pat/new-disc.iso");
        };
        await step.BurnAsync();
        Assert.Equal(SavePhase.Failed, step.Phase);
        Assert.Contains("spoiled", step.Error);
        Assert.DoesNotContain("Nothing was written", step.Error);
        Assert.DoesNotContain("pat", InLogAndReports());
    }

    [Fact]
    public async Task ClosingWarnsThatTheCdIsSpoiledAndEndsTheBurn()
    {
        var step = await ReadyToBurn();
        _burn = ct => Task.Delay(Timeout.Infinite, ct);
        var burn = step.BurnAsync();
        await Until(() => step.IsWriting && _burned.Count == 1);
        Assert.Contains("spoiled", step.CloseWarning);
        step.OnClosing();
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.False(step.IsWriting);
        Assert.DoesNotContain("spoiled", step.CloseWarning);
    }

    /// <summary>The factory disc comes out of the other drive, and the new one turns up under the same name.</summary>
    [Fact]
    public async Task ANewDiscInTheFactoryDiscsPlaceIsNoticed()
    {
        _inDrives.Add(Inserted);
        var step = await ReadyToBurn();
        var burn = step.BurnAsync();
        await Until(() => step.IsComparing);
        _inDrives.Clear();
        await LookedAgain();
        _drive = _ => new FakeDisc(_new);
        _inDrives.Add(Inserted);
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(SavePhase.Done, step.Phase);
    }

    /// <summary>It was put in by mistake, or its drive didn't answer for a moment. The new CD may be perfectly good.</summary>
    [Fact]
    public async Task TheFactoryDiscIsntTakenForABadNewOne()
    {
        var step = await ReadyToBurn();
        _drive = _ => new FakeDisc(_factory);
        var burn = step.BurnAsync();
        await Until(() => step.IsComparing);
        _inDrives.Add(Inserted);
        await LookedAgain();
        await LookedAgain();
        Assert.True(step.IsComparing);
        _drive = root => new FakeDisc(root == Root ? _factory : _new);
        _inDrives.Add(Inserted with { Root = "/Volumes/NAV_DB 1" });
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(SavePhase.Done, step.Phase);
    }

    [Fact]
    public async Task ReadingBackCanBeStoppedButIsntDoneThen()
    {
        var step = await ReadyToBurn();
        var burn = step.BurnAsync();                                    // the CD never turns up
        await Until(() => step.IsComparing);
        Assert.Equal((true, false), (step.IsWorking, step.CanBurn));
        Assert.Contains("isn't checked", step.CloseWarning);
        step.StopCommand.Execute(null);
        await burn.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal((SavePhase.Failed, false), (step.Phase, step.IsFinished));
        Assert.Contains("wasn't checked", step.Error);
    }

    [Fact]
    public async Task WithoutABurnerThereIsOnlySaving()
    {
        var step = await ReadyToSave();
        Assert.Equal((false, true, false, true), (step.HasBurner, step.OffersBurner, step.CanBurn, step.SaveCommand.CanExecute(null)));

        var windows = new SaveDiscStep(new DiscSession(_state, _session.Tools with { Burner = null }) { Build = _session.Build });
        windows.OnEnter();
        Assert.Equal((false, false, false, true), (windows.HasBurner, windows.OffersBurner, windows.CanBurn, windows.SaveCommand.CanExecute(null)));
        await windows.SaveAsync(_t.Sub("new.iso"));
        Assert.Equal(SavePhase.Done, windows.Phase);
    }
}
