using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;
using OpenLion.Core.Engine;
using OpenLion.Core.Osm;

namespace OpenLion.Core.Speed;

/// <summary>A state or territory and its open speed zone data, if OpenLion can use it
/// (see openlion/gov_speed.py and docs/21).</summary>
/// <param name="Code">Short code, also the folder name ("VIC").</param>
/// <param name="PackageApi">CKAN package_show URL that lists the dataset's files; null when not available yet.</param>
/// <param name="AllowedHosts">Hosts a data file may come from (the catalogue's links are only followed to these).</param>
/// <param name="Credit">Attribution the licence asks for ("© holder, licence"; the page puts "Speed data" before them).</param>
/// <param name="Blurb">What the data covers, shown beside the checkbox.</param>
/// <param name="EngineFetch">The engine command that downloads the data (gov_speed.py "fetch-wa"),
/// for data served in pages by a map server rather than as one file; null when the app downloads
/// the newest file listed in the catalogue itself.</param>
/// <param name="CountryCode">The map country the data belongs to (MapCountry code): the source is
/// only offered when that country is on the card.</param>
/// <param name="DataName">The data's name in its version ("Legal Speed Limits 5 November 2026"), for
/// sources whose catalogue has no file names; null takes the catalogue's own title.</param>
/// <param name="YearlyService">For data published as one ArcGIS service per year: a pattern for the
/// service name with the year as its first group. <see cref="PackageApi"/> is then the service list,
/// and the newest year is the version.</param>
/// <param name="ProgressUnit">What the engine counts while it downloads ("road sections", "signs").</param>
public sealed record SpeedZoneSource(string Code, string Title, Uri? PackageApi, IReadOnlyList<string> AllowedHosts,
    string Credit, int ApproxMb, string Blurb = "", string? EngineFetch = null, string CountryCode = "AU",
    string? DataName = null, string? YearlyService = null, string ProgressUnit = "road sections")
{
    public static readonly SpeedZoneSource Victoria = new("VIC", "Victoria",
        new Uri("https://discover.data.vic.gov.au/api/3/action/package_show?id=speed-zones"),
        ["opendata.transport.vic.gov.au", "discover.data.vic.gov.au"],
        "© State of Victoria (Department of Transport and Planning), CC BY 4.0", 480,
        "Every road in the state, updated monthly by the state government.");

    public static readonly SpeedZoneSource WesternAustralia = new("WA", "Western Australia",
        new Uri("https://catalogue.data.wa.gov.au/api/3/action/package_show?id=mrwa-legal-speed-limits"),
        ["catalogue.data.wa.gov.au", "gisservices.mainroads.wa.gov.au"],
        "© Main Roads Western Australia, CC BY 4.0", 16,
        "Signposted limits on state and many local roads, updated weekly by Main Roads WA.",
        "fetch-wa", DataName: "Legal Speed Limits");

    /// <summary>NZ's National Speed Limit Register: the legal register itself, every road in the country.
    /// Its version is the ArcGIS layer's last edit date (<see cref="PackageApi"/> is the layer's JSON).</summary>
    public static readonly SpeedZoneSource NewZealand = new("NZ", "New Zealand",
        new Uri("https://services.arcgis.com/CXBb7LAjgIIdcsPt/ArcGIS/rest/services/SpeedLimitZoneFull__View/FeatureServer/0?f=json"),
        ["services.arcgis.com"],
        "© NZ Transport Agency Waka Kotahi (National Speed Limit Register), CC BY 4.0", 180,
        "The legal speed limit register for every road, kept up to date by NZTA.",
        "fetch-nz", "NZ", "National Speed Limit Register");

    /// <summary>Transport for NSW's speed zone register. The file keeps one name, so its version is
    /// the catalogue's date for it ("Speed Zones 6 November 2026").</summary>
    public static readonly SpeedZoneSource NewSouthWales = new("NSW", "New South Wales",
        new Uri("https://opendata.transport.nsw.gov.au/data/api/3/action/package_show?id=speed-zones"),
        ["opendata.transport.nsw.gov.au"],
        "© Transport for NSW, CC BY", 375,
        "Every road in the state, from Transport for NSW's speed zone register.",
        DataName: "Speed Zones");

    /// <summary>The ACT's road network speed zones: a static view each year, as a new ArcGIS service.</summary>
    public static readonly SpeedZoneSource AustralianCapitalTerritory = new("ACT", "Australian Capital Territory",
        new Uri("https://services1.arcgis.com/E5n4f1VY84i0xSjy/ArcGIS/rest/services?f=json"),
        ["services1.arcgis.com"],
        "© ACT Government (Transport Canberra and City Services), CC BY 4.0", 15,
        "Every road in the territory, a yearly snapshot from the ACT Government.",
        "fetch-act", DataName: "Road Network Speed Zones",
        YearlyService: @"^ACTGOV_Road_Network_(\d{4})_Speed_Zones_view$");

    /// <summary>Queensland has no zone data, only a 2019–20 survey of its speed signs (never updated):
    /// the engine walks each sign's limit along its road (gov_signs.py).</summary>
    public static readonly SpeedZoneSource Queensland = new("QLD", "Queensland",
        new Uri("https://www.data.qld.gov.au/api/3/action/package_show?id=speed-limits-for-state-and-local-roads"),
        ["www.data.qld.gov.au"],
        "© State of Queensland (Department of Transport and Main Roads), CC BY 4.0", 22,
        "Signposted limits from a 2019–20 survey of the state's speed signs, not updated since.",
        "fetch-qld", DataName: "Speed limit signs", ProgressUnit: "signs");

    /// <summary>Tasmania's state road limits (Department of State Growth). The layer has no edit date, so
    /// <see cref="PackageApi"/> asks it for its newest LAST_UPDATED, which is the version.</summary>
    public static readonly SpeedZoneSource Tasmania = new("TAS", "Tasmania",
        new Uri("https://data.stategrowth.tas.gov.au/ags/rest/services/PUBLIC/SPEEDLIMITS/FeatureServer/1/query?where=1%3D1&f=json" +
                "&outStatistics=%5B%7B%22statisticType%22%3A%22max%22%2C%22onStatisticField%22%3A%22LAST_UPDATED%22%2C" +
                "%22outStatisticFieldName%22%3A%22newest%22%7D%5D"),
        ["data.stategrowth.tas.gov.au"],
        "© State of Tasmania (Department of State Growth), CC BY 3.0 AU", 7,
        "State highways and main roads only, kept up to date by the Department of State Growth.",
        "fetch-tas", DataName: "State Road Speed Limits");

    static SpeedZoneSource Later(string code, string title) => new(code, title, null, [], "", 0);

    /// <summary>The states and territories that publish usable open data, then New Zealand; only those
    /// with a <see cref="PackageApi"/> can be chosen (all of them now: <see cref="Later"/> is kept for the
    /// next one), and only for the countries on the card. South
    /// Australia and the Northern Territory are left off: they don't publish their speed limits in
    /// an open format (see <see cref="NotOpen"/>).</summary>
    public static readonly IReadOnlyList<SpeedZoneSource> All =
    [
        Victoria,
        WesternAustralia,
        NewSouthWales,
        Queensland,
        Tasmania,
        AustralianCapitalTerritory,
        NewZealand,
    ];

    /// <summary>States and territories with no open speed limit data, named in a note on the page.</summary>
    public static readonly IReadOnlyList<string> NotOpen = ["South Australia", "the Northern Territory"];

    public bool Available => PackageApi is not null;
    /// <summary>The map country this data is for.</summary>
    public MapCountry Country => MapCountry.ByCode(CountryCode) ?? MapCountry.Australia;

    public static SpeedZoneSource? ByCode(string? code) =>
        All.FirstOrDefault(s => string.Equals(s.Code, code, StringComparison.OrdinalIgnoreCase));
}

