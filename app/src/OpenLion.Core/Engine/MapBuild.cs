using System.Diagnostics;
using System.Globalization;
using System.Text.Json;
using OpenLion.Core.Speed;

namespace OpenLion.Core.Engine;

public sealed record BuildStage(string Id, string Label, double Weight);

/// <summary>Build progress: the current stage and how far through the whole build it starts.</summary>
public sealed record BuildProgress(BuildStage Stage, int Index, int Count, double StartFraction, double StageFraction,
    double TotalWeight)
{
    /// <summary>Overall fraction 0..1, moving through the stage by elapsed time against its usual
    /// length (never past 95% of it, since stages often run longer on slower PCs).</summary>
    public double Fraction(TimeSpan inStage) =>
        StartFraction + StageFraction * Math.Min(0.95, Stage.Weight <= 0 ? 0 : inStage.TotalSeconds / Stage.Weight);
}

public sealed record BuildResult
{
    public bool Ok { get; init; }
    public string? CardPath { get; init; }
    public int Files { get; init; }
    public long Bytes { get; init; }
    public int Replaced { get; init; }
    /// <summary>Where each state's speed cameras came from, if the build reported it.</summary>
    public IReadOnlyList<CameraState> Cameras { get; init; } = [];
    /// <summary>School zone, level crossing and LINZ sources and counts, if the build reported them.</summary>
    public GovDataReport? GovData { get; init; }
    /// <summary>Stage that failed, if known.</summary>
    public string? FailedStage { get; init; }
    public string? Error { get; init; }
    public int ExitCode { get; init; }
    public IReadOnlyList<string> Log { get; init; } = [];
}

/// <param name="Extracts">OSM extracts, one per country: (country code, path).</param>
/// <param name="FactoryNavigation">navigation/ folder of the factory card copy.</param>
/// <param name="Manifest">manifest.tsv written when the factory card was copied.</param>
/// <param name="WorkFolder">Engine working folder (cached OSM reads, new tables).</param>
/// <param name="OutputNavigation">navigation/ folder to create.</param>
/// <param name="Bbox">Optional area (lon0 lat0 lon1 lat1) for quick test builds.</param>
/// <param name="SpeedZones">Prepared government speed zone files: limits for roads OSM has none for.</param>
/// <param name="CameraFolder">Folder for the official speed camera lists the engine downloads
/// (other states get OSM's cameras); null: OSM cameras everywhere.</param>
/// <param name="Addresses">G-NAF zip: house numbers for Australian streets OSM has none on.</param>
/// <param name="VoicePack">Voice pack zip to install into voices/en_GB; null keeps the factory voice.</param>
/// <param name="GovDataFolder">Folder for the other official lists the engine downloads: school zones,
/// level crossings, New Zealand's LINZ addresses and suburbs; null: OpenStreetMap only.</param>
/// <param name="RepairMapProgram">Repair the MY13 card's map program on the new card (experimental).</param>
/// <param name="SpeedCameras">Put speed cameras on the card, from the official lists and OpenStreetMap.</param>
/// <param name="RoadAlerts">Put school zones and level crossings on the card.</param>
public sealed record BuildRequest(IReadOnlyList<(string Country, string Path)> Extracts, string FactoryNavigation,
    string? Manifest, string WorkFolder, string OutputNavigation, double[]? Bbox = null,
    IReadOnlyList<string>? SpeedZones = null, string? CameraFolder = null, string? Addresses = null,
    string? VoicePack = null, string? GovDataFolder = null, bool RepairMapProgram = false,
    bool SpeedCameras = true, bool RoadAlerts = true)
{
    /// <summary>One Australian extract (OpenLion 1.0).</summary>
    public BuildRequest(string pbf, string factoryNavigation, string? manifest, string workFolder,
        string outputNavigation, double[]? bbox = null)
        : this([("AU", pbf)], factoryNavigation, manifest, workFolder, outputNavigation, bbox) { }

    /// <summary>make_card's arguments before the factory folder: the first extract, then
    /// --extract for each other country is added by <see cref="MapBuild.Arguments"/>.</summary>
    public string FirstExtract => $"{Extracts[0].Country}={Extracts[0].Path}";
}

