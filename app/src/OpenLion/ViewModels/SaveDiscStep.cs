using System.IO;
using System.Security.Cryptography;
using System.Windows.Input;
using OpenLion.Core;
using OpenLion.Core.Discs;
using OpenLion.Core.Drives;
using OpenLion.Core.Flow;

namespace OpenLion.ViewModels;

public enum SavePhase { Choosing, Saving, Burning, Comparing, Done, Failed }

/// <summary>Save the new disc's image wherever the owner wants it, or burn it to a blank CD where OpenLion can.</summary>
public sealed class SaveDiscStep : StepViewModel
{
    const string Unfinished = ".partial";
    const int CopyBuffer = 4 << 20;
    static readonly TimeSpan ClosingLimit = TimeSpan.FromSeconds(5);

    readonly DiscSession _session;
    readonly IDiscBurner? _burner;
    readonly StateMachine<SavePhase> _flow = new(Flows.Save);
    readonly DrivePoller<BurnerStatus>? _poller;
    BurnerStatus _status = new(0);
    CancellationTokenSource? _stop;
    double? _percent;
    string _doing = "", _detail = "", _error = "", _result = "";
    bool _isWriting;
    Task<string?>? _saving;

    public SaveDiscStep(DiscSession session) : base("Save Disc")
    {
        _session = session;
        _burner = session.Tools.Burner;
        if (_burner is not null)
        {
            _poller = new(_burner.Status);
            _poller.Updated += ShowBurner;
        }
        SaveCommand = new RelayCommand(() => _ = ChooseAndSaveAsync(), () => IsChoosing && HasBuild);
        BurnCommand = new RelayCommand(() => _ = BurnAsync(), () => CanBurn);
        StopCommand = new RelayCommand(() => _stop?.Cancel(), () => CanStop);
        AgainCommand = new RelayCommand(Again, () => Phase is SavePhase.Done or SavePhase.Failed);
    }

    public ICommand SaveCommand { get; }
    public ICommand BurnCommand { get; }
    public ICommand StopCommand { get; }
    public ICommand AgainCommand { get; }

    /// <summary>Where the step is in <see cref="Flows.Save"/>.</summary>
    public SavePhase Phase
    {
        get => _flow.State;
        private set
        {
            if (!_flow.Move(value)) return;
            Raise(); Raise(nameof(IsChoosing)); Raise(nameof(IsWorking)); Raise(nameof(IsBurning)); Raise(nameof(IsComparing)); Raise(nameof(CanStop)); Raise(nameof(IsDone));
            Raise(nameof(IsFailed)); Raise(nameof(IsFinished)); Raise(nameof(HasBurner)); Raise(nameof(OffersBurner));
            Platform.RequeryCommands();
        }
    }
    public bool IsChoosing => Phase == SavePhase.Choosing;
    public bool IsBurning => Phase == SavePhase.Burning;
    public bool IsComparing => Phase == SavePhase.Comparing;
    public bool CanStop => IsWorking;
    /// <summary>The CD is being written: stopping now would spoil it.</summary>
    public bool IsWriting { get => _isWriting; private set => Set(ref _isWriting, value); }
    public bool IsDone => Phase == SavePhase.Done;
    public bool IsFailed => Phase == SavePhase.Failed;
    public override bool IsWorking => Phase is SavePhase.Saving or SavePhase.Burning or SavePhase.Comparing;
    public override bool CanGoNext => false;
    public override bool IsFinished => IsDone;
    public override string CloseWarning => IsWriting ? "If you close it now, the CD is spoiled."
        : IsComparing ? "If you close it now, the new CD isn't checked." : base.CloseWarning;

    public double Percent => _percent ?? 0;
    public bool IsIndeterminate => _percent is null;
    /// <summary>What's going on, while it is.</summary>
    public string Status { get => _doing; private set => Set(ref _doing, value); }
    public string Detail { get => _detail; private set => Set(ref _detail, value); }
    public string Error { get => _error; private set => Set(ref _error, value); }
    /// <summary>What was made, once it's done.</summary>
    public string Result { get => _result; private set => Set(ref _result, value); }

