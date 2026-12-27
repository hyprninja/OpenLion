using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using OpenLion.Core.Osm;

namespace OpenLion.Core.Downloads;

public enum DownloadFault { Redirected, WrongSize, TooBig, Stalled, StoppedEarly }

/// <summary>A download that didn't finish. The message is written for the person using the app.</summary>
public sealed class DownloadException(DownloadFault fault, string message, Exception? inner = null) : IOException(message, inner)
{
    public DownloadFault Fault => fault;

    /// <summary>What has arrived is no use: the next try starts from the beginning.</summary>
    public bool StartOver => fault is DownloadFault.TooBig or DownloadFault.WrongSize;
}

/// <summary>
/// The one way the app downloads a file. It carries on from a ".part" file, takes nothing from a
/// host that isn't on the list (redirects included), stops at a size cap, and gives up when no
/// data arrives for a while instead of waiting forever.
/// </summary>
/// <param name="what">What is being downloaded, as in "The {what} download stopped early".</param>
public sealed class FileDownload(HttpClient http, string what, IReadOnlyList<string> allowedHosts, long maxBytes)
{
    static readonly TimeSpan RequestLimit = TimeSpan.FromSeconds(60);
    static readonly TimeSpan ProgressEvery = TimeSpan.FromMilliseconds(250);
    const int BufferBytes = 1 << 20;

    /// <summary>How long to wait with nothing arriving.</summary>
    public TimeSpan StallLimit { get; init; } = TimeSpan.FromSeconds(60);

    public static bool Allowed(Uri url, IReadOnlyList<string> hosts) =>
        url.Scheme == Uri.UriSchemeHttps && hosts.Contains(url.Host, StringComparer.OrdinalIgnoreCase);

    /// <summary>Fills <paramref name="part"/> from <paramref name="url"/>, carrying on from what it already holds.</summary>
    /// <param name="expected">The file's exact size, when it is known beforehand.</param>
    public async Task FetchAsync(Uri url, string part, long? expected, IProgress<DownloadProgress>? progress, CancellationToken ct)
    {
        CheckHost(url);
        try
        {
            if (!await TryFetchAsync(url, part, expected, progress, ct))
            {
                File.Delete(part);      // the server's file isn't the one we had the start of
                await TryFetchAsync(url, part, expected, progress, ct);
            }
        }
        catch (DownloadException e) when (e.StartOver)
        {
            File.Delete(part);
            throw;
        }
    }

    /// <summary>False when the part file can't be carried on from.</summary>
    async Task<bool> TryFetchAsync(Uri url, string part, long? expected, IProgress<DownloadProgress>? progress, CancellationToken ct)
    {
        long have = File.Exists(part) ? new FileInfo(part).Length : 0;
        using var req = new HttpRequestMessage(HttpMethod.Get, url);
        if (have > 0)
            req.Headers.Range = new RangeHeaderValue(have, null);
        using var stall = CancellationTokenSource.CreateLinkedTokenSource(ct);
        using var r = await OrStalled(token => http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, token), stall, ct);
        CheckHost(r.RequestMessage?.RequestUri ?? url);
        if (r.StatusCode == HttpStatusCode.RequestedRangeNotSatisfiable && have > 0)
            return have == (expected ?? r.Content.Headers.ContentRange?.Length);
        r.EnsureSuccessStatusCode();
        bool resume = have > 0 && r.StatusCode == HttpStatusCode.PartialContent;
        if (!resume)
            have = 0;

        long? total = r.Content.Headers.ContentLength is { } length ? length + have : expected;
        if (total > maxBytes)
            throw new DownloadException(DownloadFault.TooBig,
                $"The {what} file is {total / 1e6:N0} MB, far bigger than expected. Not downloaded.");
        if (expected is { } want && total != want)
            throw new DownloadException(DownloadFault.WrongSize,
                $"The {what} file is {total:N0} bytes, but {want:N0} were expected. Press Download to try again.");

