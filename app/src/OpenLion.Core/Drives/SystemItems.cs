namespace OpenLion.Core.Drives;

/// <summary>The files and folders Windows and macOS put on any drive they open. They are never counted as
/// something on a card, and never copied from one card to another.</summary>
public static class SystemItems
{
    static readonly HashSet<string> Names = new(StringComparer.OrdinalIgnoreCase)
    {
        "System Volume Information", "$RECYCLE.BIN", "RECYCLER", "Thumbs.db", "desktop.ini",
        ".Spotlight-V100", ".fseventsd", ".Trashes", ".TemporaryItems", ".DS_Store", ".metadata_never_index",
        ".apdisk", ".VolumeIcon.icns", ".DocumentRevisions-V100", ".com.apple.timemachine.donotpresent",
    };

    public static bool Includes(string name) => Names.Contains(name) || name.StartsWith("._", StringComparison.Ordinal);

    /// <summary>Whether a path is one of them, or inside one.</summary>
    public static bool IncludesPath(string relativePath) => relativePath.Split('/', '\\').Any(Includes);
}
