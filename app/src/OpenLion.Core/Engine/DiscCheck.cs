namespace OpenLion.Core.Engine;

/// <summary>What the engine says about a disc image.</summary>
public sealed record DiscCheckResult
{
    public bool Ok { get; init; }
    public int Number { get; init; }
    public int? Year { get; init; }
    /// <summary>Of the image as a plain ISO.</summary>
    public string Sha256 { get; init; } = "";
    public long Bytes { get; init; }
    /// <summary>For the owner of a disc that can be used but that we haven't seen before; "" for one we know.</summary>
    public string Warning { get; init; } = "";
    /// <summary>Why it can't be used, for the owner.</summary>
    public string Error { get; init; } = "";
    /// <summary>The same for a log or report: it names no files.</summary>
    public string Reason { get; init; } = "";
    /// <summary>It can't be used and we don't know all about why, so a report helps.</summary>
    public bool WorthReporting { get; init; }
    /// <summary>What the engine printed besides its answer.</summary>
    public IReadOnlyList<string> Log { get; init; } = [];
}

/// <summary>Runs <c>python -m openlion.carin_disc --json</c>: whether an image is a VY/VZ map disc that OpenLion can build from.
/// It never changes the image.</summary>
public static class DiscCheck
{
    static readonly string[] NothingToReport = ["not_a_map_disc", "ours"];

    public static Task<DiscCheckResult> RunAsync(string image, CancellationToken ct = default) => RunAsync([image], ct);

    /// <summary>Checks the image, and if it passes saves it as a plain ISO. <paramref name="copy"/> must not exist yet.</summary>
    public static Task<DiscCheckResult> SaveAsync(string image, string copy, CancellationToken ct = default) => RunAsync([image, "--save", copy], ct);

    static async Task<DiscCheckResult> RunAsync(string[] arguments, CancellationToken ct)
    {
        var engine = await Task.Run(EngineLocator.LocateOrThrow, ct);
        var log = new List<string>();
        int code = await EngineRunner.RunAsync(engine, ["-m", "openlion.carin_disc", .. arguments, "--json"], log.Add, ct);
        return Read(log, code);
    }

    /// <summary>Turns the engine's output lines into a result. Public for tests.</summary>
    public static DiscCheckResult Read(IReadOnlyList<string> log, int exitCode)
    {
        if (EngineResult.Find(log) is not { } r || (r.GetProperty("ok").GetBoolean() && exitCode != 0))
            return new DiscCheckResult
            {
                Error = $"The map engine stopped without a result (exit code {exitCode}).",
                Reason = $"no result, exit code {exitCode}",
                WorthReporting = true,
                Log = log,
            };
        bool ok = r.GetProperty("ok").GetBoolean();
        return new DiscCheckResult
        {
            Ok = ok,
            Number = EngineResult.Number(r, "disc_id") ?? 0,
            Year = EngineResult.Number(r, "year"),
            Sha256 = EngineResult.Text(r, "sha256"),
            Bytes = EngineResult.Number(r, "bytes") ?? 0,
            Warning = EngineResult.Text(r, "warning"),
            Error = EngineResult.Text(r, "error"),
            Reason = $"{EngineResult.Text(r, "reason")}: {EngineResult.Text(r, "detail")}",
            WorthReporting = !ok && !NothingToReport.Contains(EngineResult.Text(r, "reason")),
            Log = [.. log.Where(l => !l.StartsWith('{'))],
        };
    }
}
