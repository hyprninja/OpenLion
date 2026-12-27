using System.Net;
using System.Net.Http.Headers;
using OpenLion.Core.Downloads;
using OpenLion.Core.Osm;
using OpenLion.Core.Voices;

namespace OpenLion.Core.Tests;

/// <summary>A file server that can stall, cut the line, redirect or serve a different file.</summary>
sealed class FileServer(byte[] data) : HttpMessageHandler
{
    public byte[] Data { get; set; } = data;
    /// <summary>Send this many bytes, then do <see cref="AfterCut"/>.</summary>
    public int? CutAfter { get; set; }
    public Func<CancellationToken, Task<int>> AfterCut { get; set; } = _ => Task.FromResult(0);
    public bool NeverAnswer { get; set; }
    public bool HideLength { get; set; }
    public HttpStatusCode? Status { get; set; }
    public Uri? RedirectTo { get; set; }
    public List<string?> Ranges { get; } = [];

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken ct)
    {
        Ranges.Add(req.Headers.Range?.ToString());
        if (NeverAnswer)
            await Task.Delay(Timeout.Infinite, ct);
        if (Status is { } status)
            return new HttpResponseMessage(status);
        long from = req.Headers.Range?.Ranges.First().From ?? 0;
        if (from >= Data.Length && from > 0)
        {
            var none = new HttpResponseMessage(HttpStatusCode.RequestedRangeNotSatisfiable) { Content = new ByteArrayContent([]) };
            none.Content.Headers.ContentRange = new ContentRangeHeaderValue(Data.Length);
            return none;
        }
        var body = Data[(int)from..];
        var r = new HttpResponseMessage(from > 0 ? HttpStatusCode.PartialContent : HttpStatusCode.OK)
        {
            Content = new StreamContent(new CutStream(body[..Math.Min(CutAfter ?? body.Length, body.Length)],
                CutAfter is null ? _ => Task.FromResult(0) : AfterCut)),
            RequestMessage = new HttpRequestMessage(req.Method, RedirectTo ?? req.RequestUri),
        };
        if (!HideLength)
            r.Content.Headers.ContentLength = body.Length;
        return r;
    }

    sealed class CutStream(byte[] first, Func<CancellationToken, Task<int>> then) : MemoryStream(first)
    {
        public override bool CanSeek => false;
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken ct = default) =>
            Position < Length ? Read(buffer.Span) : await then(ct);
    }
}

public class FileDownloadTests
{
    static readonly Uri Url = new("https://files.example.org/map.bin");
    static readonly byte[] Data = [.. Enumerable.Range(0, 100_000).Select(i => (byte)(i * 31))];

    static Task Fetch(FileServer s, TempDir t, long? expected = null, long max = 1_000_000, double stallSeconds = 30,
        CancellationToken ct = default) =>
        new FileDownload(new HttpClient(s) { Timeout = Timeout.InfiniteTimeSpan }, "test", ["files.example.org"], max)
        { StallLimit = TimeSpan.FromSeconds(stallSeconds) }
            .FetchAsync(Url, t.Sub("part"), expected, null, ct);

    static async Task<DownloadFault> Fault(Func<Task> work) => (await Assert.ThrowsAsync<DownloadException>(work)).Fault;

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task WholeFile(bool hideLength)
    {
        using var t = new TempDir();
        await Fetch(new FileServer(Data) { HideLength = hideLength }, t);
        Assert.Equal(Data, File.ReadAllBytes(t.Sub("part")));
    }

    [Fact]
    public async Task StallsMidFile_StopsWithAMessage_ThenCarriesOn()
    {
        using var t = new TempDir();
        var s = new FileServer(Data) { CutAfter = 40_000, AfterCut = async ct => { await Task.Delay(Timeout.Infinite, ct); return 0; } };
        var e = await Assert.ThrowsAsync<DownloadException>(() => Fetch(s, t, stallSeconds: 0.2));
        Assert.Equal(DownloadFault.Stalled, e.Fault);
        Assert.Contains("stalled", e.Message);
        Assert.Equal(40_000, new FileInfo(t.Sub("part")).Length);

        s.CutAfter = null;
        await Fetch(s, t);
        Assert.Equal("bytes=40000-", s.Ranges[^1]);
        Assert.Equal(Data, File.ReadAllBytes(t.Sub("part")));
    }

    [Fact]
    public async Task ServerThatNeverAnswers_IsAStall()
    {
        using var t = new TempDir();
        Assert.Equal(DownloadFault.Stalled, await Fault(() => Fetch(new FileServer(Data) { NeverAnswer = true }, t, stallSeconds: 0.2)));
    }

