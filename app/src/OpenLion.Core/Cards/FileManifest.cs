using System.Globalization;
using System.Text;

namespace OpenLion.Core.Cards;

/// <summary>One file of a card: path relative to the card root ("navigation/..."), size,
/// last-write time (local, as FAT stores it) and SHA-256. Same TSV layout as
/// docs/reference/manifest_sha256.tsv.</summary>
public sealed record ManifestEntry(string Path, long Size, DateTime MTime, string Sha256);

public static class FileManifest
{
    const string Header = "path\tsize\tmtime\tsha256";
    const string TimeFormat = "yyyy-MM-dd HH:mm:ss";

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
