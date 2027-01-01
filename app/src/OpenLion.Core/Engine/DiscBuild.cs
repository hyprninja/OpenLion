using System.Diagnostics;
using System.Text.Json;

namespace OpenLion.Core.Engine;

/// <param name="Extract">OSM extract of Australia.</param>
/// <param name="FactoryImage">OpenLion's checked copy of the factory disc.</param>
/// <param name="WorkFolder">Engine working folder (cached OSM reads). The iQ build has its own: each throws away the
/// other's reads when its choices differ.</param>
/// <param name="Output">Disc image to create. It must not exist yet.</param>
/// <param name="Addresses">G-NAF zip, or null.</param>
/// <param name="States">Street detail only for these ("TAS"), for quick test builds.</param>
public sealed record DiscBuildRequest(string Extract, string FactoryImage, string WorkFolder, string Output,
    string? Addresses = null, string? States = null);

public sealed record DiscBuildResult
{
    public bool Ok { get; init; }
    public long Bytes { get; init; }
    public string Sha256 { get; init; } = "";
    public int Roads { get; init; }
    public int HouseNumbers { get; init; }
    public int Places { get; init; }
    public string? FailedStage { get; init; }
    public string Error { get; init; } = "";
    /// <summary>The same for a report.</summary>
    public string Reason { get; init; } = "";
    public int ExitCode { get; init; }
    public IReadOnlyList<string> Log { get; init; } = [];
}

/// <summary>Runs <c>python -m openlion.make_disc --json</c>: OSM extract + factory disc to a finished, checked disc image.</summary>
public static class DiscBuild
{
    /// <summary>Reads a test area from OPENLION_STATES ("TAS" or "VIC,TAS"), for development.</summary>
    public static string? StatesFromEnvironment() =>
        Environment.GetEnvironmentVariable("OPENLION_STATES") is { Length: > 0 } states ? states : null;

    /// <summary>The engine command line for a request. Public for tests.</summary>
    public static List<string> Arguments(DiscBuildRequest req)
    {
        List<string> args = ["-m", "openlion.make_disc", req.Extract, req.FactoryImage, req.WorkFolder, req.Output, "--json"];
        if (req.Addresses is not null)
            args.AddRange(["--addresses", req.Addresses]);
        if (req.States is not null)
            args.AddRange(["--states", req.States]);
        return args;
    }

    public static async Task<DiscBuildResult> RunAsync(DiscBuildRequest req, IProgress<BuildProgress>? progress, CancellationToken ct)
    {
        var engine = EngineLocator.LocateOrThrow();
        var parser = new MapBuild.Parser(progress);
        int code = await EngineRunner.RunAsync(engine, Arguments(req), parser.Feed, ct, ProcessPriorityClass.BelowNormal);
        return Read(parser.Finish(code));
    }

    /// <summary>Adds what only a disc's result line has. Public for tests.</summary>
    public static DiscBuildResult Read(BuildResult build)
    {
        var line = EngineResult.Find(build.Log);
        int Count(string name) => line is { } r && r.TryGetProperty("contents", out var c) ? EngineResult.Number(c, name) ?? 0 : 0;
        return new DiscBuildResult
        {
            Ok = build.Ok,
            Bytes = build.Bytes,
            Sha256 = line is { } found ? EngineResult.Text(found, "sha256") : "",
            Roads = Count("roads"),
            HouseNumbers = Count("house_numbers"),
            Places = Count("places"),
            FailedStage = build.FailedStage,
            Error = build.Error ?? "",
            Reason = line is { } l ? string.Join(": ", new[] { "error_type", "reason", "detail", "traceback" }.Select(n => EngineResult.Text(l, n)).Where(t => t.Length > 0))
                : $"no result, exit code {build.ExitCode}",
            ExitCode = build.ExitCode,
            Log = [.. build.Log.Where(l => !l.StartsWith('{'))],
        };
    }
}

/// <summary>Reads the one line of JSON that says how an engine command went.</summary>
static class EngineResult
{
    public static JsonElement? Find(IEnumerable<string> log)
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

    public static string Text(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()! : "";

    public static int? Number(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt32() : null;
}