    public bool HasBuild => _session.Build is not null;
    public string BuildText => _session.Build is { } b ? $"Your new maps take {b.Bytes / 1e6:N0} MB. An ordinary CD holds 650 MB or more." +
        (b.States is null ? "" : $" This is a TEST build: only {b.States} has all its streets.") : "There are no built maps yet. Go back to Build Maps first.";

    public bool HasBurner => IsChoosing && _status.Burners > 0;
    /// <summary>OpenLion could burn here if there were a burner.</summary>
    public bool OffersBurner => IsChoosing && _burner is not null && _status.Burners == 0;
    /// <summary>What to do before the disc can be burned, or that it can be.</summary>
    public string BurnerNote => WhyNot ?? "There's a blank CD in the burner.";
    public bool CanBurn => IsChoosing && HasBuild && WhyNot is null;
    string? WhyNot => _status.WhyNot(_session.Build?.Bytes ?? 0);

    void ShowBurner(BurnerStatus now)
    {
        _status = now;
        Raise(nameof(HasBurner)); Raise(nameof(OffersBurner)); Raise(nameof(BurnerNote)); Raise(nameof(CanBurn));
        Platform.RequeryCommands();
    }

    /// <summary>Looks at the burner now, or joins the look that's under way.</summary>
    public Task LookAsync() => _poller?.LookAsync() ?? Task.CompletedTask;

    public override void OnEnter()
    {
        if (Phase is SavePhase.Done or SavePhase.Failed)
            Phase = SavePhase.Choosing;             // the maps may have been built again
        Raise(nameof(HasBuild)); Raise(nameof(BuildText));
        _poller?.Start();
    }

    public override void OnLeave() => _poller?.Stop();

    /// <summary>Ends a burn, and takes an unfinished image away from beside the name the owner chose.</summary>
    public override void OnClosing()
    {
        _stop?.Cancel();
        try { _saving?.Wait(ClosingLimit); }
        catch (AggregateException) { }      // it was stopped
    }

    void Again()
    {
        Phase = SavePhase.Choosing;
        _poller?.Start();
    }

    void Show(string doing, double? percent = null, string detail = "")
    {
        Status = doing;
        Detail = detail;
        _percent = percent;
        Raise(nameof(Percent)); Raise(nameof(IsIndeterminate));
    }

    void Show(DiscProgress p) => Show(Status, 100.0 * p.Done / p.Total, $"{p.Done / 1e6:N0} of {p.Total / 1e6:N0} MB");

    void Fail(string error)
    {
        Error = error;
        Phase = SavePhase.Failed;
    }

    async Task ChooseAndSaveAsync()
    {
        if (_session.Build is not { } build)
            return;
        var name = $"OpenLion VY-VZ maps{(build.OsmDate is { } d ? $" {d:yyyy-MM-dd}" : "")}.iso";
        if (await Platform.SaveFileAsync("Save the new disc's image", name, "Disc image (*.iso)|*.iso") is { } path && IsChoosing && IsCurrent)
            await SaveAsync(path);
    }

    /// <summary>Saves the image there. The system's own dialog has asked before replacing a file.</summary>
    public async Task SaveAsync(string path)
    {
        if (!IsChoosing || _session.Build is not { } build)
            return;
        _poller?.Stop();
        using var stop = _stop = new CancellationTokenSource();
        Phase = SavePhase.Saving;
        Show("Saving the image and reading it back…");
        try
        {
            if (await (_saving = Task.Run(() => Save(build, path, stop.Token))) is { } refused)
            {
                Fail(refused);
                return;
            }
            AppLog.Write($"save disc: saved and read back, {build.Bytes} bytes");
            Result = $"The image of your new disc is saved and checked: {Path.GetFileName(path)}. OpenLion hasn't made or checked a CD.";
            Phase = SavePhase.Done;
        }
        catch (OperationCanceledException)
        {
            Fail("Stopped. Nothing was saved.");
        }
        catch (Exception e)
        {
            AppLog.Write("save disc: failed: " + Nameless(e));
            Fail("The image couldn't be saved: " + DiscSession.Explain(e));
        }
        finally
        {
            if (_stop == stop)
                _stop = null;
        }
    }

