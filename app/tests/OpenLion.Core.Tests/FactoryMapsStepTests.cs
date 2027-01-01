using System.IO.Compression;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Reports;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>The Factory Maps step run headless: what it finds, what it chooses, and what it does with an image.</summary>
[Collection("state.json")]
public sealed class FactoryMapsStepTests : IDisposable
{
    const string UnseenWarning = "OpenLion hasn't seen this version of the disc before.";
    static readonly DriveSnapshot Card = new()
    {
        Root = @"E:\",
        VolumeGuidPath = "card",
        VolumeSerial = 0xFAC7_0001,
        FileSystem = "FAT32",
        IsRemovable = true,
        HasNavigationFolder = true,
    };
    static readonly MapDisc Disc = new("/Volumes/NAV_DB", 21373, 2012);
    static readonly DiscCheckResult Good = new() { Ok = true, Number = 11175, Year = 2004 };

    readonly TempDir _t = new();
    readonly List<DriveSnapshot> _drives = [];
    readonly List<MapDisc> _discs = [];
    readonly AppState _state = new();
    readonly FactoryMapsStep _step;
    readonly string _image;
    Func<CancellationToken, Task<DiscCheckResult>> _check = _ => Task.FromResult(Good);

    public FactoryMapsStepTests()
    {
        _step = new FactoryMapsStep(_state, () => [.. _drives], () => [.. _discs], (_, ct) => _check(ct));
        // as the window's list does: emptying it deselects
        _step.Candidates.CollectionChanged += (_, _) => { if (_step.Candidates.Count == 0) _step.Selected = null; };
        _image = _t.File("Pat's disc.iso", "an image");
        Directory.CreateDirectory(AppPaths.Root);
        File.Delete(AppLog.FilePath);
        if (Directory.Exists(ErrorReport.DefaultFolder))
            Directory.Delete(ErrorReport.DefaultFolder, true);
    }

    public void Dispose()
    {
        _step.OnLeave();
        _t.Dispose();
        Assert.DoesNotContain("UNDECLARED", File.Exists(AppLog.FilePath) ? File.ReadAllText(AppLog.FilePath) : "");
    }

    /// <summary>Opens the page and waits until it has looked at the drives.</summary>
    Task Look()
    {
        _step.OnEnter();
        return _step.LookAsync();
    }

    (MapsPhase, MapKind?, bool) Now => (_step.Phase, _step.Kind, _step.CanGoNext);

    [Fact]
    public async Task OneFindIsChosen()
    {
        await Look();
        Assert.Equal((MapsPhase.Looking, null, false), Now);
        Assert.True(_step.NoneFound);

        _drives.Add(Card);
        await Look();
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);

