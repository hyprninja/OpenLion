using OpenLion.Core.Discs;

namespace OpenLion.Core.Tests;

public sealed class DiscReaderTests : IDisposable
{
    readonly TempDir _t = new();
    string Copy => _t.Sub("copy.iso");
    public void Dispose() => _t.Dispose();

    async Task<byte[]> CopyOf(FakeDisc disc)
    {
        await DiscReader.CopyAsync(() => disc, Copy, null, CancellationToken.None);
        return File.ReadAllBytes(Copy);
    }

    [Theory]
    [InlineData(17)]
    [InlineData(64)]            // ends where a chunk does
    [InlineData(100)]
    public async Task ACopyIsTheDiscSectorForSector(int sectors)
    {
        var content = FakeDisc.Content(sectors);
        Assert.Equal(content, await CopyOf(new FakeDisc(content)));
    }

    /// <summary>The 2004 disc is 150 sectors longer than its label says.</summary>
    [Fact]
    public async Task WhatComesAfterTheLabelledEndIsCopiedToo()
    {
        var content = FakeDisc.Content(200, labelled: 50);
        Assert.Equal(content, await CopyOf(new FakeDisc(content)));
    }

    [Fact]
    public async Task ProgressGoesUpToTheWholeDisc()
    {
        var said = new List<DiscProgress>();
        await DiscReader.CopyAsync(() => new FakeDisc(FakeDisc.Content(100)), Copy, new SyncProgress<DiscProgress>(said.Add), CancellationToken.None);
        Assert.Equal(new DiscProgress(64 << 10, 200 << 10), said[0]);
        Assert.Equal(new DiscProgress(200 << 10, 200 << 10), said[^1]);
    }

    [Fact]
    public async Task ASectorThatReadsOnAnotherTryIsFine()
    {
        var content = FakeDisc.Content(100);
        Assert.Equal(content, await CopyOf(new FakeDisc(content) { Scratched = [5, 70], ReadsAfter = 2 }));
    }

    [Theory]
    [InlineData(5)]
    [InlineData(70)]
    [InlineData(99)]
    public async Task AScratchSaysSoAndLeavesNoCopy(int sector)
    {
        var e = await Assert.ThrowsAsync<DiscException>(() => CopyOf(new FakeDisc(FakeDisc.Content(100)) { Scratched = [sector] }));
        Assert.Contains("Wipe it clean", e.Message);
        await Gone(Copy);
    }

    /// <summary>Some burners leave sectors after the disc's own that no drive can read.</summary>
    [Fact]
    public async Task UnreadableSectorsAfterTheLabelledEndAreTheEnd()
    {
        var content = FakeDisc.Content(102, labelled: 100);
        Assert.Equal(content[..(100 * DiscReader.Sector)], await CopyOf(new FakeDisc(content) { Scratched = [100, 101] }));
    }

    [Fact]
    public async Task ADiscThatEndsEarlyIsRefused()
    {
        var e = await Assert.ThrowsAsync<DiscException>(() => CopyOf(new FakeDisc(FakeDisc.Content(90, labelled: 100))));
        Assert.Contains("ends too early", e.Message);
        await Gone(Copy);
    }

    [Theory]
    [InlineData(0)]
    [InlineData(1)]
    [InlineData(40)]
    public async Task AnyOtherDiscIsRefused(int sectors)
    {
        await Assert.ThrowsAsync<DiscException>(() => CopyOf(new FakeDisc(new byte[sectors * DiscReader.Sector])));
        await Gone(Copy);
    }

    /// <summary>A drive can be stuck on a scratch for minutes.</summary>
    [Fact]
    public async Task StopWorksWhileTheDriveIsStuck()
    {
        using var stuck = new ManualResetEventSlim();
        using var reading = new ManualResetEventSlim();
        using var stop = new CancellationTokenSource();
        var copy = DiscReader.CopyAsync(() => new FakeDisc(FakeDisc.Content(100)) { OnRead = at => { if (at > 0) { reading.Set(); stuck.Wait(); } } },
            Copy, null, stop.Token);
        reading.Wait();
        stop.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => copy).WaitAsync(TimeSpan.FromSeconds(10));
        stuck.Set();
        await Gone(Copy);
    }

    [Fact]
    public void ABurnedDiscIsHeldAgainstItsImage()
    {
        var image = FakeDisc.Content(100);
        bool Holds(FakeDisc disc) => DiscReader.Holds(disc, new MemoryStream(image), null, CancellationToken.None);
        Assert.True(Holds(new FakeDisc(image)));
        Assert.True(Holds(new FakeDisc([.. image, .. new byte[150 * DiscReader.Sector]]) { Scratched = [101] }));      // a burner's extra sectors
        Assert.False(Holds(new FakeDisc(image[..^DiscReader.Sector])));
        foreach (var at in new[] { 0, image.Length / 2, image.Length - 1 })
        {
            var other = image.ToArray();
            other[at] ^= 1;
            Assert.False(Holds(new FakeDisc(other)));
        }
        Assert.Throws<DiscException>(() => Holds(new FakeDisc(image) { Scratched = [99] }));
    }

    internal static async Task Gone(string path)
    {
        for (var clock = System.Diagnostics.Stopwatch.StartNew(); File.Exists(path); await Task.Delay(10))
            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(10), "the unfinished copy is still there");
    }
}
