using System.Text.Json;

namespace OpenLion.Core.Engine;

/// <summary>What the engine says about a disc image.</summary>
public sealed record DiscCheckResult
{
    public bool Ok { get; init; }
    public int Number { get; init; }
    public int? Year { get; init; }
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
/// It only reads the image.</summary>
public static class DiscCheck
{
    static readonly string[] NothingToReport = ["not_a_map_disc", "ours"];

    public static async Task<DiscCheckResult> RunAsync(string image, CancellationToken ct = default)
    {
        var engine = await Task.Run(() => EngineLocator.Locate(), ct) ?? throw new InvalidOperationException(
            "The map engine (Python) wasn't found. Please reinstall OpenLion.");
        var log = new List<string>();
        int code = await EngineRunner.RunAsync(engine, ["-m", "openlion.carin_disc", image, "--json"], log.Add, ct);
        return Read(log, code);
    }

    /// <summary>Turns the engine's output lines into a result. Public for tests.</summary>
    public static DiscCheckResult Read(IReadOnlyList<string> log, int exitCode)
    {
        if (Result(log) is not { } r || (r.GetProperty("ok").GetBoolean() && exitCode != 0))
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
            Number = Number(r, "disc_id") ?? 0,
            Year = Number(r, "year"),
            Warning = Text(r, "warning"),
            Error = Text(r, "error"),
            Reason = $"{Text(r, "reason")}: {Text(r, "detail")}",
            WorthReporting = !ok && !NothingToReport.Contains(Text(r, "reason")),
            Log = [.. log.Where(l => !l.StartsWith('{'))],
        };
    }

    static JsonElement? Result(IEnumerable<string> log)
    {
        foreach (var line in log.Where(l => l.StartsWith('{')).Reverse())
        {
            try
            {
                var e = JsonDocument.Parse(line).RootElement;
                if (Text(e, "event") == "result")
                    return e;
            }
            catch (JsonException) { }
        }
        return null;
    }

    static string Text(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()! : "";

    static int? Number(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt32() : null;
}
