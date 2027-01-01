namespace OpenLion.Core.Drives;

/// <summary>Where Windows lets a program read a disc's sectors. Mac/DiscDevice.cs stands in for this on macOS.</summary>
public static class DiscDevice
{
    /// <param name="root">The disc's drive, e.g. "D:\".</param>
    public static string Of(string root) => @"\\.\" + root.TrimEnd('\\');
}
