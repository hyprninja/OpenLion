using System.ComponentModel;
using System.Windows.Input;
using OpenLion.Core;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;

namespace OpenLion.ViewModels;

/// <summary>The wizard: two opening steps, then the steps for the kind of factory maps chosen there.</summary>
public sealed class MainViewModel : ObservableObject
{
    readonly AppState _state = AppState.Load();
    readonly Func<List<DriveSnapshot>> _readDrives;
    readonly IReadOnlyList<StepViewModel> _opening;
    readonly FactoryMapsStep _maps;
    /// <summary>The steps for each kind of maps chosen so far. A card pulled out and put back finds the choices made
    /// for it, until the owner goes on with the other kind.</summary>
    readonly Dictionary<MapKind, StepViewModel[]> _workflows = [];
    Session? _cardSession;
    int _index;

    /// <summary>The steps in the list. Only the opening ones until there's something to work from.</summary>
    public IReadOnlyList<StepViewModel> Steps { get; private set; }
    public StepViewModel Current => Steps[_index];
    public int Index => _index;
    public bool HasBack => _index > 0;
    public bool HasNext => Steps == _opening || _index < Steps.Count - 1;
    /// <summary>The new card is written: show Quit.</summary>
    public bool HasQuit => Current.IsFinished;
    /// <summary>Why Next is greyed out, shown beside it.</summary>
    public string NextHint => Current.CanGoNext ? "" : Current.NextHint;
    public ICommand NextCommand { get; }
    public ICommand BackCommand { get; }

    /// <param name="readDrives">Reads the drives connected right now (tests give their own).</param>
    /// <param name="readDiscs">Reads the map discs in the disc drives.</param>
    /// <param name="checkImage">Asks the engine about a disc image.</param>
    public MainViewModel(Func<List<DriveSnapshot>>? readDrives = null, Func<List<MapDisc>>? readDiscs = null,
        Func<string, CancellationToken, Task<DiscCheckResult>>? checkImage = null)
    {
        _readDrives = readDrives ?? DriveService.GetDrives;
        _maps = new FactoryMapsStep(_state, _readDrives, readDiscs, checkImage);
        Steps = _opening = [new WelcomeStep(), _maps];
        foreach (var step in _opening)
            step.PropertyChanged += OnStepChanged;
        _maps.SkipCopyRequested += () =>
        {
            _cardSession!.UseSavedFactoryCopy();
            GoTo(Steps.ToList().FindIndex(st => st is GetOsmStep));
        };
        NextCommand = new RelayCommand(() => GoTo(_index + 1), () => _index < Steps.Count - 1 && Current.CanGoNext);
        BackCommand = new RelayCommand(() => GoTo(_index - 1), () => HasBack && !Current.IsWorking);
        Current.IsCurrent = true;
        Current.OnEnter();
    }

    static StepViewModel[] CardSteps(Session s) =>
    [
        new CopyCardStep(s),
        new GetOsmStep(s) { Section = "What to Include" },
        new SpeedDataStep(s),
        new RoadWarningsStep(s),
        new HouseNumbersStep(s),
        new VoiceStep(s),
        new BuildMapsStep(s) { Section = "Your New Card" },
        new WriteCardStep(s),
    ];

    static StepViewModel[] DiscSteps() =>
    [
        new PlannedStep("Copy Disc"),
        new PlannedStep("Maps") { Section = "What to Include" },
        new PlannedStep("House Numbers"),
        new PlannedStep("Build Maps") { Section = "Your New Disc" },
        new PlannedStep("Burn Disc"),
    ];

    void ListSteps()
    {
        if (_maps.Kind is { } kind && !_workflows.ContainsKey(kind))
        {
            if (kind == MapKind.Card)
                _cardSession = new Session(_readDrives, _state);
            _workflows[kind] = kind == MapKind.Card ? CardSteps(_cardSession!) : DiscSteps();
            foreach (var step in _workflows[kind])
                step.PropertyChanged += OnStepChanged;
        }
        Steps = _maps.Kind is { } chosen ? [.. _opening, .. _workflows[chosen]] : _opening;
        Raise(nameof(Steps)); Raise(nameof(HasNext));
    }

    /// <summary>The owner goes on with what's chosen. The other kind's steps are forgotten: nothing chosen for one
    /// carries into the other.</summary>
    void UseChosenMaps()
    {
        foreach (var other in _workflows.Keys.Where(k => k != _maps.Kind).ToList())
            _workflows.Remove(other);
        if (_maps.Kind != MapKind.Card)
            return;
        var card = _maps.Selected as CardCandidate;
        _cardSession!.FactoryDrive = card?.Drive;
        _cardSession.FactoryCard = card?.Card;
    }

    void OnStepChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(FactoryMapsStep.Kind))
            ListSteps();
        Raise(nameof(NextHint)); Raise(nameof(HasQuit));
        Platform.RequeryCommands();
    }

    void GoTo(int index)
    {
        var from = Current.Title;
        Current.OnLeave();
        if (Current == _maps && index > _index)
            UseChosenMaps();
        Current.IsCurrent = false;
        _index = index;
        for (int i = 0; i < Steps.Count; i++)
            Steps[i].IsPassed = i < _index;
        AppLog.Write($"state: wizard {from} -> {Current.Title}");
        Current.IsCurrent = true;
        Raise(nameof(Current));
        Raise(nameof(Index)); Raise(nameof(HasBack)); Raise(nameof(HasNext)); Raise(nameof(HasQuit)); Raise(nameof(NextHint));
        Current.OnEnter();
    }
}
