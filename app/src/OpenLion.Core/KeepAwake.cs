using System.Runtime.InteropServices;

namespace OpenLion.Core;

/// <summary>Stops Windows going to sleep while a long job runs (the screen may still turn off).
/// Dispose to allow sleep again. The setting belongs to the thread that set it, so a Dispose
/// on another thread (an await that resumed elsewhere) is sent back to the creating thread.</summary>
public sealed partial class KeepAwake : IDisposable
{
    const uint EsContinuous = 0x80000000, EsSystemRequired = 0x00000001;

    [LibraryImport("kernel32.dll")]
    private static partial uint SetThreadExecutionState(uint flags);

    readonly int _thread = Environment.CurrentManagedThreadId;
    readonly SynchronizationContext? _context = SynchronizationContext.Current;
    bool _disposed;

    public KeepAwake() => Set(EsContinuous | EsSystemRequired, "keep the PC awake");

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        if (Environment.CurrentManagedThreadId == _thread)
            Set(EsContinuous, "allow sleep again");
        else if (_context is not null)
            _context.Post(_ => Set(EsContinuous, "allow sleep again"), null);
        else // no way back to the creating thread: its request stays until that thread or the app ends
            AppLog.Write("keep awake: disposed on another thread with no context; sleep is allowed again when OpenLion closes");
    }

    /// <summary>SetThreadExecutionState returns 0 when it fails; the job carries on either way.</summary>
    static void Set(uint flags, string what)
    {
        if (SetThreadExecutionState(flags) == 0)
            AppLog.Write($"keep awake: Windows refused to {what}");
    }
}