/// <summary>Prepared speed zones on this PC: the compact file the engine reads.</summary>
/// <param name="Name">The dataset file's title ("Speed Zones September 2026").</param>
/// <param name="SourceFile">The file it was made from (its name changes every month).</param>
public sealed record SpeedZoneData(string Code, string Path, string FileName, string Name, string SourceFile,
    long Bytes, DateTime? Modified, DateTime AddedUtc)
{
    public string Describe() => $"{Name}, ready to use";
}

/// <summary>The newest data file in the dataset.</summary>
public sealed record SpeedZoneRemote(Uri Url, string FileName, string Name, DateTime? Modified);

public class SpeedZoneException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>A download far bigger than the source ever is: the partial file is thrown away.</summary>
public sealed class TooBigException(string message) : SpeedZoneException(message);

/// <summary>
/// Gets one state's speed zones: asks the data catalogue (CKAN) for the newest GeoJSON, downloads
/// it, has the engine turn it into its compact file (python -m openlion.gov_speed prepare), and
/// keeps only that (about 20 MB instead of about 480 MB).
/// </summary>
public sealed class SpeedZoneDownloader(HttpClient http, string folder, SpeedZoneSource source)
{
    const string InfoFile = "zones.json";
    const string Prepared = "zones.bin";
    static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    public SpeedZoneSource Source => source;
    public string Folder => folder;