    /// <returns>Why it wasn't saved, or null.</returns>
    string? Save(DiscBuildRecord build, string path, CancellationToken ct)
    {
        if (IsFactoryImage(path, ct))
            return "That file is your factory disc's image, so OpenLion won't replace it. Choose another name.";
        if (File.Exists(path) && !Path.GetExtension(path).Equals(".iso", StringComparison.OrdinalIgnoreCase))
            return "There's already a file with that name, and it isn't an ISO image, so OpenLion won't replace it. Choose another name.";
        var partial = path + Unfinished;
        try
        {
            Copy(build.Path, partial, ct);
            if (Sha256(partial, ct) != build.Sha256)
                return Sha256(build.Path, ct) == build.Sha256
                    ? "The saved image isn't the same when it's read back. That disk may be failing, so try another."
                    : "OpenLion's own copy of the new disc has been damaged. Go back to Build Maps and build it again.";
            ct.ThrowIfCancellationRequested();
            File.Move(partial, path, overwrite: true);
            return null;
        }
        finally
        {
            File.Delete(partial);
        }
    }

    static void Copy(string from, string to, CancellationToken ct)
    {
        using var source = File.OpenRead(from);
        using var copy = new FileStream(to, FileMode.Create, FileAccess.Write);
        var buffer = new byte[CopyBuffer];
        for (int n; (n = source.Read(buffer)) > 0;)
        {
            ct.ThrowIfCancellationRequested();
            copy.Write(buffer, 0, n);
            copy.Flush(flushToDisk: true);      // or it can still be in memory when a USB stick is pulled out, and Stop has to wait for it
        }
    }

    bool IsFactoryImage(string path, CancellationToken ct) =>
        File.Exists(path) && (_session.Source is { IsImage: true } source && SameFile(path, source.Path) ||
                              _session.Copy is { } copy && new FileInfo(path).Length == copy.Bytes && Sha256(path, ct) == copy.Sha256);

