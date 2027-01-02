using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Windows.Input;
using OpenLion.Core;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Flow;
using OpenLion.Core.Reports;

namespace OpenLion.ViewModels;

/// <summary>The two kinds of factory maps. Each has steps of its own.</summary>
public enum MapKind { Card, Disc }

public enum MapsPhase { Looking, Checking, Choosing, Chosen, NotUsable }

/// <summary>Factory maps that were found, as listed on the Factory Maps page.</summary>
public abstract record FactoryCandidate
{
    public abstract MapKind Kind { get; }
    /// <summary>Stays the same while the card, disc or image does.</summary>
    public abstract string? Id { get; }
    public abstract string Heading { get; }
    public abstract string Version { get; }
    public virtual string Details => "";
    public virtual string Hint => "";

    /// <summary>Equal keys mean nothing about it has changed. A card's own record never compares equal, as it holds a list.</summary>
    public static object Key(FactoryCandidate c) => c is CardCandidate card ? (card.Drive, card.Version, card.Details) : c;

    // Screen readers and UI Automation read the item's name from this.
    public sealed override string ToString() => $"{Heading}: {Version}";
}

public sealed record CardCandidate(DriveSnapshot Drive, NavigationCard? Card) : FactoryCandidate
{
    public override MapKind Kind => MapKind.Card;
    public override string? Id => Drive.VolumeGuidPath;
    public override string Heading => Drive.ToString();
    public override string Version => Card?.DisplayName ?? "Navigation folder found, but the card's version file is missing";
    public override string Details => Card is null ? "" :
        string.Join(Environment.NewLine, Card.Databases.Select(d =>
            $"{d.Folder}: {d.Name}, {d.Area}{(d.FolderExists ? "" : " (folder missing)")}"));
    public override string Hint => Drive.IsReadOnly
        ? $"Write-protected. Good: {Os.Name} can't change this card."
        : Os.IsMac
            ? "Not write-protected. OpenLion mounts it read-only before copying, but macOS may already have put hidden " +
              "index folders on it. For extra safety, eject it, slide its lock switch away from the gold contacts, and put it back."
            : "Not write-protected. For extra safety, take the card out, slide its lock switch away from the gold contacts, and put it back.";
}

/// <param name="Path">The image file, or where the disc is mounted.</param>
/// <param name="Warning">For the owner of a version of the disc we haven't seen before, or "".</param>
public sealed record DiscCandidate(string Path, bool IsImage, int Number, int? Year, string Warning = "") : FactoryCandidate
{
    public override MapKind Kind => MapKind.Disc;
    public override string? Id => $"{Path}|{Number}";
    public override string Heading => "VDO Maps disc" + (Year is { } y ? $", {y}" : "");
    public override string Version => $"Disc number {Number}, {(IsImage ? "from the image" : "in the drive")} {Name}";
    string Name => System.IO.Path.GetFileName(Path) is { Length: > 0 } name ? name : Path.TrimEnd('\\');
}

/// <summary>Choose what to build from: a factory card or map disc in the drives, or a disc image. The steps that follow
/// depend on which kind it is.</summary>
public sealed class FactoryMapsStep : StepViewModel
{
    readonly AppState _state;
    readonly DrivePoller<(List<DriveSnapshot> Drives, List<MapDisc> Discs)> _poller;
    readonly Func<string, CancellationToken, Task<DiscCheckResult>> _checkImage;
    readonly StateMachine<MapsPhase> _flow = new(Flows.Maps);
    CancellationTokenSource? _check;
    FactoryCandidate? _selected;
    DiscCandidate? _image;
    string? _lastId;
    string _problem = "", _reportNote = "", _leftOutNote = "";
    DiscCheckResult? _refused;
    string _refusedImage = "";
    MapKind? _kind;
    MapKind? _savedCopy;
    bool _ownerChose, _refreshing;

