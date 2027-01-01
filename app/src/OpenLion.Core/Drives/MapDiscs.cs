using System.Text.RegularExpressions;

namespace OpenLion.Core.Drives;

/// <summary>A VY/VZ map disc in a disc drive, by what it says about itself. Whether OpenLion can use it is only
/// known once the whole disc has been read.</summary>
/// <param name="Root">Where the disc is mounted ("D:\", "/Volumes/NAV_DB").</param>
/// <param name="Number">The disc's own number (21373).</param>
/// <param name="Year">The year its map was made.</param>
public sealed record MapDisc(string Root, int Number, int Year);

/// <summary>Finds map discs in the disc drives. Reads only. Discs are kept apart from <see cref="DriveService"/>'s drives,
/// because nothing that writes a card should ever see them.</summary>
public static partial class MapDiscs
{
    const string MapFile = "carindb", AboutFile = "BIBLIOGR";

    public static List<MapDisc> InDrives() =>
        [.. DriveInfo.GetDrives().Where(d => d.DriveType == DriveType.CDRom).Select(d => TryRead(d.RootDirectory.FullName)).OfType<MapDisc>()];

    /// <summary>The map disc mounted at <paramref name="root"/>, or null for an empty drive, any other disc, and
    /// one that's pulled out meanwhile.</summary>
    public static MapDisc? TryRead(string root)
    {
        try
        {
            var map = new FileInfo(Path.Combine(root, MapFile));
            return map.Exists && DiscNumber().Match(File.ReadAllText(Path.Combine(root, AboutFile))) is { Success: true } m
                ? new MapDisc(root, int.Parse(m.Groups[1].Value), map.LastWriteTime.Year)
                : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    [GeneratedRegex(@"\bCD-ID\s+([0-9]{1,9})\b")]
    private static partial Regex DiscNumber();
}