    static bool SameFile(string a, string b) =>
        string.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase);

    static string Sha256(string path, CancellationToken ct)
    {
        using var file = File.OpenRead(path);
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = new byte[CopyBuffer];
        for (int n; (n = file.Read(buffer)) > 0;)
        {
            ct.ThrowIfCancellationRequested();
            hash.AppendData(buffer, 0, n);
        }
        return Convert.ToHexStringLower(hash.GetHashAndReset());
    }

    /// <summary>Burns the image to the blank CD in the burner, then reads the CD back.</summary>
    public async Task BurnAsync()
    {
        if (!CanBurn || _burner is not { } burner || _session.Build is not { } build)
            return;
        _poller?.Stop();
        using var stop = _stop = new CancellationTokenSource();
        using var awake = new KeepAwake();          // sleeping halfway would spoil the CD
        Phase = SavePhase.Burning;
        Show("Checking the blank CD one last time…");
        try
        {
            var (now, discsBefore, isWhole) = await Task.Run(() => (burner.Status(), _session.Tools.ReadDiscs(), Sha256(build.Path, stop.Token) == build.Sha256))
                .WaitAsync(stop.Token);
            if (now.WhyNot(build.Bytes) is { } problem)
            {
                Fail(problem + " Nothing was written.");
                return;
            }
            if (!isWhole)
            {
                Fail("OpenLion's own copy of the new disc has been damaged. Nothing was written. Go back to Build Maps and build it again.");
                return;
            }
            stop.Token.ThrowIfCancellationRequested();
            Show("Burning your new disc…");
            AppLog.Write("save disc: burning");
            try
            {
                IsWriting = true;
                await burner.BurnAsync(build.Path, new Progress<double?>(p => { if (IsBurning) Show(Status, p, p is { } done ? $"{done:0}%" : ""); }), stop.Token);
            }
            catch (Exception e)
            {
                AppLog.Write("save disc: burn failed: " + Nameless(e));
                Fail((e is OperationCanceledException ? "Stopped." : e.Message) + (await IsStillBlankAsync(burner) ? " The CD is still blank, so you can use it again." : " This CD is spoiled. Try again with a new one."));
                return;
            }
            finally
            {
                IsWriting = false;
            }
            Phase = SavePhase.Comparing;
            await CompareAsync(build, discsBefore, stop);
        }
        catch (OperationCanceledException)
        {
            Fail("Stopped. Nothing was written.");
        }
        catch (Exception e)
        {
            AppLog.Write("save disc: failed: " + Nameless(e));
            Fail(IsComparing ? "The CD is burned, but it couldn't be read back: " + e.Message : e.Message + " Nothing was written.");
        }
        finally
        {
            if (_stop == stop)
                _stop = null;
        }
    }

    static async Task<bool> IsStillBlankAsync(IDiscBurner burner)
    {
        try { return (await Task.Run(burner.Status)).IsBlank; }
        catch (Exception e)
        {
            AppLog.Write("save disc: the burner doesn't answer: " + Nameless(e));
            return false;
        }
    }

    /// <summary>For the log: other messages than our own can name the owner's folders.</summary>
    static string Nameless(Exception e) => e is DiscException ? e.Message : $"{e.GetType().Name} 0x{e.HResult:X8}";

    /// <summary>Waits for the new disc to turn up in a drive, and holds it against the image. The factory disc, in another
    /// drive, would say it has the same number.</summary>
    async Task CompareAsync(DiscBuildRecord build, List<MapDisc> before, CancellationTokenSource stop)
    {
        try
        {
            for (; ; )
            {
                Show("Reading the new disc back… If nothing happens for a minute, take it out and put it back in.");
                var found = await NewDiscAsync(before, stop.Token);
                bool same = await HoldsAsync(found, build.Path, stop.Token);
                if (!same && _session.Copy is { IsThere: true } factory && await HoldsAsync(found, factory.Path, stop.Token))
                {
                    AppLog.Write("save disc: that was the factory disc, waiting for the new one");
                    before = [.. before, found];
                    continue;
                }
                AppLog.Write("save disc: read back, " + (same ? "the same" : "NOT the same"));
                if (same)
                {
                    Result = "Your new disc is burned, and everything on it was read back and matches.";
                    Phase = SavePhase.Done;
                }
                else
                    Fail("The new disc isn't the same as the image, so don't use it. Try again with a new CD.");
                return;
            }
        }
        catch (OperationCanceledException)
        {
            Fail("The CD is burned, but it wasn't checked, so OpenLion can't say whether it's good.");
        }
    }

    async Task<MapDisc> NewDiscAsync(List<MapDisc> before, CancellationToken ct)
    {
        for (; ; )
        {
            var now = await Task.Run(_session.Tools.ReadDiscs).WaitAsync(ct);
            if (now.Except(before).FirstOrDefault() is { } found)
                return found;
            before = [.. before.Intersect(now)];        // one that's taken out and comes back is another disc
            await Task.Delay(TimeSpan.FromSeconds(1), ct);
        }
    }

    Task<bool> HoldsAsync(MapDisc found, string path, CancellationToken ct) => Task.Run(() =>
    {
        using var disc = _session.Tools.OpenDisc(found.Root);
        using var image = File.OpenRead(path);
        return DiscReader.Holds(disc, image, new Progress<DiscProgress>(p => { if (IsComparing) Show(p); }), ct);
    }).WaitAsync(ct);
}