/// <summary>Runs <c>python -m openlion.make_card --json</c>: OSM extract + factory copy to a
/// finished, checked navigation/ folder.</summary>
public static class MapBuild
{
    /// <summary>Reads a test area from OPENLION_BBOX ("lon0 lat0 lon1 lat1"), for development.</summary>
    public static double[]? BboxFromEnvironment()
    {
        var s = Environment.GetEnvironmentVariable("OPENLION_BBOX");
        if (string.IsNullOrWhiteSpace(s))
            return null;
        var v = s.Split([' ', ','], StringSplitOptions.RemoveEmptyEntries)
            .Select(x => double.Parse(x, CultureInfo.InvariantCulture)).ToArray();
        return v.Length == 4 ? v : null;
    }

    /// <summary>The engine command line for a request. Public for tests.</summary>
    public static List<string> Arguments(BuildRequest req)
    {
        if (req.Extracts.Count == 0)
            throw new ArgumentException("no OSM extract to build from", nameof(req));
        var args = new List<string>
        {
            "-m", "openlion.make_card", req.FirstExtract, req.FactoryNavigation, req.WorkFolder, req.OutputNavigation, "--json",
        };
        foreach (var (country, path) in req.Extracts.Skip(1))
            args.AddRange(["--extract", $"{country}={path}"]);
        if (req.Manifest is not null)
            args.AddRange(["--manifest", req.Manifest]);
        if (req.Bbox is { Length: 4 } b)
            args.AddRange(["--bbox", .. b.Select(x => x.ToString(CultureInfo.InvariantCulture))]);
        foreach (var z in req.SpeedZones ?? [])
            args.AddRange(["--speed-zones", z]);
        if (req.CameraFolder is not null)
            args.AddRange(["--cameras", req.CameraFolder]);
        if (req.Addresses is not null)
            args.AddRange(["--addresses", req.Addresses]);
        if (req.VoicePack is not null)
            args.AddRange(["--voice-pack", req.VoicePack]);
        if (req.GovDataFolder is not null)
            args.AddRange(["--gov-data", req.GovDataFolder]);
        if (req.RepairMapProgram)
            args.Add("--repair-map-program");
        if (!req.SpeedCameras)
            args.Add("--no-speed-cameras");
        if (!req.RoadAlerts)
            args.Add("--no-road-alerts");
        return args;
    }

    /// <param name="cameras">Called with the speed camera sources: once when the build starts
    /// (no counts yet), once at the end.</param>
    public static async Task<BuildResult> RunAsync(EnginePaths engine, BuildRequest req,
        IProgress<BuildProgress>? progress = null, CancellationToken ct = default,
        IProgress<IReadOnlyList<CameraState>>? cameras = null, IProgress<GovDataReport>? govData = null)
    {
        var args = Arguments(req);
        var parser = new Parser(progress, cameras, govData);
        // Below normal priority: the build takes most of an hour and the PC should stay usable.
        int code = await EngineRunner.RunAsync(engine, args, parser.Feed, ct, ProcessPriorityClass.BelowNormal);
        return parser.Finish(code);
    }