    /// <param name="checkImage">Asks the engine about a disc image (tests give their own).</param>
    public FactoryMapsStep(AppState state, Func<List<DriveSnapshot>> readDrives, Func<List<MapDisc>>? readDiscs = null,
        Func<string, CancellationToken, Task<DiscCheckResult>>? checkImage = null) : base("Factory Maps")
    {
        _state = state;
        _checkImage = checkImage ?? DiscCheck.RunAsync;
        readDiscs ??= MapDiscs.InDrives;
        _poller = new(() => (readDrives(), readDiscs()));
        _poller.Updated += Refresh;
        UseSavedCopyCommand = new RelayCommand(() => UseSavedCopy(MapKind.Card), () => HasSavedCopy && !IsChecking);
        UseSavedDiscCommand = new RelayCommand(() => UseSavedCopy(MapKind.Disc), () => HasSavedDisc && !IsChecking);
        ChooseImageCommand = new RelayCommand(() => _ = ChooseImageAsync(), () => !IsChecking);
        CancelCommand = new RelayCommand(() => _check?.Cancel(), () => IsChecking);
        SaveReportCommand = new RelayCommand(SaveReport, () => CanReport);
        OpenIssueCommand = new RelayCommand(() => Open(ErrorReport.IssueUrl));
        OpenIssuesCommand = new RelayCommand(() => Open(ErrorReport.IssuesUrl));
    }

    public ICommand UseSavedCopyCommand { get; }
    public ICommand UseSavedDiscCommand { get; }
    public ICommand ChooseImageCommand { get; }
    public ICommand CancelCommand { get; }
    public ICommand SaveReportCommand { get; }
    public ICommand OpenIssueCommand { get; }
    /// <summary>The address in the warning about a version of the disc we haven't seen.</summary>
    public ICommand OpenIssuesCommand { get; }

    public ObservableCollection<FactoryCandidate> Candidates { get; } = [];
    public FactoryCandidate? Selected
    {
        get => _selected;
        set
        {
            if (value is null && !IsCurrent && !_refreshing) return;    // a list taken off the screen lets go of its choice
            if (!Set(ref _selected, value) || _refreshing) return;
            _ownerChose = value is not null;
            Settle();
        }
    }

    /// <summary>Where the step is in <see cref="Flows.Maps"/>. Worked out by <see cref="Settle"/>.</summary>
    public MapsPhase Phase => _flow.State;
    /// <summary>Which steps to list; null until something is chosen.</summary>
    public MapKind? Kind { get => _kind; private set => Set(ref _kind, value); }

    public bool NoneFound => Candidates.Count == 0;
    public bool IsWaiting => NoneFound && !IsChecking;
    public bool IsChecking => Phase == MapsPhase.Checking;
    public override bool IsWorking => IsChecking;
    public override bool CanGoNext => Phase == MapsPhase.Chosen;
    public override string NextHint => Phase switch
    {
        MapsPhase.Checking => "",
        _ => NoneFound ? "Insert your factory card or map disc, or choose a disc image, to continue." : "Choose your factory maps to continue.",
    };

    /// <summary>Why an inserted card isn't in the list: OpenLion wrote it, or macOS won't let OpenLion
    /// read it ("" when there are none).</summary>
    public string LeftOutNote { get => _leftOutNote; private set { if (Set(ref _leftOutNote, value)) Raise(nameof(HasLeftOut)); } }
    public bool HasLeftOut => LeftOutNote.Length > 0;

    /// <summary>What to know before using the chosen disc, or "".</summary>
    public string Warning => (Selected as DiscCandidate)?.Warning ?? "";
    public bool HasWarning => Warning.Length > 0;

    /// <summary>Why the chosen image can't be used, or "".</summary>
    public string Problem { get => _problem; private set { if (Set(ref _problem, value)) Raise(nameof(HasProblem)); } }
    public bool HasProblem => Problem.Length > 0;
    /// <summary>Which image <see cref="Problem"/> is about: another one may be chosen.</summary>
    public string RefusedImage => Path.GetFileName(_refusedImage);
    public bool CanReport => HasProblem && _refused is { WorthReporting: true };
    /// <summary>Where the report was saved, or why it wasn't.</summary>
    public string ReportNote { get => _reportNote; private set { if (Set(ref _reportNote, value)) Raise(nameof(HasReportNote)); } }
    public bool HasReportNote => ReportNote.Length > 0;

