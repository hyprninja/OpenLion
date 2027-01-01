using System.Diagnostics;
using System.IO;
using System.Windows.Input;
using OpenLion.Core;
using OpenLion.Core.Reports;

namespace OpenLion.ViewModels;

/// <summary>What the map disc's steps that run one long job (copy, build) have in common: its progress, stopping it, and
/// a report when it fails. Each has its own phases.</summary>
public abstract class DiscJobStep : StepViewModel
{
    protected DiscSession Session { get; }
    CancellationTokenSource? _stop;
    double _percent;
    string _status = "", _detail = "", _warning = "";
    string? _reportPath;

    protected DiscJobStep(string title, DiscSession session) : base(title)
    {
        Session = session;
        StartCommand = new RelayCommand(() => _ = RunAsync(), () => !IsWorking && CanStart);
        CancelCommand = new RelayCommand(() => _stop?.Cancel(), () => IsWorking);
        OpenIssueCommand = new RelayCommand(() => Open(ErrorReport.IssueUrl));
        OpenIssuesCommand = new RelayCommand(() => Open(ErrorReport.IssuesUrl));
        ShowReportCommand = new RelayCommand(() => Platform.RevealFile(_reportPath!), () => HasReport);
    }

    public ICommand StartCommand { get; }
    public ICommand CancelCommand { get; }
    public ICommand OpenIssueCommand { get; }
    public ICommand OpenIssuesCommand { get; }
    public ICommand ShowReportCommand { get; }

    public double Percent { get => _percent; protected set => Set(ref _percent, value); }
    public string Status { get => _status; protected set => Set(ref _status, value); }
    public string Detail { get => _detail; protected set => Set(ref _detail, value); }
    public string Warning { get => _warning; protected set { if (Set(ref _warning, value)) Raise(nameof(HasWarning)); } }
    public bool HasWarning => Warning.Length > 0;
    /// <summary>It failed in a way that's worth reporting, and the report was saved.</summary>
    public bool HasReport => _reportPath is not null;

    protected abstract bool CanStart { get; }

    /// <summary>The job itself. It handles its own failures; being stopped is an <see cref="OperationCanceledException"/>.</summary>
    protected abstract Task WorkAsync(CancellationToken ct);
    protected abstract void Stopped();

    protected async Task RunAsync()
    {
        if (IsWorking || !CanStart)
            return;
        using var stop = _stop = new CancellationTokenSource();
        Clear();
        using var awake = new KeepAwake();
        try
        {
            await WorkAsync(stop.Token);
        }
        catch (OperationCanceledException)
        {
            Stopped();
        }
        finally
        {
            if (_stop == stop)              // not when the owner has tried again already
                _stop = null;
        }
    }

    /// <summary>Takes what an earlier job said off the page.</summary>
    protected void Clear()
    {
        _reportPath = null;
        Raise(nameof(HasReport));
        Percent = 0;
        Status = Detail = Warning = "";
    }

    public override void OnLeave() => _stop?.Cancel();

    /// <param name="reason">What went wrong, without naming any file: reports end up on GitHub.</param>
    protected void Report(string step, string reason, IReadOnlyList<string> log)
    {
        try
        {
            _reportPath = ErrorReport.Write(new ReportInput { Step = step, Message = reason, EngineLog = log });
            Detail = $"A report was saved to {_reportPath}";
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            Detail = "The error report couldn't be saved: " + e.Message;
        }
        Raise(nameof(HasReport));
    }

    /// <summary>What the engine says about the owner's files, for the log and reports.</summary>
    protected string Nameless(string text)
    {
        if (Session.Source is { IsImage: true } source)
            text = ErrorReport.WithoutFile(text, source.Path, "%IMAGE%");
        foreach (var file in Session.Osm ?? [])
            text = ErrorReport.WithoutFile(text, file.Path);
        if (Session.Gnaf is { } gnaf)
            text = ErrorReport.WithoutFile(text, gnaf.Path);
        return ErrorReport.Sanitize(text);
    }

    /// <summary>An exception for the log: its kind and where it came from. Its message can name a file.</summary>
    protected static string Describe(Exception e) => $"{e.GetType().Name} 0x{e.HResult:X8}{Environment.NewLine}{e.StackTrace}";

    static void Open(string url) => Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
}