    [Fact]
    public async Task PressingStop_IsNotAStall()
    {
        using var t = new TempDir();
        using var stop = new CancellationTokenSource(100);
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => Fetch(new FileServer(Data) { NeverAnswer = true }, t, ct: stop.Token));
    }

    [Fact]
    public async Task LineCut_KeepsWhatArrived()
    {
        using var t = new TempDir();
        Assert.Equal(DownloadFault.StoppedEarly, await Fault(() => Fetch(new FileServer(Data) { CutAfter = 10 }, t)));
        Assert.Equal(DownloadFault.StoppedEarly, await Fault(() =>
            Fetch(new FileServer(Data) { CutAfter = 10, AfterCut = _ => throw new HttpIOException(HttpRequestError.ResponseEnded) }, t)));
        Assert.Equal(20, new FileInfo(t.Sub("part")).Length);
    }

    [Theory]
    [InlineData(false)]     // the server says how big it is
    [InlineData(true)]      // it doesn't: counted while it arrives
    public async Task TooBig_IsStoppedAndThrownAway(bool hideLength)
    {
        using var t = new TempDir();
        Assert.Equal(DownloadFault.TooBig, await Fault(() => Fetch(new FileServer(Data) { HideLength = hideLength }, t, max: 50_000)));
        Assert.False(File.Exists(t.Sub("part")));
    }

    [Fact]
    public async Task NotTheExpectedSize_IsRefused()
    {
        using var t = new TempDir();
        Assert.Equal(DownloadFault.WrongSize, await Fault(() => Fetch(new FileServer(Data), t, expected: 99_999)));
        Assert.False(File.Exists(t.Sub("part")));
    }

    [Theory]
    [InlineData("https://evil.example.com/map.bin")]
    [InlineData("http://files.example.org/map.bin")]
    public async Task RedirectElsewhere_IsRefused(string to)
    {
        using var t = new TempDir();
        Assert.Equal(DownloadFault.Redirected, await Fault(() => Fetch(new FileServer(Data) { RedirectTo = new Uri(to) }, t)));
        Assert.Empty(Directory.EnumerateFiles(t.Path));
    }

    [Fact]
    public async Task PartIsAlreadyTheWholeFile()
    {
        using var t = new TempDir();
        File.WriteAllBytes(t.Sub("part"), Data);
        await Fetch(new FileServer(Data), t, expected: Data.Length);
        Assert.Equal(Data, File.ReadAllBytes(t.Sub("part")));
    }

    [Fact]
    public async Task PartIsLongerThanTheFile_StartsOver()
    {
        using var t = new TempDir();
        File.WriteAllBytes(t.Sub("part"), new byte[Data.Length + 5]);
        await Fetch(new FileServer(Data), t);
        Assert.Equal(Data, File.ReadAllBytes(t.Sub("part")));
    }

    [Fact]
    public async Task ServerError_IsReportedAndKeepsThePart()
    {
        using var t = new TempDir();
        File.WriteAllBytes(t.Sub("part"), Data[..10]);
        await Assert.ThrowsAsync<HttpRequestException>(() =>
            Fetch(new FileServer(Data) { Status = HttpStatusCode.InternalServerError }, t));
        Assert.Equal(10, new FileInfo(t.Sub("part")).Length);
    }

    [Fact]
    public async Task MapChecksum_FromAnotherHost_IsRefused()
    {
        using var t = new TempDir();
        var s = new Md5Elsewhere();
        var e = await Assert.ThrowsAsync<OsmDownloadException>(() => new OsmDownloader(new HttpClient(s), t.Path).CheckLatestAsync());
        Assert.Contains("evil.example.com", e.Message);
    }

    sealed class Md5Elsewhere : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken ct) =>
            Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(new string('a', 32)),
                RequestMessage = req.RequestUri!.AbsolutePath.EndsWith(".md5", StringComparison.Ordinal)
                    ? new HttpRequestMessage(HttpMethod.Get, "https://evil.example.com/x.md5")
                    : new HttpRequestMessage(HttpMethod.Head, FakeGeofabrik.Dated),
            });
    }

    [Theory]
    [InlineData(HttpStatusCode.NotFound, "isn't available for download yet")]
    [InlineData(null, "Update OpenLion")]       // a file of another size
    public async Task Voice_SaysWhatIsWrong(HttpStatusCode? status, string message)
    {
        using var t = new TempDir();
        var pack = new VoicePack("test-v1", "Test", "", new Uri("https://github.com/x/y.zip"), "", 5, "");
        var e = await Assert.ThrowsAsync<VoicePackException>(() =>
            new VoicePackDownloader(new HttpClient(new FileServer(Data) { Status = status }), t.Path).DownloadAsync(pack));
        Assert.Contains(message, e.Message);
    }
}