    /// <summary>A verified copy of a factory card from an earlier run is still on this PC, made by
    /// OpenLion 1.3 or later (older copies left out the card's config/ and other root folders).</summary>
    public bool HasSavedCopy => _state.UsableFactoryCopy() is not null;
    public string SavedCopyText => _state.Factory is { } f
        ? $"{CardNames.Display(f.CardVersion) ?? "Factory card"}{(f.Label.Length > 0 ? $" (label {f.Label})" : "")}, {f.TotalBytes / 1e9:N1} GB card, copied and checked."
        : "";

    /// <summary>A checked copy of a map disc from an earlier run is still on this PC.</summary>
    public bool HasSavedDisc => _state.UsableDiscCopy() is not null;
    public string SavedDiscText => _state.DiscCopy is { } copy ? copy.Describe() + ", copied and checked." : "";

    /// <summary>The owner chose the copy from an earlier run, whatever is in the drives.</summary>
    public bool UsesSavedCopy => _savedCopy is not null;

    /// <summary>Raised when the user picks the card or disc copied in an earlier run: go straight to the Maps step.</summary>
    public event Action? SkipCopyRequested;

    void UseSavedCopy(MapKind kind)
    {
        _savedCopy = kind;
        Settle();
        SkipCopyRequested?.Invoke();
    }

    async Task ChooseImageAsync()
    {
        var path = await Platform.PickFileAsync("Choose a disc image",
            "Disc images (*.iso, *.bin, *.cue, *.img, *.ccd)|*.iso;*.bin;*.cue;*.img;*.ccd|All files|*.*");
        if (path is not null && IsCurrent && !IsChecking)
            await UseImageAsync(path);
    }

    /// <summary>Checks a disc image and chooses it if OpenLion can build from it.</summary>
    public async Task UseImageAsync(string path)
    {
        using var check = _check = new CancellationTokenSource();
        Forget();
        Settle();
        DiscCheckResult? result = null;
        try
        {
            AppLog.Write("maps: checking a disc image");        // its name could say whose it is
            result = await _checkImage(path, check.Token);
        }
        catch (OperationCanceledException)
        {
            AppLog.Write("maps: check stopped");
        }
        catch (Exception e)
        {
            result = new DiscCheckResult { Error = e.Message, Reason = e.ToString(), WorthReporting = true };
        }
        _check = null;
        if (result is { Ok: true })
            Choose(new DiscCandidate(path, IsImage: true, result.Number, result.Year, result.Warning));
        else if (result is not null)
        {
            if (_image?.Path == path)
                Drop(_image);               // it was good when it was last checked
            _refused = result;
            _refusedImage = path;
            Raise(nameof(RefusedImage));
            Problem = result.Error;
            AppLog.Write("maps: image refused: " + WithoutNames(result.Reason));
        }
        Settle();
    }

    void Choose(DiscCandidate image)
    {
        if (_image is not null)
            Drop(_image);
        _image = image;
        Candidates.Add(image);
        Selected = image;
    }

    void Drop(DiscCandidate image)
    {
        _refreshing = true;
        Candidates.Remove(image);
        if (Selected == image)
            Selected = null;
        _refreshing = false;
        _image = null;
    }

