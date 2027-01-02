using System.Buffers.Binary;
using OpenLion.Core.Discs;

namespace OpenLion.Core.Tests;

/// <summary>A made-up disc in a drive: it can have scratches, end before or after its label says, and stall.</summary>
sealed class FakeDisc(byte[] content) : Stream
{
    const int Label = 16 * DiscReader.Sector;

    public HashSet<long> Scratched { get; init; } = [];
    /// <summary>Scratches that read after this many tries.</summary>
    public int ReadsAfter { get; init; } = int.MaxValue;
    public Action<long> OnRead { get; init; } = _ => { };
    readonly Dictionary<long, int> _tries = [];

    /// <summary>Random sectors with a label that says there are <paramref name="labelled"/> of them.</summary>
    public static byte[] Content(int sectors, int? labelled = null, int seed = 1)
    {
        var all = new byte[sectors * DiscReader.Sector];
        new Random(seed).NextBytes(all);
        "CD001"u8.CopyTo(all.AsSpan(Label + 1));
        BinaryPrimitives.WriteInt32LittleEndian(all.AsSpan(Label + 80), labelled ?? sectors);
        return all;
    }

    public override int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpan(offset, count));

    public override int Read(Span<byte> buffer)
    {
        OnRead(Position);
        Assert.True(Position % DiscReader.Sector == 0 && buffer.Length % DiscReader.Sector == 0, "a drive only reads whole sectors");
        for (long s = Position / DiscReader.Sector; s < (Position + buffer.Length) / DiscReader.Sector; s++)
            if (Scratched.Contains(s) && (_tries[s] = _tries.GetValueOrDefault(s) + 1) <= ReadsAfter)
                throw new IOException("Input/output error");
        int n = (int)Math.Clamp(content.Length - Position, 0, buffer.Length);
        content.AsSpan((int)Math.Min(Position, content.Length), n).CopyTo(buffer);
        Position += n;
        return n;
    }

    public override long Position { get; set; }
    public override bool CanRead => true;
    public override bool CanSeek => true;
    public override bool CanWrite => false;
    public override long Length => throw new NotSupportedException("a drive doesn't say");
    public override void Flush() { }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
}
