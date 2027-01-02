using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Flow;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>The wizard's state machines (ViewModels/Flows.cs), their doc, and the view models run headless.</summary>
[Collection("state.json")]       // one saved-settings file: classes that use it take turns
public partial class AppFlowTests
{
    internal static string RepoRoot()
    {
        for (var d = new DirectoryInfo(AppContext.BaseDirectory); d is not null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, "docs", "reference", "manifest_sha256.tsv")))
                return d.FullName;
        throw new DirectoryNotFoundException("repository root not found");
    }

    public static TheoryData<string> FlowNames() => [.. Flows.All.Select(f => f.Name)];
    static IStateFlow Flow(string name) => Flows.All.Single(f => f.Name == name);

    [Theory]
    [MemberData(nameof(FlowNames))]
    public void EveryStateIsReachable(string name) => Assert.Empty(Flow(name).Unreachable);

    [Theory]
    [MemberData(nameof(FlowNames))]
    public void NoStateIsADeadEnd(string name) => Assert.Empty(Flow(name).Terminal); // the user can always go on

    // ---- the doc ----

    const string DocPath = "docs/28_app_states.md";

    static string Doc()
    {
        var sb = new StringBuilder();
        sb.Append("""
            # 28. App states

            Generated from [`app/src/OpenLion/ViewModels/Flows.cs`](../app/src/OpenLion/ViewModels/Flows.cs) by
            `AppFlowTests`: don't edit it by hand. After changing a flow, run the app tests with `OPENLION_UPDATE_DOCS=1`
            to rewrite it; without that, the tests fail while it's out of date.

            Each machine below is the table the app runs from. Every move is written to `app.log` as
            `state: <machine> <from> -> <to>`, and every step change as `state: wizard <step> -> <step>`, so a log
            reads as one timeline. A move a table doesn't list is still made (the app never stops the user over it)
            but is logged as `UNDECLARED`, which is a bug to fix here or in the step.

            Not machines, on purpose: what a download row shows (nothing yet / latest / newer online / couldn't
            check) is worked out from what's on disk and what the last check found, so it can't get out of step; and
            the engine's build stages are the ordered `STAGES` list in `openlion/make_card.py`.

            """).Append('\n');
        foreach (var f in Flows.All)
        {
            sb.Append($"## {f.Name}\n\n{f.Description}\n\n");
            if (f.Name == "activity")
                sb.Append("Logged as `osm`, `speed`, `gnaf` and `voice`, one for each step that runs it.\n\n");
            sb.Append("```mermaid\n").Append(f.ToMermaid()).Append("```\n\n");
        }
        // The raw string above takes this file's line endings, which are CRLF in a Windows checkout.
        return sb.ToString().ReplaceLineEndings("\n").TrimEnd() + "\n";
    }

    [Fact]
    public void StatesDocIsUpToDate()
    {
        var path = Path.Combine(RepoRoot(), DocPath);
        var want = Doc();
        if (Environment.GetEnvironmentVariable("OPENLION_UPDATE_DOCS") == "1")
            File.WriteAllText(path, want);
        Assert.True(File.Exists(path) && File.ReadAllText(path).ReplaceLineEndings("\n") == want,
            $"{DocPath} is out of date: run the tests with OPENLION_UPDATE_DOCS=1 to regenerate it.");
    }

    // ---- the machine itself ----

    [Fact]
    public void UndeclaredMovesAreLoggedButStillMade()
    {
        var log = new List<string>();
        var m = new StateMachine<CopyPhase>(Flows.Copy, "copy", log.Add);
        Assert.True(m.Move(CopyPhase.Copying, "start"));
        Assert.True(m.Move(CopyPhase.Verified)); // Copying -> Verified skips the check: not in the table
        Assert.False(m.Move(CopyPhase.Verified)); // already there
        Assert.Equal(CopyPhase.Verified, m.State);
        Assert.Equal(["state: copy Waiting -> Copying: start", "state: copy Copying -> Verified (UNDECLARED)"], log);
    }

    // ---- Activity: the download steps' shared lifecycle ----

    [Fact]
    public void ActivityRunsItsFlow()
    {
        var a = new Activity("test");
        var ct = a.Begin("Downloading…");
        Assert.True(a.IsBusy);
        Assert.False(ct.IsCancellationRequested);
        a.Report(42, "4 of 10 MB");
        Assert.Equal((42.0, false, "4 of 10 MB"), (a.Percent, a.IsIndeterminate, a.Detail));
        a.Report(null, "", "Checking the file…");
        Assert.True(a.IsIndeterminate);
        Assert.Equal("Checking the file…", a.Status);

        a.Cancel();
        Assert.True(ct.IsCancellationRequested);
        a.Stop("Stopped. It picks up where it left off.");
        Assert.Equal(ActivityState.Stopped, a.State);
        Assert.True(a.HasNotice);
        Assert.False(a.HasError); // stopping isn't failing
        Assert.Equal("", a.Status);

        a.Begin("Again");
        Assert.False(a.HasNotice);
        a.Fail("No space");
        Assert.Equal((ActivityState.Failed, "No space", false), (a.State, a.Error, a.IsBusy));
        a.Dismiss();
        Assert.Equal((ActivityState.Idle, ""), (a.State, a.Error));
    }

    [Fact]
    public void ActivityNeverStaysBusyAfterAnUnexpectedError()
    {
        var a = new Activity("test");
        a.Begin("Downloading…");
        a.Settle(); // a finally block after an exception nobody caught
        Assert.Equal(ActivityState.Idle, a.State);
        a.Settle(); // and does nothing otherwise
        Assert.Equal(ActivityState.Idle, a.State);
    }

    [Fact]
    public void OnlyOneCheckRunsAtATime()
    {
        var a = new Activity("test");
        a.Fail("old error");
        Assert.True(a.BeginCheck());
        Assert.False(a.HasError); // checking again clears it
        Assert.False(a.BeginCheck());
        a.EndCheck();
        Assert.True(a.BeginCheck());
    }

    // ---- the wizard, headless ----

    readonly List<DriveSnapshot> _drives = [];

    static readonly DriveSnapshot FactoryCard = new()
    {
        Root = @"E:\",
        VolumeGuidPath = "card",
        VolumeSerial = 0xFAC7_0001,
        FileSystem = "FAT32",
        IsRemovable = true,
        HasNavigationFolder = true,
    };

    Action _slowDrive = () => { };

    readonly List<MapDisc> _discs = [];

    MainViewModel Wizard() => new(() => { _slowDrive(); return [.. _drives]; }, new DiscTools { ReadDiscs = () => [.. _discs] });

    /// <summary>A wizard on the Factory Maps page, once it has found what's in the drives.</summary>
    async Task<MainViewModel> WizardAtFactoryMaps(params DriveSnapshot[] drives)
    {
        _drives.AddRange(drives);
        var vm = Wizard();
        vm.Steps.OfType<WelcomeStep>().Single().Accepted = true;
        vm.NextCommand.Execute(null);
        await Look(vm);
        return vm;
    }

    /// <summary>Looks at the drives, as Factory Maps does every 2 s, or waits for the look that's under way.</summary>
    static Task Look(MainViewModel vm) => ((FactoryMapsStep)vm.Current).LookAsync();

    static async Task Until(Func<bool> done)
    {
        for (var clock = System.Diagnostics.Stopwatch.StartNew(); !done(); await Task.Delay(10))
            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(20), "it didn't get there in 20 s");
    }

    /// <summary>A factory card copied in an earlier run.</summary>
    static void SaveCopy(TempDir t)
    {
        t.FactoryCopy("copy");
        new AppState
        {
            Factory = new FactoryCardRecord { Label = "", VolumeSerial = FactoryCard.VolumeSerial, CopyVerified = true },
            FactoryCopyPath = t.Sub("copy"),
        }.Save();
    }

    /// <summary>A step that's checking already doesn't go online when it opens.</summary>
    static void PretendToCheckOnline(ActivityStep step) =>
        ((Activity)typeof(ActivityStep).GetProperty("Activity", BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(step)!).BeginCheck();

    static IEnumerable<string> Titles(MainViewModel vm) => vm.Steps.Select(s => s.Title);
    static readonly string[] CardSteps =
        ["Welcome", "Factory Maps", "Copy Card", "Maps", "Speed Limits", "Road Warnings", "House Numbers", "Voice", "Build Maps", "Write Card"];

    [Fact]
    public void WizardStartsAtWelcomeAndWaitsForTheWarning()
    {
        var vm = Wizard();
        var welcome = Assert.IsType<WelcomeStep>(vm.Current);
        Assert.False(vm.NextCommand.CanExecute(null));
        Assert.False(vm.BackCommand.CanExecute(null));
        Assert.Equal((false, true, "Tick the box to continue."), (vm.HasBack, vm.HasNext, vm.NextHint));
        welcome.Accepted = true;
        Assert.Equal("", vm.NextHint);
        Assert.True(vm.NextCommand.CanExecute(null));
        vm.NextCommand.Execute(null);
        Assert.IsType<FactoryMapsStep>(vm.Current);
        Assert.True(vm.HasBack);
        Assert.Equal(("✓", "Welcome, done"), (vm.Steps[0].Marker, vm.Steps[0].Progress));
        Assert.Equal(("", "Factory Maps, current step"), (vm.Steps[1].Marker, vm.Steps[1].Progress));
        vm.BackCommand.Execute(null);
        Assert.Equal(("", "Welcome, current step"), (vm.Steps[0].Marker, vm.Steps[0].Progress));
        Assert.Equal(("", "Factory Maps"), (vm.Steps[1].Marker, vm.Steps[1].Progress));
        vm.NextCommand.Execute(null);
        Assert.Contains("state: wizard Welcome -> Factory Maps", File.ReadAllText(AppLog.FilePath));
    }

    [Fact]
    public async Task ListHoldsOnlyTheOpeningStepsUntilSomethingIsFound()
    {
        var vm = await WizardAtFactoryMaps();
        Assert.Equal(["Welcome", "Factory Maps"], Titles(vm));
        // Next stays in sight, greyed out: this isn't the end
        Assert.Equal((true, false, "Insert your factory card or map disc, or choose a disc image, to continue."), (vm.HasNext, vm.NextCommand.CanExecute(null), vm.NextHint));
    }

    [Fact]
    public async Task CardBringsItsStepsAndTakesThemWithIt()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        Assert.Equal(CardSteps, Titles(vm));
        Assert.Equal(["Maps: What to Include", "Build Maps: Your New Card"],
            vm.Steps.Where(s => s.HasSection).Select(s => $"{s.Title}: {s.Section}"));
        Assert.DoesNotContain(vm.Steps, s => s.IsFinished);     // no Quit button before the card is written
        var steps = vm.Steps.Skip(2).ToList();
        int drawn = 0;
        vm.PropertyChanged += (_, e) => drawn += e.PropertyName == nameof(vm.Steps) ? 1 : 0;

        _drives.Clear();
        await Look(vm);
        Assert.IsType<FactoryMapsStep>(vm.Current);
        Assert.Equal(1, drawn);

        _drives.Add(FactoryCard);
        await Look(vm);
        Assert.Equal(steps, vm.Steps.Skip(2));                  // the same ones, with what was chosen on them
    }

    [Fact]
    public async Task NextCopiesTheChosenCard()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        vm.NextCommand.Execute(null);
        var copy = Assert.IsType<CopyCardStep>(vm.Current);
        copy.CancelCommand.Execute(null);                       // before it reads anything
        Assert.Contains($"({FactoryCard.DisplayRoot})", copy.Status);
        await Until(() => copy.Phase == CopyPhase.Cancelled);
    }

    /// <summary>Two cards without a serial look the same to OpenLion, so each time one is chosen it's copied.</summary>
    [Fact]
    public async Task ACardChosenAgainIsAChoiceOfItsOwn()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        var chosen = ((CardCandidate)((FactoryMapsStep)vm.Current).Selected!).Drive;
        vm.NextCommand.Execute(null);
        var copy = (CopyCardStep)vm.Current;
        copy.CancelCommand.Execute(null);
        await Until(() => copy.Phase == CopyPhase.Cancelled);
        Assert.Equal(chosen, copy.Card);
        Assert.NotSame(chosen, copy.Card);
    }

    [Fact]
    public async Task ListIsOnlyDrawnAgainWhenItChanges()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        int drawn = 0;
        vm.PropertyChanged += (_, e) => drawn += e.PropertyName == nameof(vm.Steps) ? 1 : 0;
        var step = (FactoryMapsStep)vm.Current;
        step.Candidates.CollectionChanged += (_, _) => step.Selected = step.Candidates.Count == 0 ? null : step.Selected;   // as the window's list does
        var before = step.Candidates[0];
        _drives[0] = FactoryCard with { FreeBytes = 1 };     // so the page's own list is made again
        await Look(vm);
        Assert.NotSame(before, step.Candidates.Single());
        Assert.Equal(0, drawn);
    }

    [Fact]
    public async Task WithTwoCardsTheListWaitsForAChoice()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard, FactoryCard with { VolumeGuidPath = "other" });
        var step = (FactoryMapsStep)vm.Current;
        Assert.Equal((2, "Choose your factory maps to continue."), (vm.Steps.Count, vm.NextHint));
        step.Selected = step.Candidates[1];
        Assert.Equal(CardSteps, Titles(vm));
    }

    static readonly string[] DiscSteps = ["Welcome", "Factory Maps", "Copy Disc", "Maps", "House Numbers", "Build Maps", "Save Disc"];

    [Fact]
    public async Task DiscBringsItsOwnSteps()
    {
        _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
        var vm = await WizardAtFactoryMaps();
        Assert.Equal(DiscSteps, Titles(vm));
        Assert.Equal(["Maps: What to Include", "Build Maps: Your New Disc"],
            vm.Steps.Where(s => s.HasSection).Select(s => $"{s.Title}: {s.Section}"));
        Assert.Equal((true, true, ""), (vm.HasNext, vm.NextCommand.CanExecute(null), vm.NextHint));
    }

    [Fact]
    public async Task ACardPulledOutBesideADiscKeepsItsChoices()
    {
        _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
        var vm = await WizardAtFactoryMaps(FactoryCard);
        var maps = (FactoryMapsStep)vm.Current;
        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Card);
        var steps = vm.Steps.Skip(2).ToList();
        _drives.Clear();
        await Look(vm);
        Assert.Equal(DiscSteps, Titles(vm));                    // the disc is alone now
        _drives.Add(FactoryCard);
        await Look(vm);
        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Card);
        Assert.Equal(steps, vm.Steps.Skip(2));
    }

    [Fact]
    public async Task APageTakenOffTheScreenDoesntTakeTheStepsWithIt()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        var maps = (FactoryMapsStep)vm.Current;
        vm.BackCommand.Execute(null);
        maps.Selected = null;                                   // what a window's list can do as it goes
        Assert.Equal(CardSteps, Titles(vm));
        Assert.NotNull(maps.Selected);
    }

    [Fact]
    public async Task TheOtherKindOfMapsStartsFromScratch()
    {
        _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
        var vm = await WizardAtFactoryMaps();
        _drives.Add(FactoryCard);
        await Look(vm);
        var maps = (FactoryMapsStep)vm.Current;
        Assert.Equal(2, vm.Steps.Count);                        // both are in, so the owner chooses

        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Disc);
        Assert.Equal(DiscSteps, Titles(vm));
        var disc = vm.Steps.Skip(2).ToList();
        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Card);
        Assert.Equal(CardSteps, Titles(vm));
        Assert.Empty(vm.Steps.Skip(2).Intersect(disc));
        vm.NextCommand.Execute(null);                           // goes on with the card
        var copy = (CopyCardStep)vm.Current;
        copy.CancelCommand.Execute(null);
        await Until(() => !copy.IsWorking);
        vm.BackCommand.Execute(null);
        await Look(vm);
        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Disc);
        Assert.Equal(DiscSteps, Titles(vm));
        Assert.Empty(vm.Steps.Skip(2).Intersect(disc));
        maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Card);
        Assert.Contains(copy, vm.Steps);                        // the card's are kept until the owner goes on with the disc
    }

    [Fact]
    public async Task SavedCardCopyIsOfferedAndUsedWithADiscInTheDrive()
    {
        using var t = new TempDir();
        SaveCopy(t);
        try
        {
            _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
            var vm = await WizardAtFactoryMaps(FactoryCard);
            var maps = (FactoryMapsStep)vm.Current;
            maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Card);
            PretendToCheckOnline(vm.Steps.OfType<GetOsmStep>().Single());
            Assert.True(maps.HasSavedCopy);
            maps.Selected = maps.Candidates.Single(c => c.Kind == MapKind.Disc);
            maps.UseSavedCopyCommand.Execute(null);
            Assert.IsType<GetOsmStep>(vm.Current);
            Assert.Equal(CardSteps, Titles(vm));
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    [Fact]
    public async Task DrivesReadTooLateDontChangeTheListUnderAnotherStep()
    {
        var vm = await WizardAtFactoryMaps(FactoryCard);
        using var answer = new ManualResetEventSlim();
        _slowDrive = answer.Wait;
        _drives.Clear();
        var look = Look(vm);
        vm.BackCommand.Execute(null);                           // a slow reader: the answer comes after this
        answer.Set();
        await look;
        Assert.Equal(CardSteps, Titles(vm));
    }

    [Fact]
    public async Task SavedCopySkipsTheCopyWithNoCardInserted()
    {
        using var t = new TempDir();
        SaveCopy(t);
        try
        {
            var vm = await WizardAtFactoryMaps(FactoryCard);
            PretendToCheckOnline(vm.Steps.OfType<GetOsmStep>().Single());
            _drives.Clear();
            await Look(vm);
            ((FactoryMapsStep)vm.Current).UseSavedCopyCommand.Execute(null);
            Assert.IsType<GetOsmStep>(vm.Current);
            Assert.Equal(CardSteps, Titles(vm));
            Assert.Equal(["Welcome", "Factory Maps", "Copy Card"], vm.Steps.Where(s => s.IsPassed).Select(s => s.Title));
            vm.BackCommand.Execute(null);
            var copy = Assert.IsType<CopyCardStep>(vm.Current);
            Assert.Equal((CopyPhase.Verified, true, false), (copy.Phase, vm.NextCommand.CanExecute(null), copy.CanTakeOut));
            Assert.Contains("earlier run", copy.Status);
            var maps = (FactoryMapsStep)vm.Steps[1];
            var raised = new List<string?>();
            maps.PropertyChanged += (_, e) => raised.Add(e.PropertyName);
            vm.BackCommand.Execute(null);
            Assert.Contains(nameof(maps.HasSavedCopy), raised);     // a copy found to be damaged meanwhile leaves the page
            await Look(vm);
            Assert.Equal(["Welcome", "Factory Maps"], Titles(vm));
            Assert.False(vm.NextCommand.CanExecute(null));
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    /// <summary>The copy that was chosen stays chosen, whatever card is in the reader.</summary>
    [Fact]
    public async Task UseThisCopyDoesntMeanTheCardInTheReader()
    {
        using var t = new TempDir();
        SaveCopy(t);
        try
        {
            var vm = await WizardAtFactoryMaps(FactoryCard);
            PretendToCheckOnline(vm.Steps.OfType<GetOsmStep>().Single());
            var maps = (FactoryMapsStep)vm.Current;
            Assert.NotNull(maps.Selected);
            maps.UseSavedCopyCommand.Execute(null);
            vm.BackCommand.Execute(null);
            Assert.Equal(CopyPhase.Verified, Assert.IsType<CopyCardStep>(vm.Current).Phase);        // and nothing is being copied
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    [Fact]
    public void ACopyThatCantBeUsedAnyMoreSaysWhatToDo()
    {
        var copy = new CopyCardStep(new Session(() => [], new AppState()));
        copy.OnEnter();
        Assert.Equal((CopyPhase.Failed, false, false, false), (copy.Phase, copy.CanGoNext, copy.CanRetry, copy.CanReport));
        Assert.Contains("Go back to Factory Maps", copy.Status);
    }

    /// <summary>A disc image all the way to the Maps step, then the card's steps, which know nothing of it.</summary>
    [Fact]
    public async Task ADiscImageGoesThroughItsOwnSteps()
    {
        using var t = new TempDir();
        var image = t.File("disc.iso", "an image");
        var checkedDisc = new DiscCheckResult { Ok = true, Number = 11175, Year = 2004, Sha256 = "0123456789", Bytes = 8 };
        try
        {
            var vm = new MainViewModel(() => [.. _drives], new DiscTools
            {
                ReadDiscs = () => [],
                Check = (_, _) => Task.FromResult(checkedDisc),
                Save = (from, to, _) => { File.Copy(from, to); return Task.FromResult(checkedDisc); },
            });
            vm.Steps.OfType<WelcomeStep>().Single().Accepted = true;
            vm.NextCommand.Execute(null);
            var maps = (FactoryMapsStep)vm.Current;
            await Look(vm);
            Assert.False(maps.HasSavedDisc);
            await maps.UseImageAsync(image);
            PretendToCheckOnline(vm.Steps.OfType<GetOsmStep>().Single());
            PretendToCheckOnline(vm.Steps.OfType<HouseNumbersStep>().Single());
            vm.NextCommand.Execute(null);
            var copy = Assert.IsType<CopyDiscStep>(vm.Current);
            await Until(() => vm.NextCommand.CanExecute(null));
            vm.NextCommand.Execute(null);
            var osm = Assert.IsType<GetOsmStep>(vm.Current);
            Assert.False(osm.HasChoices);
            Assert.Equal(["Australia"], osm.Rows.Select(r => r.Title));

            vm.BackCommand.Execute(null);
            vm.BackCommand.Execute(null);
            await Look(vm);
            Assert.Equal((true, "VDO Maps disc, 2004 (number 11175), copied and checked."), (maps.HasSavedDisc, maps.SavedDiscText));
            maps.UseSavedDiscCommand.Execute(null);
            Assert.Same(osm, vm.Current);
            Assert.Equal(DiscSteps, Titles(vm));
            vm.BackCommand.Execute(null);
            Assert.Equal((CopyPhase.Verified, true), (copy.Phase, vm.NextCommand.CanExecute(null)));
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    /// <summary>The copy that was chosen stays chosen, whatever disc is in the drive.</summary>
    [Fact]
    public async Task UseThisCopyDoesntMeanTheDiscInTheDrive()
    {
        using var t = new TempDir();
        var saved = new DiscCopyRecord(t.File("2004.iso", "saved"), 11175, 2004, "0123", 5);
        try
        {
            new AppState { DiscCopy = saved }.Save();
            _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
            var vm = await WizardAtFactoryMaps();
            var maps = (FactoryMapsStep)vm.Current;
            Assert.NotNull(maps.Selected);
            maps.UseSavedDiscCommand.Execute(null);
            Assert.IsType<GetOsmStep>(vm.Current);
            vm.BackCommand.Execute(null);
            var copy = Assert.IsType<CopyDiscStep>(vm.Current);
            Assert.Equal(CopyPhase.Verified, copy.Phase);
            Assert.Contains("11175", copy.Detail);
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    [Fact]
    public async Task HouseNumbersAndCountriesAreKeptApart()
    {
        try
        {
            new AppState { HouseNumbers = false, Countries = ["NZ"] }.Save();
            _discs.Add(new MapDisc("/Volumes/NAV_DB", 21373, 2012));
            var vm = await WizardAtFactoryMaps(FactoryCard);
            var maps = (FactoryMapsStep)vm.Current;
            HouseNumbersStep Numbers(MapKind kind)
            {
                maps.Selected = maps.Candidates.Single(c => c.Kind == kind);
                return vm.Steps.OfType<HouseNumbersStep>().Single();
            }
            HouseNumbersStep disc = Numbers(MapKind.Disc), card = Numbers(MapKind.Card);
            Assert.Equal((true, true), (disc.Wanted, disc.AustraliaOnCard));
            Assert.Equal((false, false), (card.Wanted, card.AustraliaOnCard));
            PretendToCheckOnline(disc);
            disc.Wanted = false;
            Assert.Equal((false, false), (AppState.Load().DiscHouseNumbers, AppState.Load().HouseNumbers));
            disc.Wanted = true;
            Assert.Equal((true, false), (AppState.Load().DiscHouseNumbers, AppState.Load().HouseNumbers));
            Assert.Equal(["NZ"], AppState.Load().Countries);
        }
        finally
        {
            File.Delete(AppPaths.StateFile);
        }
    }

    [Fact]
    public async Task DownloadStepsShowTheirActivityUnderTheNamesTheWindowsBindTo()
    {
        var steps = (await WizardAtFactoryMaps(FactoryCard)).Steps.OfType<ActivityStep>().ToList();
        Assert.Equal(["GetOsmStep", "SpeedDataStep", "HouseNumbersStep", "VoiceStep"], steps.Select(s => s.GetType().Name));
        foreach (var s in steps)
            Assert.Equal((false, true, "", false, false), (s.IsBusy, s.IsIdle, s.Error, s.HasNotice, s.IsWorking));
    }

    // ---- the Windows window's bindings ----

    // The path is the first argument unless that's a named one (StringFormat=...).
    [GeneratedRegex(@"\{Binding(?:\s+(?:Path=)?(?<path>[!A-Za-z_][\w.]*)(?![\w.]|\s*=))?(?<rest>[^}]*)\}")]
    private static partial Regex BindingRegex();

    /// <summary>WPF only finds a binding to a missing property at run time, on Windows. This finds it here:
    /// every {Binding} in MainWindow.xaml must name a property of its template's view model (or, in an item
    /// template, of some view model).</summary>
    [Fact]
    public void WindowsWindowBindsOnlyToPropertiesThatExist()
    {
        var xaml = XDocument.Load(Path.Combine(RepoRoot(), "app", "src", "OpenLion", "MainWindow.xaml"));
        var vmTypes = typeof(MainViewModel).Assembly.GetTypes()
            .Where(t => t.Namespace == "OpenLion.ViewModels" && t.IsPublic).ToDictionary(t => t.Name);
        var missing = new List<string>();
        int checkedCount = 0;

        void Walk(XElement e, Type? context)
        {
            if (e.Name.LocalName is "ControlTemplate" or "Style")
                context = null; // a list item's template or a shared style: bound to whatever uses it
            else if (e.Name.LocalName == "DataTemplate")
                context = e.Attribute("DataType")?.Value is { } dt && Regex.Match(dt, @"vm:(\w+)") is { Success: true } m
                    ? vmTypes[m.Groups[1].Value]
                    : null; // an item template: some view model
            foreach (var a in e.Attributes())
                foreach (Match b in BindingRegex().Matches(a.Value))
                {
                    if (!b.Groups["path"].Success || b.Groups["rest"].Value.Contains("RelativeSource") ||
                        b.Groups["rest"].Value.Contains("ElementName"))
                        continue;
                    var name = b.Groups["path"].Value.TrimStart('!').Split('.')[0];
                    checkedCount++;
                    bool found = context is not null
                        ? context.GetProperty(name, BindingFlags.Public | BindingFlags.Instance) is not null
                        : vmTypes.Values.Any(t => t.GetProperty(name, BindingFlags.Public | BindingFlags.Instance) is not null);
                    if (!found)
                        missing.Add($"{context?.Name ?? "item"}.{name}");
                }
            foreach (var c in e.Elements())
                Walk(c, context);
        }

        Walk(xaml.Root!, typeof(MainViewModel));
        Assert.True(checkedCount > 100, $"only {checkedCount} bindings found: is the parser still right?");
        Assert.Empty(missing);
    }
}
