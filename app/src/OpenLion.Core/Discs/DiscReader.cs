using System.Buffers.Binary;

namespace OpenLion.Core.Discs;

/// <summary>A disc couldn't be read. The message is for the owner.</summary>
public sealed class DiscException(string message, Exception? inner = null) : IOException(message, inner);

/// <summary>How far through a disc: bytes done, and about how many there are.</summary>
public readonly record struct DiscProgress(long Done, long Total);

/// <summary>Reads a disc sector by sector, as an image has it. A copy of its files would lose where each one sits on
/// the disc, and the unit goes by that. Nothing here can write to a disc.</summary>
public static class DiscReader
{
    public const int Sector = 2048;
    const int Chunk = 32 * Sector, Tries = 3;
    /// <summary>The longest CD holds 0.9 GB.</summary>
    const long MostBytes = 1L << 30;
    const int VolumeLabel = 16 * Sector, VolumeSectors = VolumeLabel + 80;
    static ReadOnlySpan<byte> LabelMark => "CD001"u8;

    /// <summary>Opens the disc mounted at <paramref name="root"/> for reading its sectors.</summary>
    public static Stream OpenDrive(string root)
    {
        try
        {
            return new FileStream(Drives.DiscDevice.Of(root), FileMode.Open, FileAccess.Read, FileShare.ReadWrite, bufferSize: 0);
        }
        catch (UnauthorizedAccessException e)
        {
            throw new DiscException($"{Os.Name} won't let OpenLion read this disc directly. Go back and choose an image of it instead.", e);
        }
    }

    /// <summary>Copies the whole disc to a new file. A drive can take minutes over a scratch and can't be interrupted, so a
    /// stopped copy returns at once and its file goes when the drive answers.</summary>
    public static async Task CopyAsync(Func<Stream> open, string to, IProgress<DiscProgress>? progress, CancellationToken ct)
    {
        var copying = Task.Run(() =>
        {
            using var disc = open();
            using var copy = new FileStream(to, FileMode.CreateNew, FileAccess.Write);
            Copy(disc, copy, progress, ct);
        }, CancellationToken.None);
        try
        {
            await copying.WaitAsync(ct);
        }
        catch
        {
            _ = copying.ContinueWith(_ => File.Delete(to), CancellationToken.None, TaskContinuationOptions.None, TaskScheduler.Default);
            throw;
        }
    }

    static void Copy(Stream disc, Stream copy, IProgress<DiscProgress>? progress, CancellationToken ct)
    {
        var buffer = new byte[Chunk];
        long at = 0, labelled = 0;
        for (; ; )
        {
            ct.ThrowIfCancellationRequested();
            int read = Read(disc, at, buffer, labelled);
            if (at == 0)
                labelled = LabelledBytes(buffer.AsSpan(0, read));
            copy.Write(buffer, 0, read);
            at += read;
            progress?.Report(new DiscProgress(at, Math.Max(at, labelled)));
            if (read < Chunk)
                break;
            if (at > MostBytes)
                throw new DiscException("This disc is too big to be a CD.");
        }
        if (at < labelled)
            throw new DiscException("The disc ends too early to be a whole map disc. Wipe it clean and try again.");
    }

    /// <summary>Whether the disc starts with exactly what's in <paramref name="image"/>.</summary>
    public static bool Holds(Stream disc, Stream image, IProgress<DiscProgress>? progress, CancellationToken ct)
    {
        byte[] wanted = new byte[Chunk], found = new byte[Chunk];
        for (long at = 0; at < image.Length;)
        {
            ct.ThrowIfCancellationRequested();
            int n = image.ReadAtLeast(wanted, Chunk, throwOnEndOfStream: false);
            if (Read(disc, at, found, image.Length) < n || !wanted.AsSpan(0, n).SequenceEqual(found.AsSpan(0, n)))
                return false;
            at += n;
            progress?.Report(new DiscProgress(at, image.Length));
        }
        return true;
    }

    /// <summary>Reads what's at <paramref name="at"/>: less than a whole chunk only at the disc's end. Burners leave a few
    /// sectors that can't be read after the disc's own, so from <paramref name="needed"/> on such a sector is the end.</summary>
    static int Read(Stream disc, long at, byte[] buffer, long needed)
    {
        try
        {
            return ReadAt(disc, at, buffer);
        }
        catch (IOException) { }         // find out which sector it is
        int read = 0;
        for (; read < buffer.Length; read += Sector)
        {
            int n = ReadSector(disc, at + read, buffer.AsSpan(read, Sector), isNeeded: at == 0 || at + read < needed);
            if (n < Sector)
                break;
        }
        return read;
    }

    static int ReadSector(Stream disc, long at, Span<byte> sector, bool isNeeded)
    {
        for (int attempt = 1; ; attempt++)
        {
            try
            {
                return ReadAt(disc, at, sector);
            }
            catch (IOException e)
            {
                if (attempt < Tries)
                    continue;
                if (!isNeeded)
                    return 0;
                throw new DiscException("Part of the disc can't be read. Wipe it clean, from the middle straight out to the edge, and try " +
                                        "again. If that doesn't help, try another disc drive.", e);
            }
        }
    }

    static int ReadAt(Stream disc, long at, Span<byte> buffer)
    {
        disc.Position = at;
        return disc.ReadAtLeast(buffer, buffer.Length, throwOnEndOfStream: false);
    }

    /// <summary>How long the disc says it is. It can be longer, by a few sectors.</summary>
    static long LabelledBytes(ReadOnlySpan<byte> start) =>
        start.Length > VolumeSectors + 4 && start.Slice(VolumeLabel + 1, LabelMark.Length).SequenceEqual(LabelMark)
            ? (long)BinaryPrimitives.ReadUInt32LittleEndian(start[VolumeSectors..]) * Sector
            : throw new DiscException("This isn't a VDO Maps disc for the VY or VZ Commodore.");
}