    /// <summary>Turns make_card's output lines into progress and a result. Public for tests.</summary>
    public sealed class Parser(IProgress<BuildProgress>? progress = null,
        IProgress<IReadOnlyList<CameraState>>? cameras = null, IProgress<GovDataReport>? govData = null)
    {
        IReadOnlyList<GovDataSource> _sources = [];
        IReadOnlyList<AlertState> _alerts = [];
        readonly object _lock = new();
        readonly List<string> _log = [];
        List<BuildStage> _stages = [];
        IReadOnlyList<CameraState> _cameras = [];
        string? _current;
        JsonElement? _result;

        public IReadOnlyList<BuildStage> Stages { get { lock (_lock) return [.. _stages]; } }

        public void Feed(string line)
        {
            lock (_lock)
            {
                _log.Add(line);
                if (!line.StartsWith('{'))
                    return;
                JsonElement e;
                try { e = JsonDocument.Parse(line).RootElement.Clone(); }
                catch (JsonException) { return; }
                if (!e.TryGetProperty("event", out var ev))
                    return;
                switch (ev.GetString())
                {
                    case "start":
                        _stages = e.GetProperty("stages").EnumerateArray()
                            .Select(s => new BuildStage(s.GetProperty("id").GetString()!, s.GetProperty("label").GetString()!,
                                s.GetProperty("weight").GetDouble()))
                            .ToList();
                        break;
                    case "stage":
                        _current = e.GetProperty("stage").GetString();
                        int i = _stages.FindIndex(s => s.Id == _current);
                        if (i >= 0 && progress is not null)
                        {
                            double total = _stages.Sum(s => s.Weight);
                            double before = _stages.Take(i).Sum(s => s.Weight);
                            progress.Report(new BuildProgress(_stages[i], i, _stages.Count,
                                total == 0 ? 0 : before / total, total == 0 ? 0 : _stages[i].Weight / total, total));
                        }
                        break;
                    case "cameras":
                        _cameras = e.GetProperty("states").EnumerateArray().Select(CameraState.FromJson).ToList();
                        cameras?.Report(_cameras);
                        break;
                    case "gov_data":
                        _sources = e.GetProperty("sources").EnumerateArray().Select(GovDataSource.FromJson).ToList();
                        govData?.Report(new GovDataReport(_sources, _alerts));
                        break;
                    case "alerts":
                        _alerts = e.GetProperty("states").EnumerateArray().Select(AlertState.FromJson).ToList();
                        govData?.Report(new GovDataReport(_sources, _alerts));
                        break;
                    case "result":
                        _result = e;
                        break;
                }
            }
        }

        string? Label(string? id) => _stages.FirstOrDefault(s => s.Id == id)?.Label ?? id;

        public BuildResult Finish(int exitCode)
        {
            lock (_lock)
            {
                if (_result is not { } r)
                {
                    var tail = _log.Where(l => l.StartsWith(EngineRunner.StderrPrefix)).TakeLast(3)
                        .Select(l => l[EngineRunner.StderrPrefix.Length..]);
                    // 0xC0000017 no memory, 0xC0000005 access violation, 0xC00000FD stack overflow
                    var hint = exitCode is unchecked((int)0xC0000017) or unchecked((int)0xC0000005) or unchecked((int)0xC00000FD)
                        ? " The PC may have run out of memory."
                        : "";
                    return new BuildResult
                    {
                        ExitCode = exitCode,
                        Log = [.. _log],
                        FailedStage = Label(_current),
                        Error = $"The map engine stopped without finishing (exit code {exitCode}).{hint} " + string.Join(" ", tail),
                    };
                }
                bool ok = r.GetProperty("ok").GetBoolean() && exitCode == 0;
                string? Str(string name) => r.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
                return new BuildResult
                {
                    Ok = ok,
                    CardPath = Str("card"),
                    Files = r.TryGetProperty("files", out var f) ? f.GetInt32() : 0,
                    Bytes = r.TryGetProperty("bytes", out var b) ? b.GetInt64() : 0,
                    Replaced = r.TryGetProperty("replaced", out var rp) ? rp.GetInt32() : 0,
                    Cameras = _cameras,
                    GovData = _sources.Count > 0 || _alerts.Count > 0 ? new GovDataReport(_sources, _alerts) : null,
                    FailedStage = ok ? null : Label(Str("stage") ?? _current),
                    Error = ok ? null : Str("error") ?? $"exit code {exitCode}",
                    ExitCode = exitCode,
                    Log = [.. _log],
                };
            }
        }
    }
}
