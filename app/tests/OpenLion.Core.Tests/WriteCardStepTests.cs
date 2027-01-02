using OpenLion.Core.Drives;
using OpenLion.ViewModels;

namespace OpenLion.Core.Tests;

/// <summary>The Write new card step run headless against a folder standing in for the card: what the user
/// is left with after a write that is stopped, fails, or goes well.</summary>
[Collection("state.json")]
public sealed class WriteCardStepTests : IDisposable
{
    const uint CardSerial = 0xB1A4_0001;
    readonly TempDir _t = new();
    readonly Session _session;
    readonly WriteCardStep _step;
    Action _beforeGate = () => { };
    uint _serial = CardSerial;

    public WriteCardStepTests()
    {
        Directory.CreateDirectory(AppPaths.Root);
        File.Delete(AppPaths.StateFile);
        _t.FactoryCopy("copy");
        _t.File("build/navigation/cdrom.txt", "Volume: CD_TEST");
        _t.File("build/navigation/db_aunz/db/auz.mp0", new string('m', 5_000_000));
        _t.ListMaps("build/navigation");
        Directory.CreateDirectory(_t.Sub("card"));
        _session = new Session(Drives);
        _session.State.FactoryCopyPath = _t.Sub("copy");
        _session.State.Factory = new FactoryCardRecord { Label = "", VolumeSerial = 0xFAC7_0001, CopyVerified = true };
        _session.UseSavedFactoryCopy();
        _session.Build = new BuildRecord(_t.Sub("build", "navigation"), 0xFAC7_0001, "x.osm.pbf", null, 2, 5_000_000, DateTime.UtcNow, false);
        _session.RequiredBytes = 5_000_000;
        _step = new WriteCardStep(_session);
    }

    public void Dispose()
    {
        if (Directory.Exists(AppPaths.StateFile))
            Directory.Delete(AppPaths.StateFile);
        _t.Dispose();
    }

    List<DriveSnapshot> Drives()
    {
        if (_step?.IsBusy == true)
            _beforeGate();
        var root = _t.Sub("card") + Path.DirectorySeparatorChar;
        return
        [
            new DriveSnapshot
            {
                Root = root, VolumeSerial = _serial, FileSystem = "FAT32", IsRemovable = true, TotalBytes = 4_000_000_000,
                PhysicalDiskNumber = 4, HasNavigationFolder = NavigationCard.HasMarkers(root),
                RootEntryCount = Directory.GetFileSystemEntries(root).Length,
            },
        ];
    }

