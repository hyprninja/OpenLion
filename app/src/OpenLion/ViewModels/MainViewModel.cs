using System.ComponentModel;
using System.Windows.Input;

namespace OpenLion.ViewModels;

public sealed class MainViewModel : ObservableObject
{
    int _index;

    public IReadOnlyList<StepViewModel> Steps { get; }
    public StepViewModel Current => Steps[_index];
    public int Index => _index;
    public bool HasBack => _index > 0;
    public bool HasNext => _index < Steps.Count - 1;
    /// <summary>The new card is written: show Quit.</summary>
    public bool HasQuit => Current.IsFinished;
    /// <summary>Why Next is greyed out, shown beside it.</summary>
    public string NextHint => Current.CanGoNext ? "" : Current.NextHint;
    public ICommand NextCommand { get; }
    public ICommand BackCommand { get; }

    public MainViewModel()
    {
        var s = new Session();
        Steps =
        [
            new WelcomeStep { Number = 1 },
            new FactoryCardStep(s) { Number = 2, Section = "Your Factory Card" },
            new CopyCardStep(s) { Number = 3 },
            new GetOsmStep(s) { Number = 4, Section = "What to Include" },
            new SpeedDataStep(s) { Number = 5 },
            new RoadWarningsStep(s) { Number = 6 },
            new HouseNumbersStep(s) { Number = 7 },
            new VoiceStep(s) { Number = 8 },
            new BuildMapsStep(s) { Number = 9, Section = "Your New Card" },
            new WriteCardStep(s) { Number = 10 },
        ];
        foreach (var step in Steps)
            step.PropertyChanged += OnStepChanged;
        var factory = Steps.OfType<FactoryCardStep>().Single();
        int osmIndex = Steps.ToList().FindIndex(st => st is GetOsmStep);
        factory.SkipCopyRequested += () => Go(osmIndex - _index);
        NextCommand = new RelayCommand(() => Go(+1), () => HasNext && Current.CanGoNext);
        BackCommand = new RelayCommand(() => Go(-1), () => HasBack && !Current.IsWorking);
        Current.IsCurrent = true;
        Current.OnEnter();
    }

    void OnStepChanged(object? sender, PropertyChangedEventArgs e)
    {
        Raise(nameof(NextHint)); Raise(nameof(HasQuit));
        Platform.RequeryCommands();
    }

    void Go(int delta)
    {
        var from = Current.Title;
        Current.OnLeave();
        Current.IsCurrent = false;
        _index += delta;
        for (int i = 0; i < Steps.Count; i++)
            Steps[i].IsPassed = i < _index;
        OpenLion.Core.AppLog.Write($"state: wizard {from} -> {Current.Title}");
        Current.IsCurrent = true;
        Raise(nameof(Current));
        Raise(nameof(Index)); Raise(nameof(HasBack)); Raise(nameof(HasNext)); Raise(nameof(HasQuit)); Raise(nameof(NextHint));
        Current.OnEnter();
    }
}
