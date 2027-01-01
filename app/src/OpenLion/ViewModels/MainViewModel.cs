using System.ComponentModel;
using System.Windows.Input;
using OpenLion.Core.Drives;

namespace OpenLion.ViewModels;

/// <summary>The wizard: two opening steps, then the steps for the factory maps chosen there.</summary>
public sealed class MainViewModel : ObservableObject
{
    readonly IReadOnlyList<StepViewModel> _opening, _cardSteps;
    readonly FactoryCardStep _factory;
    int _index;

    /// <summary>The steps in the list. Only the opening ones until there's something to work from.</summary>
    public IReadOnlyList<StepViewModel> Steps { get; private set; }
    public StepViewModel Current => Steps[_index];
    public int Index => _index;
    public bool HasBack => _index > 0;
    public bool HasNext => !_factory.HasSource || _index < Steps.Count - 1;
    /// <summary>The new card is written: show Quit.</summary>
    public bool HasQuit => Current.IsFinished;
    /// <summary>Why Next is greyed out, shown beside it.</summary>
    public string NextHint => Current.CanGoNext ? "" : Current.NextHint;
    public ICommand NextCommand { get; }
    public ICommand BackCommand { get; }

    /// <param name="readDrives">Reads the drives connected right now (tests give their own).</param>
    public MainViewModel(Func<List<DriveSnapshot>>? readDrives = null)
    {
        var s = new Session(readDrives);
        _factory = new FactoryCardStep(s);
        _opening = [new WelcomeStep(), _factory];
        _cardSteps =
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
        Steps = _opening;
        foreach (var step in _opening.Concat(_cardSteps))
            step.PropertyChanged += OnStepChanged;
        _factory.SkipCopyRequested += () => GoTo(Steps.ToList().FindIndex(st => st is GetOsmStep));
        NextCommand = new RelayCommand(() => GoTo(_index + 1), () => _index < Steps.Count - 1 && Current.CanGoNext);
        BackCommand = new RelayCommand(() => GoTo(_index - 1), () => HasBack && !Current.IsWorking);
        Current.IsCurrent = true;
        Current.OnEnter();
    }

    void OnStepChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(FactoryCardStep.HasSource))
        {
            Steps = _factory.HasSource ? [.. _opening, .. _cardSteps] : _opening;
            Raise(nameof(Steps)); Raise(nameof(HasNext));
        }
        Raise(nameof(NextHint)); Raise(nameof(HasQuit));
        Platform.RequeryCommands();
    }

    void GoTo(int index)
    {
        var from = Current.Title;
        Current.OnLeave();
        Current.IsCurrent = false;
        _index = index;
        for (int i = 0; i < Steps.Count; i++)
            Steps[i].IsPassed = i < _index;
        OpenLion.Core.AppLog.Write($"state: wizard {from} -> {Current.Title}");
        Current.IsCurrent = true;
        Raise(nameof(Current));
        Raise(nameof(Index)); Raise(nameof(HasBack)); Raise(nameof(HasNext)); Raise(nameof(HasQuit)); Raise(nameof(NextHint));
        Current.OnEnter();
    }
}