    static async Task Until(Func<bool> done)
    {
        for (var clock = System.Diagnostics.Stopwatch.StartNew(); !done(); await Task.Delay(10))
            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(20), "the step didn't get there in 20 s");
    }

    async Task<TargetCandidate> Choose()
    {
        _step.OnEnter();
        await Until(() => _step.Targets.Count > 0);
        return _step.Targets[0];
    }

    async Task Write()
    {
        var target = await Choose();
        Assert.True(target.Allowed, string.Join(" ", target.Reasons));
        _step.Selected = target;
        _step.ConfirmLetter = target.Letter;
        _step.WriteCommand.Execute(null);
        await Until(() => !_step.IsBusy);
    }

    /// <summary>The maps are checked and the card is allowed, then a file can't be read: the write fails after it has
    /// started on the card.</summary>
    async Task WriteThatFailsPartway(string file)
    {
        FileStream? locked = null;
        _beforeGate = () => locked ??= new FileStream(Path.Combine(_t.Sub("build", "navigation"), file), FileMode.Open, FileAccess.ReadWrite, FileShare.None);
        await Write();
        _beforeGate = () => { };
        Assert.NotNull(locked);
        locked.Dispose();
    }

    async Task WriteAgainWorks()
    {
        _step.AgainCommand.Execute(null);
        _step.Targets.Clear();      // forget the list from before the failure
        await Write();
        Assert.Equal((WriteStepPhase.Done, ""), (_step.Phase, _step.Error));
        Assert.True(File.Exists(_t.Sub("card", "navigation", "db_aunz", "db", "auz.mp0")));
        Assert.Equal(["config", "navigation"], Directory.GetFileSystemEntries(_t.Sub("card")).Select(Path.GetFileName).Order());
    }

    [Fact]
    public async Task GoodWriteIsDoneAndCanBeRepeated()
    {
        Assert.False(_step.IsFinished);
        await Write();
        Assert.Equal((WriteStepPhase.Done, ""), (_step.Phase, _step.Error));
        Assert.True(_step.IsFinished);      // the Quit button shows
        await WriteAgainWorks();
    }

    [Fact]
    public async Task StoppedWriteCanBeWrittenAgain()
    {
        _step.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(WriteCardStep.Percent) && _step.Percent > 0 && _step.Phase == WriteStepPhase.Writing)
                _step.CancelCommand.Execute(null);
        };
        await Write();
        if (_step.Phase == WriteStepPhase.Done)
            return;     // the small write finished before the stop arrived
        Assert.StartsWith("Stopped.", _step.Error);
    }

    [Theory]
    [InlineData("navigation.partial/half.bin")]                     // stopped while writing
    [InlineData("navigation/cdrom.txt")]                            // stopped after the maps went live
    [InlineData("openlion.partial/config/create_cd")]
    public async Task WhateverAFailedWriteLeavesCanBeWrittenAgain(string leftOver)
    {
        await WriteThatFailsPartway("db_aunz/db/auz.mp0");
        Assert.Equal(WriteStepPhase.Failed, _step.Phase);
        _t.File("card/" + leftOver, "left over");
        await WriteAgainWorks();
    }

    [Fact]
    public async Task ACardIsRememberedAcrossRestartsBeforeTheWriteStarts()
    {
        await WriteThatFailsPartway("cdrom.txt");
        Assert.Equal(WriteStepPhase.Failed, _step.Phase);
        Assert.Contains(CardSerial, AppState.Load().WrittenByOpenLion);
    }

    [Fact]
    public async Task ARefusedCardIsNotRemembered()
    {
        _beforeGate = () => _t.File("card/holiday.jpg", "a photo that turned up since the card was chosen");
        await Write();
        Assert.Equal(WriteStepPhase.Failed, _step.Phase);
        Assert.Empty(_session.State.WrittenByOpenLion);
        Assert.True(File.Exists(_t.Sub("card", "holiday.jpg")));
    }

    [Fact]
    public async Task ACardSwappedAtTheLastMomentIsNotRemembered()
    {
        _beforeGate = () => _serial = 0x5A5A_0002;
        await Write();
        Assert.Equal(WriteStepPhase.Failed, _step.Phase);
        Assert.Contains("A different card", _step.Error);
        Assert.Empty(_session.State.WrittenByOpenLion);
        Assert.Empty(Directory.GetFileSystemEntries(_t.Sub("card")));
    }

    [Fact]
    public async Task DamagedMapsAreForgottenAndHaveToBeBuiltAgain()
    {
        _session.State.Build = _session.Build;
        _t.Damage("build/navigation/db_aunz/db/auz.mp0");
        await Write();
        Assert.Equal((WriteStepPhase.Failed, false), (_step.Phase, _step.HasBuild));
        Assert.Contains("Go back to Build Maps and build it again.", _step.Error);
        Assert.Null(AppState.Load().Build);
        Assert.Empty(_session.State.WrittenByOpenLion);
        Assert.Empty(Directory.GetFileSystemEntries(_t.Sub("card")));
    }

    [Theory]
    [InlineData("build/navigation/cdrom.txt")]
    [InlineData("build/navigation.tsv")]
    [InlineData("copy/card_root/config/create_cd")]
    [InlineData("copy/card_root.tsv")]
    public async Task WhatCantBeReadRightNowIsKept(string file)
    {
        using (new FileStream(_t.Sub(file.Split('/')), FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            await Write();
        Assert.Equal((WriteStepPhase.Failed, true), (_step.Phase, _step.HasBuild));
        Assert.Contains("Nothing was written to this card. Try again.", _step.Error);
        Assert.NotNull(_session.FactoryRecord);
        Assert.Empty(Directory.GetFileSystemEntries(_t.Sub("card")));
        await WriteAgainWorks();
    }

    [Fact]
    public async Task ADamagedFactoryCopyHasToBeCopiedAgain()
    {
        _session.FactoryDrive = Drives()[0];
        _t.Damage("copy/card_root/config/create_cd");
        await Write();
        Assert.Equal((WriteStepPhase.Failed, true), (_step.Phase, _step.HasBuild));
        Assert.Contains("copy your factory card again", _step.Error);
        Assert.Null(_session.FactoryRecord);
        Assert.Null(_session.FactoryDrive);         // so Back to Copy Card doesn't copy whatever is in the reader now
        Assert.Empty(Directory.GetFileSystemEntries(_t.Sub("card")));
    }

    [Fact]
    public async Task AnUnexpectedErrorNeverLeavesTheStepBusy()
    {
        _beforeGate = () => throw new InvalidOperationException("something nobody planned for");
        await Write();
        Assert.Equal(WriteStepPhase.Failed, _step.Phase);
        Assert.False(_step.IsWorking);      // Back works again
        Assert.False(_step.IsFinished);
        Assert.Contains("something nobody planned for", _step.Error);
    }

    [Fact]
    public async Task NotBeingAbleToSaveSettingsDoesNotFailTheCard()
    {
        Directory.CreateDirectory(AppPaths.StateFile);      // a folder where state.json goes: saving fails
        await Write();
        Assert.Equal((WriteStepPhase.Done, ""), (_step.Phase, _step.Error));
    }

    [Fact]
    public async Task CardsWithoutASerialNumberAreNeverRemembered()
    {
        _serial = 0;
        await Write();
        Assert.Equal(WriteStepPhase.Done, _step.Phase);
        Assert.Empty(_session.State.WrittenByOpenLion);
        _step.AgainCommand.Execute(null);
        _step.Targets.Clear();
        Assert.False((await Choose()).Allowed);     // it has maps on it and could be anyone's
    }

    [Fact]
    public void AZeroSavedByAnOlderVersionIsIgnored() =>
        Assert.Equal([5u], new AppState { WrittenVolumeSerials = [0, 5] }.WrittenByOpenLion);

    [Fact]
    public async Task ADriveListErrorDoesNotStopTheNextLook()
    {
        int calls = 0, updates = 0;
        var poller = new DrivePoller<List<DriveSnapshot>>(() => ++calls == 1 ? throw new InvalidOperationException("reader hiccup") : []);
        poller.Updated += _ => updates++;
        poller.Start();
        await Until(() => calls == 1);
        await Until(() => { poller.Start(); return updates > 0; });
    }
}
