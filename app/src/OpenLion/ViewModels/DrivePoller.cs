using OpenLion.Core;

namespace OpenLion.ViewModels;

/// <summary>Re-reads what's in the drives every 2 s on a background thread (a slow card reader must
/// not freeze the window) and hands the result to the UI thread.</summary>
public sealed class DrivePoller<T>
{
    readonly IUiTimer _timer;
    readonly Func<T> _readDrives;
    Task _look = Task.CompletedTask;
    bool _running;

    /// <summary>Never raised after <see cref="Stop"/>, however late a slow drive answers.</summary>
    public event Action<T>? Updated;

    public DrivePoller(Func<T> readDrives)
    {
        _readDrives = readDrives;
        _timer = Platform.CreateTimer(TimeSpan.FromSeconds(2), () => _ = LookAsync());
    }

    public void Start()
    {
        _running = true;
        _timer.Start();
        _ = LookAsync();
    }

    public void Stop()
    {
        _running = false;
        _timer.Stop();
    }

    /// <summary>Looks now, or joins the look that's under way.</summary>
    public Task LookAsync() => _look.IsCompleted ? _look = PollAsync() : _look;

    async Task PollAsync()
    {
        try
        {
            var drives = await Task.Run(_readDrives);
            if (_running)
                Updated?.Invoke(drives);
        }
        catch (Exception e)
        {
            AppLog.Write("drives: couldn't read the list, trying again in 2 s: " + e); // nobody awaits a timer tick
        }
    }
}
