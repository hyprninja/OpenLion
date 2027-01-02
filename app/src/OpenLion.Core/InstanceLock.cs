namespace OpenLion.Core;

/// <summary>Held while OpenLion is open, so that two copies never work in the same folder at once: they would
/// overwrite each other's settings, copies and builds. The system lets go of it however OpenLion ends, and each
/// user has a working folder, and so a lock, of their own.</summary>
public sealed class InstanceLock : IDisposable
{
    public const string AlreadyOpen = "OpenLion is already open. Use the window that's open, or quit it first.";

    readonly FileStream? _file;

    InstanceLock(FileStream? file) => _file = file;

    static string FilePath => Path.Combine(AppPaths.Root, "open.lock");

    /// <summary>Takes the lock, or returns null when another OpenLion has it.</summary>
    public static InstanceLock? TryTake()
    {
        try
        {
            Directory.CreateDirectory(AppPaths.Root);
            return new InstanceLock(new FileStream(FilePath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None));
        }
        catch (IOException) when (File.Exists(FilePath))
        {
            return null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            AppLog.Write("start: no lock in the working folder: " + e.Message);
            return new InstanceLock(null);      // it's no reason not to open
        }
    }

    public void Dispose() => _file?.Dispose();
}
