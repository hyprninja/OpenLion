using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using OpenLion.Core.Drives;

namespace OpenLion.Core.Cards;

/// <summary>One file of a card: path relative to the card root ("navigation/..."), size,
/// last-write time (local, as FAT stores it) and SHA-256. Same TSV layout as
/// docs/reference/manifest_sha256.tsv.</summary>
public sealed record ManifestEntry(string Path, long Size, DateTime MTime, string Sha256);

public static class FileManifest
{
    const string Header = "path\tsize\tmtime\tsha256";
    const string TimeFormat = "yyyy-MM-dd HH:mm:ss";

    /// <summary>What the paths of a navigation/ folder's files start with.</summary>
    public const string Navigation = "navigation/";

    /// <summary>Where the list of a folder's files is kept: beside it, so that it never ends up on a card.</summary>
    public static string PathFor(string folder) => folder + ".tsv";

    /// <summary>Lists a folder's files with their hashes.</summary>
    /// <param name="prefix">What goes in front of each path: <see cref="Navigation"/>, or "".</param>
    public static List<ManifestEntry> Of(string folder, string prefix, CancellationToken ct = default)
    {
        var list = new List<ManifestEntry>();
        foreach (var (path, file) in FilesIn(folder, prefix))
        {
            ct.ThrowIfCancellationRequested();
            list.Add(new ManifestEntry(path, file.Length, file.LastWriteTime, CardCopier.Sha256File(file.FullName)));
        }
        return list;
    }

    /// <summary>The first thing in a folder that isn't as listed, or null. What the system itself puts in folders
    /// (.DS_Store) doesn't matter.</summary>
    /// <param name="checkContents">Reads every file. Otherwise only names and sizes are compared, which is quick.</param>
    public static string? Damage(IReadOnlyCollection<ManifestEntry> expected, string folder, string prefix, bool checkContents,
        CancellationToken ct = default)
    {
        if (!Directory.Exists(folder))
            return "the folder is missing";
        if (expected.Count == 0 && prefix == Navigation)
            return "the list of its files is empty";
        var there = FilesIn(folder, prefix).ToDictionary(f => f.Path, f => f.File, StringComparer.Ordinal);
        foreach (var e in WithoutSystemItems(expected))
        {
            ct.ThrowIfCancellationRequested();
            if (!there.Remove(e.Path, out var file))
                return $"{e.Path} is missing";
            if (file.Length != e.Size)
                return $"{e.Path} has the wrong size";
            if (checkContents && CardCopier.Sha256File(file.FullName) != e.Sha256)
                return $"{e.Path} has changed";
        }
        return there.Keys.FirstOrDefault() is { } extra ? $"{extra} doesn't belong there" : null;
    }

    /// <summary>An error that means the files or their list are damaged or gone. Any other, such as a file another
    /// program has open, can pass.</summary>
    public static bool IsDamage(Exception e) => e is InvalidDataException or FileNotFoundException or DirectoryNotFoundException;

    public static IEnumerable<ManifestEntry> WithoutSystemItems(IEnumerable<ManifestEntry> entries) =>
        entries.Where(e => !SystemItems.IncludesPath(e.Path));

    /// <summary>The same for two folders only when every file in them is.</summary>
    public static string Fingerprint(IEnumerable<ManifestEntry> entries) =>
        Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(
            string.Concat(entries.OrderBy(e => e.Path, StringComparer.Ordinal).Select(e => $"{e.Path}\t{e.Sha256}\n")))));

    static IEnumerable<(string Path, FileInfo File)> FilesIn(string folder, string prefix) =>
        new DirectoryInfo(folder).EnumerateFiles("*", new EnumerationOptions { RecurseSubdirectories = true, AttributesToSkip = 0 })
            .Select(f => (Path: prefix + Path.GetRelativePath(folder, f.FullName).Replace('\\', '/'), File: f))
            .Where(f => !SystemItems.IncludesPath(f.Path));

    public static void Write(string tsvPath, IEnumerable<ManifestEntry> entries)
    {
        var sb = new StringBuilder(Header).Append('\n');
        foreach (var e in entries.OrderBy(e => e.Path, StringComparer.Ordinal))
            sb.Append(e.Path).Append('\t').Append(e.Size.ToString(CultureInfo.InvariantCulture)).Append('\t')
              .Append(e.MTime.ToString(TimeFormat, CultureInfo.InvariantCulture)).Append('\t')
              .Append(e.Sha256).Append('\n');
        File.WriteAllText(tsvPath, sb.ToString(), new UTF8Encoding(false));
    }

    public static List<ManifestEntry> Read(string tsvPath) => Parse(File.ReadAllLines(tsvPath, Encoding.UTF8));

    /// <exception cref="InvalidDataException">A file row whose size or time can't be read.</exception>
    public static List<ManifestEntry> Parse(IEnumerable<string> lines)
    {
        var list = new List<ManifestEntry>();
        int n = 1;
        foreach (var line in lines.Skip(1))
        {
            n++;
            var f = line.Split('\t');
            if (f.Length < 4 || f[3].Length != 64)
                continue; // directory rows or blank lines
            if (!long.TryParse(f[1], NumberStyles.None, CultureInfo.InvariantCulture, out var size) ||
                !DateTime.TryParseExact(f[2], TimeFormat, CultureInfo.InvariantCulture, DateTimeStyles.None, out var time))
                throw new InvalidDataException($"File list line {n} is damaged: size '{f[1]}', time '{f[2]}'.");
            list.Add(new ManifestEntry(f[0], size, time, f[3].ToLowerInvariant()));
        }
        return list;
    }
}