        _drives.Clear();
        _discs.Add(Disc);
        await Look();
        Assert.Equal((MapsPhase.Chosen, MapKind.Disc, false), Now);
        Assert.Equal(("VY/VZ map disc, 2012", "Disc number 21373, in the drive NAV_DB"), (_step.Selected!.Heading, _step.Selected.Version));
    }

    [Fact]
    public async Task BetweenACardAndADiscTheOwnerChooses()
    {
        _drives.Add(Card);
        await Look();
        _discs.Add(Disc);               // the card was only chosen because it was alone
        await Look();
        Assert.Equal((MapsPhase.Choosing, null, false), Now);
        Assert.Equal([MapKind.Card, MapKind.Disc], _step.Candidates.Select(c => c.Kind));
        await Look();
        Assert.Null(_step.Selected);

        _step.Selected = _step.Candidates[0];
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);
        await Look();                   // and the choice stays
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);

        _drives.Clear();                // until the card is pulled out: the disc is then only chosen because it's alone
        await Look();
        Assert.Equal((MapsPhase.Chosen, MapKind.Disc, false), Now);
        _drives.Add(Card);
        await Look();
        Assert.Equal((MapsPhase.Choosing, null, false), Now);
    }

    [Fact]
    public async Task ACardChosenFirstStaysChosenWhenASecondCardGoesIn()
    {
        _drives.Add(Card);
        await Look();
        _drives.Insert(0, Card with { VolumeGuidPath = "second", Root = @"F:\" });
        await Look();
        Assert.Equal("card", _step.Selected?.Id);
    }

    [Fact]
    public async Task CardsOpenLionWroteAreExplainedAndCantBeChosen()
    {
        _state.RememberWritten(Card.VolumeSerial);
        _drives.Add(Card);
        await Look();
        Assert.Equal((MapsPhase.Looking, null, false), Now);
        Assert.Contains("is a card OpenLion wrote", _step.LeftOutNote);
    }

    [Fact]
    public async Task AGoodImageIsChosenEvenWithACardIn()
    {
        _drives.Add(Card);
        await Look();
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.Chosen, MapKind.Disc, false), Now);
        Assert.Equal(("VY/VZ map disc, 2004", "Disc number 11175, from the image Pat's disc.iso"), (_step.Selected!.Heading, _step.Selected.Version));
        Assert.False(_step.HasWarning);
        await Look();
        Assert.Equal((MapsPhase.Chosen, MapKind.Disc, false), Now);

        File.Delete(_image);            // the USB stick with the image on it was pulled out
        await Look();
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);
    }

    [Fact]
    public async Task ASecondImageTakesThePlaceOfTheFirst()
    {
        await Look();
        await _step.UseImageAsync(_image);
        await _step.UseImageAsync(_image);
        await _step.UseImageAsync(_t.File("other.iso", "another"));
        Assert.EndsWith("other.iso", Assert.Single(_step.Candidates).Version);
        await Look();
        Assert.Equal(_step.Candidates.Single(), _step.Selected);
    }

    [Fact]
    public async Task AVersionWeHaventSeenCanBeUsedWithAWarning()
    {
        _check = _ => Task.FromResult(Good with { Number = 16000, Warning = UnseenWarning });
        await Look();
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.Chosen, MapKind.Disc, false), Now);
        Assert.Equal((true, UnseenWarning, false), (_step.HasWarning, _step.Warning, _step.HasProblem));
        await Look();
        Assert.Equal(UnseenWarning, _step.Warning);
    }

    [Theory]
    [InlineData("not_a_map_disc", false)]
    [InlineData("ours", false)]
    [InlineData("unknown_layout", true)]
    [InlineData("damaged", true)]
    [InlineData("failed", true)]
    public async Task ARefusedImageSaysWhyAndOffersAReportWhenItHelps(string reason, bool report)
    {
        _check = _ => Task.FromResult(DiscCheck.Read([$$"""{"event": "result", "ok": false, "reason": "{{reason}}", "error": "Because.", "detail": "x"}"""], 1));
        await Look();
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.NotUsable, null, false), Now);
        Assert.Equal(("Because.", report), (_step.Problem, _step.CanReport));
        Assert.Empty(_step.Candidates);
        await Look();                   // leaving the page and coming back takes it away
        Assert.Equal((MapsPhase.Looking, ""), (_step.Phase, _step.Problem));
    }

    [Fact]
    public async Task ARefusedImageLeavesAnEarlierChoiceAlone()
    {
        _drives.Add(Card);
        await Look();
        _check = _ => Task.FromResult(new DiscCheckResult { Error = "Because." });
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);
        Assert.Equal(("Because.", "Pat's disc.iso"), (_step.Problem, _step.RefusedImage));
    }

    [Fact]
    public async Task NothingCanBeDoneDuringACheckButStopIt()
    {
        _t.File("copy/navigation/cdrom.txt", "Volume: CD_TEST");
        Directory.CreateDirectory(_t.Sub("copy", "card_root"));
        _state.Factory = new FactoryCardRecord { Label = "", VolumeSerial = Card.VolumeSerial, CopyVerified = true };
        _state.FactoryCopyPath = _t.Sub("copy");
        _drives.Add(Card);
        await Look();
        Assert.True(_step.UseSavedCopyCommand.CanExecute(null));
        _check = async ct => { await Task.Delay(Timeout.Infinite, ct); return Good; };
        var check = _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.Checking, false, true), (_step.Phase, _step.CanGoNext, _step.IsWorking));
        Assert.False(_step.UseSavedCopyCommand.CanExecute(null) || _step.ChooseImageCommand.CanExecute(null));
        Assert.True(_step.CancelCommand.CanExecute(null));
        Assert.Equal((true, false), (_step.IsChecking, _step.IsWaiting));
        _step.CancelCommand.Execute(null);
        await check;
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);
        Assert.False(_step.HasProblem || _step.IsWorking);
    }

    [Fact]
    public async Task AnEngineThatCantStartIsAProblemNotACrash()
    {
        _check = _ => throw new InvalidOperationException("The map engine (Python) wasn't found.");
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.NotUsable, "The map engine (Python) wasn't found.", true), (_step.Phase, _step.Problem, _step.CanReport));
    }

    [Fact]
    public async Task AnImageThatHasGoneBadIsntChosenAnyMore()
    {
        await Look();
        await _step.UseImageAsync(_image);
        _check = _ => Task.FromResult(new DiscCheckResult { Error = "Because." });
        await _step.UseImageAsync(_image);
        Assert.Equal((MapsPhase.NotUsable, null, false), Now);
        Assert.Empty(_step.Candidates);
    }

    [Fact]
    public async Task TheReasonStaysWhenACardIsChosenForTheOwner()
    {
        _drives.Add(Card);
        await Look();
        await _step.UseImageAsync(_image);
        _check = _ => Task.FromResult(new DiscCheckResult { Error = "Because.", WorthReporting = true });
        await _step.UseImageAsync(_image);
        await _step.LookAsync();        // the card is now alone in the list, so it's chosen
        Assert.Equal((MapsPhase.Chosen, MapKind.Card, true), Now);
        Assert.Equal(("Because.", true), (_step.Problem, _step.CanReport));

        _discs.Add(Disc);
        await _step.LookAsync();
        Assert.Equal((MapsPhase.NotUsable, "Because."), (_step.Phase, _step.Problem));
        _step.Selected = _step.Candidates[1];           // the owner has moved on
        Assert.Equal((MapsPhase.Chosen, ""), (_step.Phase, _step.Problem));
    }

    /// <summary>The page looks every 2 s. Making the list again takes the keyboard out of it.</summary>
    [Fact]
    public async Task TheListIsOnlyMadeAgainWhenSomethingChanged()
    {
        _t.File("card/navigation/cdrom.txt", "Volume: CD_TEST");
        _drives.Add(Card with { Root = _t.Sub("card") });
        _discs.Add(Disc);
        await Look();
        int changes = 0;
        _step.Candidates.CollectionChanged += (_, _) => changes++;
        await _step.LookAsync();
        Assert.Equal(0, changes);

        _drives[0] = _drives[0] with { IsReadOnly = true };
        await _step.LookAsync();
        Assert.Contains("Write-protected", _step.Candidates[0].Hint);
    }

    /// <summary>What the engine tells the owner names files: the chosen one, or the .bin that goes with a .cue.</summary>
    [Theory]
    [InlineData("Pat's disc.iso", "Pat's disc.iso")]
    [InlineData("Pat.cue", "Pat.bin")]
    [InlineData("Zoë.iso", "Zo\\u00eb.iso")]         // as the engine writes it in JSON
    public async Task LogAndReportNameNoFiles(string chosen, string inAnswer)
    {
        var image = _t.File(chosen, "an image");
        _check = _ => Task.FromResult(DiscCheck.Read(
            [EngineRunner.StderrPrefix + $"reading {image} ({chosen})",
             $$"""{"event": "result", "ok": false, "reason": "failed", "error": "A file couldn't be read ({{inAnswer}}).", "detail": "PermissionError"}"""], 1));
        await _step.UseImageAsync(image);
        Assert.Equal($"A file couldn't be read ({inAnswer.Replace("\\u00eb", "ë")}).", _step.Problem);     // the owner sees it
        _step.SaveReportCommand.Execute(null);
        using var zip = ZipFile.OpenRead(Assert.Single(Directory.GetFiles(ErrorReport.DefaultFolder)));
        var all = File.ReadAllText(AppLog.FilePath) + string.Concat(zip.Entries.Select(e => new StreamReader(e.Open()).ReadToEnd()));
        Assert.Contains("failed: PermissionError", all);
        Assert.Contains("reading %IMAGE% (%IMAGE%)", all);
        Assert.DoesNotContain(chosen[..3], all);
        Assert.DoesNotContain(inAnswer[..3], all);
    }

    [Fact]
    public void AScreenReaderSaysWhatItIs() =>
        Assert.Equal("VY/VZ map disc, 2012: Disc number 21373, in the drive NAV_DB", new DiscCandidate("/Volumes/NAV_DB", false, 21373, 2012, "A long warning").ToString());

    [Fact]
    public void WarningsAddressIsTheOneTheButtonOpens() =>
        Assert.Contains(ErrorReport.IssuesUrl, File.ReadAllText(Path.Combine(AppFlowTests.RepoRoot(), "openlion", "carin_disc.py")));
}
