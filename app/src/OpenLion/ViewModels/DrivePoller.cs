using OpenLion.Core;
using OpenLion.Core.Drives;

namespace OpenLion.ViewModels;

/// <summary>Re-reads the drive list every 2 s on a background thread (a slow card reader must
/// not freeze the window) and hands the result to the UI thread.</summary>
public sealed class DrivePoller
{
    readonly IUiTimer _timer;
    readonly Func<List<DriveSnapshot>> _readDrives;
    bool _running, _busy;

    /// <summary>Never raised after <see cref="Stop"/>, however late a slow drive answers.</summary>
    public event Action<IReadOnlyList<DriveSnapshot>>? Updated;

    public DrivePoller(Func<List<DriveSnapshot>> readDrives)
    {
        _readDrives = readDrives;
        _timer = Platform.CreateTimer(TimeSpan.FromSeconds(2), async () => await PollAsync());
    }

    public void Start()
    {
        _running = true;
        _timer.Start();
        _ = PollAsync();
    }

    public void Stop()
    {
        _running = false;
        _timer.Stop();
    }

    async Task PollAsync()
    {
        if (_busy)
            return;
        _busy = true;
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
        finally
        {
            _busy = false;
        }
    }
}