    /// <summary>The prepared data on this PC, or null.</summary>
    public SpeedZoneData? Cached()
    {
        try
        {
            var info = Path.Combine(folder, InfoFile);
            if (!File.Exists(info))
                return null;
            var d = JsonSerializer.Deserialize<SpeedZoneData>(File.ReadAllText(info), Json);
            if (d is null || d.Code != source.Code)
                return null;
            var path = Path.Combine(folder, Prepared);
            var fi = new FileInfo(path);
            return fi.Exists && fi.Length == d.Bytes ? d with { Path = path } : null;
        }
        catch (Exception x) when (x is IOException or JsonException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    /// <summary>Same file as the newest in the dataset.</summary>
    public static bool IsSame(SpeedZoneData? cached, SpeedZoneRemote remote) =>
        cached is not null && string.Equals(cached.SourceFile, remote.FileName, StringComparison.OrdinalIgnoreCase);

    public async Task<SpeedZoneRemote> CheckLatestAsync(CancellationToken ct = default)
    {
        if (source.PackageApi is not { } api)
            throw new SpeedZoneException($"There's no speed zone data for {source.Title} yet.");
        // ArcGIS service lists now and then come back empty for a moment: try a few times
        for (int attempt = 1; ; attempt++)
        {
            using var r = await http.GetAsync(api, ct);
            r.EnsureSuccessStatusCode();
            await using var s = await r.Content.ReadAsStreamAsync(ct);
            using var doc = await JsonDocument.ParseAsync(s, cancellationToken: ct);
            try
            {
                return source.EngineFetch is null ? Newest(doc.RootElement, source) : Dated(doc.RootElement, source);
            }
            catch (SpeedZoneException) when (source.YearlyService is not null && attempt < 3)
            {
                await Task.Delay(TimeSpan.FromSeconds(2 * attempt), ct);
            }
        }
    }

    /// <summary>For data the engine fetches: the catalogue's last-updated date (or the ArcGIS layer's last
    /// edit, or the newest date a statistics query returns) is the version ("wa-2026-11-05",
    /// "Legal Speed Limits 5 November 2026"). Public for tests.</summary>
    public static SpeedZoneRemote Dated(JsonElement reply, SpeedZoneSource source)
    {
        DateTime? when = null;
        string? title = null;
        if (source.YearlyService is { } pattern)
            return Yearly(reply, source, pattern);
        try
        {
            if (reply.TryGetProperty("result", out var r))        // CKAN package_show
            {
                if (r.TryGetProperty("metadata_modified", out var m) && m.ValueKind == JsonValueKind.String)
                    when = Date(m.GetString());
                if (r.TryGetProperty("title", out var t) && t.ValueKind == JsonValueKind.String)
                    title = t.GetString();
            }
            else if (reply.TryGetProperty("editingInfo", out var ed) && ed.ValueKind == JsonValueKind.Object)   // ArcGIS layer
            {
                foreach (var f in new[] { "dataLastEditDate", "lastEditDate" })
                    if (when is null && ed.TryGetProperty(f, out var ms) && ms.ValueKind == JsonValueKind.Number)
                        when = DateTimeOffset.FromUnixTimeMilliseconds(ms.GetInt64()).UtcDateTime;
            }
            else if (reply.TryGetProperty("features", out var fs) && fs.ValueKind == JsonValueKind.Array)   // ArcGIS statistics query
            {
                foreach (var f in fs.EnumerateArray())
                    if (f.TryGetProperty("attributes", out var at) && at.ValueKind == JsonValueKind.Object)
                        foreach (var v in at.EnumerateObject())
                            if (when is null && v.Value.ValueKind == JsonValueKind.Number && v.Value.TryGetInt64(out var ms))
                                when = DateTimeOffset.FromUnixTimeMilliseconds(ms).UtcDateTime;
            }
        }
        catch (Exception e) when (e is KeyNotFoundException or InvalidOperationException or ArgumentOutOfRangeException)
        {
            throw new SpeedZoneException($"The {source.Title} data catalogue sent an answer OpenLion doesn't understand.", e);
        }
        if (when is null)
            throw new SpeedZoneException($"The {source.Title} data catalogue gave no date for its speed limits.");
        title = source.DataName ?? title;
        var name = $"{(string.IsNullOrWhiteSpace(title) ? "Speed limits" : title)} {when.Value.ToString("d MMMM yyyy", CultureInfo.InvariantCulture)}";
        return new SpeedZoneRemote(source.PackageApi!, $"{source.Code.ToLowerInvariant()}-{when.Value:yyyy-MM-dd}", name, when);
    }

    /// <summary>The newest year in an ArcGIS service list ("act-2025", "Road Network Speed Zones 2025").</summary>
    static SpeedZoneRemote Yearly(JsonElement reply, SpeedZoneSource source, string pattern)
    {
        var re = new System.Text.RegularExpressions.Regex(pattern);
        int year = 0;
        if (reply.TryGetProperty("services", out var list) && list.ValueKind == JsonValueKind.Array)
            foreach (var s in list.EnumerateArray())
                if (s.TryGetProperty("name", out var n) && n.ValueKind == JsonValueKind.String &&
                    re.Match(n.GetString()!) is { Success: true } m && int.TryParse(m.Groups[1].Value, out var y))
                    year = Math.Max(year, y);
        if (year == 0)
            throw new SpeedZoneException($"The {source.Title} map service lists no speed zone data.");
        return new SpeedZoneRemote(source.PackageApi!, $"{source.Code.ToLowerInvariant()}-{year}",
            $"{source.DataName ?? "Speed zones"} {year}", new DateTime(year, 1, 1, 0, 0, 0, DateTimeKind.Utc));
    }

    /// <summary>The newest GeoJSON resource in a CKAN package_show reply. Public for tests.</summary>
    public static SpeedZoneRemote Newest(JsonElement reply, SpeedZoneSource source)
    {
        SpeedZoneRemote? best = null;
        try
        {
            foreach (var res in reply.GetProperty("result").GetProperty("resources").EnumerateArray())
            {
                string? Str(string n) => res.TryGetProperty(n, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
                if (!Uri.TryCreate(Str("url"), UriKind.Absolute, out var url) || !Allowed(url, source))
                    continue;
                var name = Path.GetFileName(url.AbsolutePath);
                // NSW labels its GeoJSON "data": go by the file name too
                if (name.Length == 0 || !(string.Equals(Str("format"), "geojson", StringComparison.OrdinalIgnoreCase) ||
                                          name.EndsWith(".geojson", StringComparison.OrdinalIgnoreCase)))
                    continue;
                var when = Date(Str("last_modified")) ?? Date(Str("created"));
                var title = Str("name") ?? name;
                if (source.DataName is { } dn && when is { } w)
                {
                    // one file name for every version: the catalogue's date tells them apart
                    name = $"{Path.GetFileNameWithoutExtension(name)}_{w:yyyy-MM-dd}{Path.GetExtension(name)}";
                    title = $"{dn} {w.ToString("d MMMM yyyy", CultureInfo.InvariantCulture)}";
                }
                if (best is null || (when ?? DateTime.MinValue) > (best.Modified ?? DateTime.MinValue))
                    best = new SpeedZoneRemote(url, name, title, when);
            }
        }
        catch (Exception e) when (e is KeyNotFoundException or InvalidOperationException)
        {
            throw new SpeedZoneException($"The {source.Title} data catalogue sent an answer OpenLion doesn't understand.", e);
        }
        return best ?? throw new SpeedZoneException($"The {source.Title} data catalogue lists no GeoJSON file.");
    }

    static bool Allowed(Uri url, SpeedZoneSource source) =>
        url.Scheme == Uri.UriSchemeHttps && source.AllowedHosts.Contains(url.Host, StringComparer.OrdinalIgnoreCase);

    static DateTime? Date(string? s) =>
        DateTime.TryParse(s, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var d)
            ? d : null;

    /// <summary>Downloads the file (resuming a stopped download), prepares it with the engine and
    /// keeps the prepared file.</summary>
    public async Task<SpeedZoneData> DownloadAsync(SpeedZoneRemote remote, EnginePaths engine,
        IProgress<DownloadProgress>? progress = null, CancellationToken ct = default)
    {
        if (!Allowed(remote.Url, source))
            throw new SpeedZoneException($"Refusing to download from {remote.Url.Host}.");
        Directory.CreateDirectory(folder);
        string geo;
        if (source.EngineFetch is { } cmd)
            geo = await EngineFetchAsync(engine, cmd, progress, ct);
        else
        {
            geo = Path.Combine(folder, remote.FileName);
            var part = geo + ".part";
            foreach (var stale in Directory.GetFiles(folder, "*.part").Where(p => !p.Equals(part, StringComparison.OrdinalIgnoreCase)))
            {
                try { File.Delete(stale); } // a half-finished older download
                catch (Exception e) when (e is IOException or UnauthorizedAccessException) { AppLog.Write($"couldn't delete {stale}: {e.Message}"); }
            }
            if (!File.Exists(geo))
            {
                try
                {
                    await FetchAsync(remote.Url, part, progress, ct);
                }
                catch (TooBigException)
                {
                    File.Delete(part);   // don't resume a file that's already too big
                    throw;
                }
                File.Move(part, geo, overwrite: true);
            }
        }

        progress?.Report(new DownloadProgress(DownloadPhase.Verifying, 0, null, 0));
        var bin = Path.Combine(folder, Prepared + ".new");
        var log = new List<string>();
        int code = await EngineRunner.RunAsync(engine, ["-m", "openlion.gov_speed", "prepare", geo, bin],
            line => { lock (log) log.Add(line); }, ct);
        if (code != 0 || !File.Exists(bin))
        {
            File.Delete(geo);   // most likely a damaged download: fetch it again next time
            string tail;
            lock (log) tail = string.Join(" ", log.Where(l => l.StartsWith(EngineRunner.StderrPrefix)).TakeLast(2)
                .Select(l => l[EngineRunner.StderrPrefix.Length..]));
            throw new SpeedZoneException($"The {source.Title} speed zone file couldn't be read (exit code {code}). " +
                                         "Press Download to try again. " + tail);
        }
        var final = Path.Combine(folder, Prepared);
        File.Move(bin, final, overwrite: true);
        File.Delete(geo);
        var data = new SpeedZoneData(source.Code, final, Prepared, remote.Name, remote.FileName,
            new FileInfo(final).Length, remote.Modified, DateTime.UtcNow);
        var info = Path.Combine(folder, InfoFile);
        File.WriteAllText(info + ".tmp", JsonSerializer.Serialize(data, Json));
        File.Move(info + ".tmp", info, overwrite: true);
        return data;
    }

    /// <summary>Has the engine download the data (python -m openlion.gov_speed fetch-wa folder): it
    /// prints "progress n" while it pages through the map server, then the data's name and the
    /// file it wrote. Returns that file, which must be in this source's folder.</summary>
    async Task<string> EngineFetchAsync(EnginePaths engine, string cmd, IProgress<DownloadProgress>? progress,
        CancellationToken ct)
    {
        var lines = new List<string>();
        int code = await EngineRunner.RunAsync(engine, ["-m", "openlion.gov_speed", cmd, folder], line =>
        {
            lock (lines) lines.Add(line);
            if (line.StartsWith("progress ", StringComparison.Ordinal) && long.TryParse(line[9..], out var n))
                progress?.Report(new DownloadProgress(DownloadPhase.Downloading, n, null, 0));
        }, ct);
        List<string> output;
        lock (lines) output = [.. lines.Where(l => !l.StartsWith(EngineRunner.StderrPrefix) && !l.StartsWith("progress "))];
        string? path = output.Count > 0 ? output[^1].Trim() : null;
        if (code != 0 || path is null)
        {
            string tail;
            lock (lines) tail = string.Join(" ", lines.Where(l => l.StartsWith(EngineRunner.StderrPrefix)).TakeLast(2)
                .Select(l => l[EngineRunner.StderrPrefix.Length..]));
            throw new SpeedZoneException($"The {source.Title} speed limits couldn't be downloaded (exit code {code}). " +
                                         "Check your internet connection and press Download to try again. " + tail);
        }
        var full = Path.GetFullPath(path);
        if (!full.StartsWith(Path.GetFullPath(folder).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase) || !File.Exists(full))
            throw new SpeedZoneException($"The map engine wrote the {source.Title} speed limits somewhere unexpected: {full}");
        return full;
    }

    /// <summary>The largest download accepted from this source: four times its usual size, at least 256 MB.</summary>
    public long MaxBytes => Math.Max(source.ApproxMb, 64) * 4L * 1024 * 1024;

    async Task FetchAsync(Uri url, string part, IProgress<DownloadProgress>? progress, CancellationToken ct)
    {
        long have = File.Exists(part) ? new FileInfo(part).Length : 0;
        using var req = new HttpRequestMessage(HttpMethod.Get, url);
        if (have > 0)
            req.Headers.Range = new RangeHeaderValue(have, null);
        using var r = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, ct);
        if (r.RequestMessage?.RequestUri is { } final && !Allowed(final, source))
            throw new SpeedZoneException($"The download was redirected to {final.Host}; OpenLion only downloads " +
                                         $"{source.Title} speed zones from {string.Join(", ", source.AllowedHosts)}.");
        if (r.StatusCode == HttpStatusCode.RequestedRangeNotSatisfiable && have > 0)
        {
            // complete only if the server says the file is exactly what we have; otherwise it changed: start over
            if (r.Content.Headers.ContentRange?.Length == have)
                return;
            File.Delete(part);
            await FetchAsync(url, part, progress, ct);
            return;
        }
        r.EnsureSuccessStatusCode();
        bool resume = have > 0 && r.StatusCode == HttpStatusCode.PartialContent;
        if (!resume)
            have = 0;
        long? total = r.Content.Headers.ContentLength is { } cl ? cl + have : null;
        if (total > MaxBytes)
            throw new TooBigException($"The {source.Title} speed zone file is {total / 1e6:N0} MB, far bigger than " +
                                         $"expected (about {source.ApproxMb} MB). Not downloaded.");
        await using var src = await r.Content.ReadAsStreamAsync(ct);
        await using var dst = new FileStream(part, resume ? FileMode.Append : FileMode.Create, FileAccess.Write,
            FileShare.None, 1 << 20, FileOptions.Asynchronous);
        var buf = new byte[1 << 20];
        long done = have, since = 0;
        var clock = System.Diagnostics.Stopwatch.StartNew();
        var tick = TimeSpan.Zero;
        double rate = 0;
        int n;
        while ((n = await src.ReadAsync(buf, ct)) > 0)
        {
            await dst.WriteAsync(buf.AsMemory(0, n), ct);
            done += n;
            since += n;
            if (done > MaxBytes)
                throw new TooBigException($"The {source.Title} speed zone file is over {MaxBytes / 1e6:N0} MB, far bigger " +
                                             $"than expected (about {source.ApproxMb} MB). Download stopped.");
            var now = clock.Elapsed;
            if (now - tick >= TimeSpan.FromMilliseconds(250))
            {
                var inst = since / (now - tick).TotalSeconds;
                rate = rate == 0 ? inst : rate * 0.8 + inst * 0.2;
                tick = now;
                since = 0;
                progress?.Report(new DownloadProgress(DownloadPhase.Downloading, done, total, rate));
            }
        }
        progress?.Report(new DownloadProgress(DownloadPhase.Downloading, done, total, rate));
        if (total is { } want && done != want)
            throw new SpeedZoneException($"The {source.Title} download stopped early ({done / 1e6:N0} of {want / 1e6:N0} MB). " +
                                         "Press Download to carry on.");
    }
}
