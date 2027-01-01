namespace OpenLion.Core.Drives;

/// <summary>Where macOS lets a program read a disc's sectors.</summary>
public static class DiscDevice
{
    /// <summary>The raw device the disc is mounted from: /dev/rdisk4 for /dev/disk4, which goes through a cache.</summary>
    /// <param name="root">Where the disc is mounted, e.g. "/Volumes/NAV_DB".</param>
    public static string Of(string root) =>
        DiskUtil.Info(root)?.Str("DeviceNode")?.Replace("/dev/disk", "/dev/rdisk") ??
        throw new DiskUtilException("The disc isn't in the drive any more.");
}
