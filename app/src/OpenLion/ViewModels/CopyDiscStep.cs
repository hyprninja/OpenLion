using System.IO;
using OpenLion.Core;
using OpenLion.Core.Discs;
using OpenLion.Core.Engine;
using OpenLion.Core.Flow;

namespace OpenLion.ViewModels;

/// <summary>Copy the factory disc, or the image of it, to this PC as a plain ISO, and check that OpenLion can build from it.</summary>
public sealed class CopyDiscStep(DiscSession session) : DiscJobStep("Copy Disc", session)
{
    const string Unfinished = ".partial";
    /// <summary>The rest of the bar is the check, which can't say how far it is.</summary>
    const double CopyShare = 90;

    readonly StateMachine<CopyPhase> _flow = new(Flows.CopyDisc);
    string? _doneFor;

    /// <summary>Where the step is in <see cref="Flows.CopyDisc"/>.</summary>
    public CopyPhase Phase
    {
        get => _flow.State;
        private set
        {
            if (!_flow.Move(value)) return;
            Raise(); Raise(nameof(IsBusy)); Raise(nameof(IsFailed)); Raise(nameof(IsSuccess)); Raise(nameof(IsCancelled));
            Raise(nameof(CanRetry)); Raise(nameof(IsWorking)); Raise(nameof(CanGoNext)); Raise(nameof(CanTakeOut));
            Platform.RequeryCommands();
        }
    }

    public bool IsBusy => Phase is CopyPhase.Copying or CopyPhase.Checking;
    public bool IsFailed => Phase is CopyPhase.Failed;
    public bool IsCancelled => Phase is CopyPhase.Cancelled;
    public bool IsSuccess => Phase is CopyPhase.Verified;
    public bool CanRetry => Session.Source is not null && Phase is CopyPhase.Failed or CopyPhase.Cancelled;
    /// <summary>It was copied from a drive, which doesn't need it any more.</summary>
    public bool CanTakeOut => IsSuccess && Session.Source is { IsImage: false };
    public override bool IsWorking => IsBusy;
    public override bool CanGoNext => IsSuccess;
    protected override bool CanStart => Session.Source is not null;

    public override void OnEnter()
    {
        if (Session.Source is { } source)
        {
            if (!IsSuccess || _doneFor != Key(source) || Session.Copy is not { IsThere: true })
                _ = RunAsync();
        }
        else if (Session.Copy is { } copy)
        {
            _doneFor = null;
            Clear();
            if (copy.IsThere)
                ShowDone(copy);
            else
                Fail("The copy of your factory disc isn't on this " + Os.Computer + " any more. Go back to Factory Maps and choose your disc or an image of it.");
        }
    }

    /// <summary>Changes when the disc or image does, so that it's copied again.</summary>
    static string Key(DiscCandidate source) =>
        source.Id + (source.IsImage && File.Exists(source.Path) ? "|" + File.GetLastWriteTimeUtc(source.Path).Ticks : "");

    protected override async Task WorkAsync(CancellationToken ct)
    {
        var source = Session.Source!;
        var key = Key(source);
        Session.Copy = null;
        Phase = CopyPhase.Copying;
        Status = source.IsImage ? "Copying the image…" : $"Copying your disc to this {Os.Computer}…";
        string? sectors = null, copy = null;
        try
        {
            await Task.Run(ClearUnfinished, ct);
            copy = NewFile();
            if (!source.IsImage)
            {
                AppLog.Write("copy disc: reading the disc in the drive");
                await DiscReader.CopyAsync(() => Session.Tools.OpenDisc(source.Path), sectors = NewFile(), new Progress<DiscProgress>(p =>
                {
                    if (Phase != CopyPhase.Copying)
                        return;
                    Percent = CopyShare * p.Done / p.Total;
                    Detail = $"{p.Done / 1e6:N0} of {p.Total / 1e6:N0} MB";
                }), ct);
            }
            Phase = CopyPhase.Checking;
            Percent = CopyShare;
            Status = "Checking that OpenLion can build from it…";
            Detail = "";
            var result = await Session.Tools.Save(sectors ?? source.Path, copy, ct);
            AppLog.Write($"copy disc: ok={result.Ok}, number {result.Number}, {result.Bytes} bytes" + (result.Ok ? "" : ", " + Nameless(result.Reason)));
            if (!result.Ok)
            {
                Fail(result.Error, result.WorthReporting ? result : null);
                return;
            }
            Session.Copy = Keep(copy, result);
            Session.State.DiscCopy = Session.Copy;
            Session.SaveState();
            _doneFor = key;
            ShowDone(Session.Copy);
        }
        catch (Exception e) when (e is not OperationCanceledException)
        {
            AppLog.Write("copy disc: failed: " + Describe(e));
            Fail(source is { IsImage: false } && e is IOException && !Directory.Exists(source.Path)
                ? "The disc was taken out before it was copied. Put it back in and try again." : DiscSession.Explain(e));
        }
        finally
        {
            // a stopped engine leaves its own unfinished file
            await Task.Run(() => Delete(copy, copy is null ? null : copy + Unfinished, sectors), CancellationToken.None);
        }
    }

    protected override void Stopped()
    {
        AppLog.Write("copy disc: stopped");
        Phase = CopyPhase.Cancelled;
        Status = "Stopped. Press Try Again to start over.";
        Detail = "";
    }

    void ShowDone(DiscCopyRecord copy)
    {
        Percent = 100;
        Status = "Done. OpenLion can build from your disc.";
        Detail = $"{copy.Describe()}, {copy.Bytes / 1e6:N0} MB, copied and checked.";
        Warning = copy.Warning;
        Phase = CopyPhase.Verified;
    }

    void Fail(string message, DiscCheckResult? toReport = null)
    {
        Status = message;
        Detail = "";
        if (toReport is not null)
            Report("copy disc", Nameless(toReport.Reason), [.. toReport.Log.Select(Nameless)]);
        Phase = CopyPhase.Failed;
    }

    static string NewFile() => Path.Combine(AppPaths.DiscsFolder, Guid.NewGuid().ToString("N") + Unfinished);

    /// <summary>Only a copy that passed gets a name that will be used again.</summary>
    static DiscCopyRecord Keep(string copy, DiscCheckResult result)
    {
        var path = Path.Combine(AppPaths.DiscsFolder, $"{result.Number}-{result.Sha256[..8]}.iso");
        File.Move(copy, path, overwrite: true);
        return new DiscCopyRecord(path, result.Number, result.Year, result.Sha256, result.Bytes, result.Warning);
    }

    /// <summary>What a crash left behind.</summary>
    static void ClearUnfinished()
    {
        Directory.CreateDirectory(AppPaths.DiscsFolder);
        Delete(Directory.GetFiles(AppPaths.DiscsFolder, "*" + Unfinished));
    }

    static void Delete(params string?[] files)
    {
        foreach (var file in files)
        {
            try
            {
                if (file is not null)
                    File.Delete(file);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                AppLog.Write("copy disc: an unfinished copy is still in use, left for next time");
            }
        }
    }
}