    void Refresh((List<DriveSnapshot> Drives, List<MapDisc> Discs) now)
    {
        var (factory, openLion) = FactoryCards.Split(now.Drives, _state.WrittenByOpenLion);
        if (_image is not null && !File.Exists(_image.Path))
            _image = null;
        List<FactoryCandidate> found =
        [
            .. factory.Select(d => new CardCandidate(d, SafeRead(d.Root))),
            .. now.Discs.Select(d => new DiscCandidate(d.Root, IsImage: false, d.Number, d.Year)),
        ];
        if (_image is not null)
            found.Add(_image);
        LeftOutNote = string.Join(" ", new[] { FactoryCards.OpenLionNote(openLion), FactoryCards.NoAccessNote(now.Drives) }
            .Where(n => n.Length > 0));

        // The page looks every 2 s. Making an unchanged list again would take the keyboard out of it.
        bool changed = !found.Select(FactoryCandidate.Key).SequenceEqual(Candidates.Select(FactoryCandidate.Key));
        if (!changed)
            found = [.. Candidates];

        var kept = Selected is { } s ? found.FirstOrDefault(c => c.Kind == s.Kind && c.Id == s.Id) : null;
        _ownerChose &= kept is not null;
        bool bothKinds = found.Select(c => c.Kind).Distinct().Count() > 1;
        if (bothKinds && !_ownerChose)
            kept = null;                // what was chosen for the owner isn't any more, now that there's a real choice
        _refreshing = true;             // emptying the list deselects the card for a moment
        if (changed)
        {
            Candidates.Clear();
            foreach (var c in found)
                Candidates.Add(c);
        }
        Selected = kept ?? (found.Count == 1 ? found[0] : null);
        _refreshing = false;
        Settle();
    }

    /// <summary>Works out the phase and the kind of steps from what's found, chosen, being checked and refused.</summary>
    void Settle()
    {
        if (Selected?.Id != _lastId)
        {
            _lastId = Selected?.Id;
            if (Selected is not null)
            {
                if (_ownerChose)
                    Forget();               // otherwise the owner may not have read it yet
                AppLog.Write($"maps: {(_ownerChose ? "chose" : "found")} a {Selected.Kind}, {(Selected is DiscCandidate d ? d.Heading : Selected.Version)}");
            }
        }
        _flow.Move(_check is not null ? MapsPhase.Checking
            : Selected is not null || UsesSavedCopy ? MapsPhase.Chosen
            : HasProblem ? MapsPhase.NotUsable
            : NoneFound ? MapsPhase.Looking : MapsPhase.Choosing);
        Kind = _savedCopy ?? Selected?.Kind;
        Raise(nameof(Phase)); Raise(nameof(IsChecking)); Raise(nameof(NoneFound)); Raise(nameof(IsWaiting)); Raise(nameof(Warning)); Raise(nameof(HasWarning));
        Raise(nameof(CanReport)); Raise(nameof(CanGoNext));
    }

    /// <summary>Takes the reason for a refused image off the page.</summary>
    void Forget()
    {
        Problem = ReportNote = "";
        _refused = null;
    }

    void SaveReport()
    {
        try
        {
            var path = ErrorReport.Write(new ReportInput
            {
                Step = "disc check",
                Message = WithoutNames(_refused!.Reason),
                EngineLog = [.. _refused.Log.Select(WithoutNames)],
            });
            ReportNote = $"A report was saved to {path}";
            Platform.RevealFile(path);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            ReportNote = "The report couldn't be saved: " + e.Message;
        }
    }

    /// <summary>People name files after themselves, and logs and reports end up on GitHub. What the engine says to the
    /// owner can name files too, so neither ever holds that.</summary>
    string WithoutNames(string text) =>
        ErrorReport.Sanitize(ErrorReport.WithoutFile(text, _refusedImage, "%IMAGE%"));

    static NavigationCard? SafeRead(string root)
    {
        try { return NavigationCard.TryRead(root); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    static void Open(string url) => Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });

    /// <summary>Looks at the drives now, or joins the look that's under way.</summary>
    public Task LookAsync() => _poller.LookAsync();

    public override void OnEnter()
    {
        _savedCopy = null;
        Raise(nameof(HasSavedCopy)); Raise(nameof(SavedCopyText)); Raise(nameof(HasSavedDisc)); Raise(nameof(SavedDiscText));
        Forget();
        Settle();
        _poller.Start();
    }

    public override void OnLeave() => _poller.Stop();
}