        await using var src = await r.Content.ReadAsStreamAsync(ct);
        await using var dst = new FileStream(part, resume ? FileMode.Append : FileMode.Create, FileAccess.Write,
            FileShare.None, BufferBytes, FileOptions.Asynchronous);
        long done = have;
        await CopyAsync(ReadAsync, dst, have, total, DownloadPhase.Downloading, progress, ct);
        if (total is { } all && done != all)
            throw StoppedEarly(done, total);
        return true;

        async Task<int> ReadAsync(Memory<byte> buffer)
        {
            int n;
            try { n = await OrStalled(token => src.ReadAsync(buffer, token).AsTask(), stall, ct); }
            catch (Exception e) when (e is HttpRequestException or IOException and not DownloadException)
            {
                throw StoppedEarly(done, total, e);
            }
            if ((done += n) > maxBytes)
                throw new DownloadException(DownloadFault.TooBig,
                    $"The {what} file is over {maxBytes / 1e6:N0} MB, far bigger than expected. Download stopped.");
            return n;
        }
    }

    DownloadException StoppedEarly(long done, long? total, Exception? inner = null) =>
        new(DownloadFault.StoppedEarly, $"The {what} download stopped early ({done / 1e6:N0}" +
            $"{(total is { } t ? $" of {t / 1e6:N0}" : "")} MB). Press Download to carry on.", inner);

    void CheckHost(Uri url)
    {
        if (!Allowed(url, allowedHosts))
            throw new DownloadException(DownloadFault.Redirected,
                $"The {what} download points to {url.Host}; OpenLion only downloads it from {string.Join(", ", allowedHosts)}.");
    }

    /// <summary>Runs one network wait, restarting the stall clock for it.</summary>
    async Task<T> OrStalled<T>(Func<CancellationToken, Task<T>> wait, CancellationTokenSource stall, CancellationToken ct)
    {
        stall.CancelAfter(StallLimit);
        try { return await wait(stall.Token); }
        catch (OperationCanceledException e) when (!ct.IsCancellationRequested)
        {
            throw new DownloadException(DownloadFault.Stalled, $"The {what} download stalled: nothing arrived for " +
                $"{StallLimit.TotalSeconds:N0} seconds. Check your internet connection, then press Download to carry on.", e);
        }
        finally { stall.CancelAfter(Timeout.InfiniteTimeSpan); }
    }

    /// <summary>Runs a small request (a catalogue or checksum lookup), giving up after a minute.</summary>
    public static async Task<T> LookUpAsync<T>(Func<CancellationToken, Task<T>> request, CancellationToken ct)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(RequestLimit);
        try { return await request(limit.Token); }
        catch (OperationCanceledException e) when (!ct.IsCancellationRequested)
        {
            throw new HttpRequestException($"No answer within {RequestLimit.TotalSeconds:N0} seconds.", e);
        }
    }

    /// <summary>Copies until <paramref name="read"/> returns 0, reporting progress four times a second.</summary>
    public static async Task CopyAsync(Func<Memory<byte>, Task<int>> read, Stream dst, long start, long? total,
        DownloadPhase phase, IProgress<DownloadProgress>? progress, CancellationToken ct)
    {
        var buf = new byte[BufferBytes];
        long done = start, sinceTick = 0;
        var clock = Stopwatch.StartNew();
        var tick = TimeSpan.Zero;
        double rate = 0;
        int n;
        while ((n = await read(buf)) > 0)
        {
            await dst.WriteAsync(buf.AsMemory(0, n), ct);
            done += n;
            sinceTick += n;
            var now = clock.Elapsed;
            if (now - tick >= ProgressEvery)
            {
                var inst = sinceTick / (now - tick).TotalSeconds;
                rate = rate == 0 ? inst : rate * 0.8 + inst * 0.2;
                tick = now;
                sinceTick = 0;
                progress?.Report(new DownloadProgress(phase, done, total, rate));
            }
        }
        progress?.Report(new DownloadProgress(phase, done, total, rate));
    }
}
