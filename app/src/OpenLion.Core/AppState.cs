using System.Text.Json;
using System.Text.Json.Serialization;
using OpenLion.Core.Drives;
using OpenLion.Core.Osm;

namespace OpenLion.Core;

/// <summary>Where OpenLion keeps its working files: %LOCALAPPDATA%\OpenLion. A developer build
/// (no bundled engine) may use the folder in the OPENLION_HOME environment variable instead;
/// an installed release ignores it.</summary>
public static class AppPaths
{
    public static string Root { get; set; } = Path.GetFullPath(
        !Engine.EngineLocator.HasBundledEngine() &&
        Environment.GetEnvironmentVariable("OPENLION_HOME") is { Length: > 0 } home
            ? home
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "OpenLion"));

    /// <summary>Throws unless <paramref name="path"/> is strictly inside <paramref name="parent"/>.
    /// Guards every recursive delete of a folder the app manages.</summary>
    public static string EnsureInside(string path, string parent)
    {
        var full = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar);
        var root = Path.GetFullPath(parent).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException($"Refusing to change {full}: it is not inside {root}");
        return full;
    }

    public static string CardsFolder => Path.Combine(Root, "cards");
    public static string StateFile => Path.Combine(Root, "state.json");
    public static string OsmFolder => Path.Combine(Root, "osm");
    /// <summary>One extract per country: Australia's stays where OpenLion 1.0 kept it.</summary>
    public static string OsmFolderFor(MapCountry c) =>
        c == MapCountry.Australia ? OsmFolder : Path.Combine(OsmFolder, c.Code.ToLowerInvariant());
    /// <summary>One folder per state's prepared speed zones (speed/vic, ...).</summary>
    public static string SpeedZonesFolderFor(Speed.SpeedZoneSource s) =>
        Path.Combine(Root, "speed", s.Code.ToLowerInvariant());
    /// <summary>Official speed camera lists, downloaded by the engine at each build (VIC.json, ...).</summary>
    public static string CamerasFolder => Path.Combine(Root, "cameras");
    /// <summary>Official school zone and level crossing lists and New Zealand's LINZ addresses and
    /// suburbs, downloaded by the engine (alerts/, linz/).</summary>
    public static string GovDataFolder => Path.Combine(Root, "govdata");
    /// <summary>The G-NAF release (house numbers), one zip at a time.</summary>
    public static string GnafFolder => Path.Combine(Root, "gnaf");
    /// <summary>Downloaded voice packs, one zip each.</summary>
    public static string VoicesFolder => Path.Combine(Root, "voices");
    /// <summary>Engine working folder: cached OSM reads and the new map tables.</summary>
    public static string BuildWorkFolder => Path.Combine(Root, "build", "work");
    /// <summary>The finished navigation/ folder that gets written to the new card.</summary>
    public static string BuildOutput => Path.Combine(Root, "build", "navigation");

    /// <summary>Checked copies of factory map discs, as plain ISOs.</summary>
    public static string DiscsFolder => Path.Combine(Root, "discs");
    /// <summary>The map disc build's own working folder.</summary>
    public static string DiscBuildWorkFolder => Path.Combine(Root, "disc-build", "work");
    /// <summary>The finished image of the new map disc.</summary>
    public static string DiscBuildOutput => Path.Combine(Root, "disc-build", "new-disc.iso");

    /// <summary>Folder for the PC copy of one factory card, named by label and volume serial.</summary>
    public static string CardCopyFolder(DriveSnapshot card)
    {
        var label = new string((card.Label.Length > 0 ? card.Label : "card")
            .Select(c => char.IsLetterOrDigit(c) || c is '-' or '_' ? c : '_').ToArray());
        return Path.Combine(CardsFolder, $"{label}_{card.VolumeSerial:X8}");
    }
}

/// <summary>A finished build: which factory card and OSM extracts it came from.</summary>
/// <param name="OsmFileName">The extract's file name; several countries' names joined by "+"
/// (see <see cref="OsmKey"/>).</param>
/// <param name="FailedDownloads">Official lists the build couldn't download, and what it used instead.</param>
/// <param name="BuiltBy">The OpenLion version that built it; null for 1.7.0 and earlier.</param>
/// <param name="FilesAdded">When the files it was built from were added (see <see cref="AddedKey"/>); null if it wasn't kept.</param>
/// <param name="FactoryFiles">The fingerprint of the factory copy it was built from (<see cref="Cards.FileManifest.Fingerprint"/>).
/// The card's serial isn't enough: some readers report none.</param>
public sealed record BuildRecord(string NavigationPath, uint FactoryVolumeSerial, string OsmFileName, DateOnly? OsmDate,
    int Files, long Bytes, DateTime BuiltUtc, bool Partial, string? FailedDownloads = null, string? BuiltBy = null,
    string? FilesAdded = null, string? FactoryFiles = null)
{
    /// <summary>What a build is keyed on: the extracts' file names in country order. One
    /// Australian extract gives its plain file name, as OpenLion 1.0 stored it.</summary>
    public static string OsmKey(IEnumerable<OsmExtract> extracts) => string.Join("+", extracts.Select(e => e.FileName));

    /// <summary><see cref="OsmKey"/> plus the speed zone data, G-NAF release and voice pack used, if any
    /// ("...|speed:VIC=Speed Zones September 2026|gnaf:g-naf_aug26_....zip|voice:elodie-v1"), the map
    /// program repair and any warnings left out, so a build is redone when any changes. Without them it's
    /// the plain OSM key, as earlier versions stored it.</summary>
    public static string Key(IEnumerable<OsmExtract> extracts, IEnumerable<Speed.SpeedZoneData>? speedZones,
        Addresses.GnafData? gnaf = null, string? voicePack = null, bool repairMapProgram = false,
        bool speedCameras = true, bool roadAlerts = true)
    {
        var key = OsmKey(extracts);
        var z = (speedZones ?? []).OrderBy(d => d.Code, StringComparer.Ordinal).ToList();
        if (z.Count > 0)
            key += "|speed:" + string.Join(",", z.Select(d => $"{d.Code}={d.SourceFile}"));
        if (gnaf is not null)
            key += "|gnaf:" + gnaf.FileName;
        if (voicePack is not null)
            key += "|voice:" + voicePack;
        if (repairMapProgram)
            key += "|map-program-repair";
        if (!speedCameras)
            key += "|no-speed-cameras";
        if (!roadAlerts)
            key += "|no-road-alerts";
        return key;
    }

    /// <summary>When each download or file of the owner's own was added. A newer file can have the same name as the one
    /// it replaced, so the names in the key aren't enough.</summary>
    public static string AddedKey(IEnumerable<OsmExtract> extracts, IEnumerable<Speed.SpeedZoneData> speedZones, Addresses.GnafData? gnaf) =>
        string.Join("|", [.. extracts.Select(e => $"osm:{e.AddedUtc:O}"),
            .. speedZones.OrderBy(d => d.Code, StringComparer.Ordinal).Select(d => $"{d.Code}:{d.AddedUtc:O}"),
            .. gnaf is null ? Array.Empty<string>() : [$"gnaf:{gnaf.AddedUtc:O}"]]);

    /// <summary>Still usable: every file is there at its right size, and it was built by this version of OpenLion
    /// from this card and extract. Another version may make different maps from the same data. What's in the files
    /// is checked before they're written to a card (<see cref="Cards.CardWriter"/>).</summary>
    /// <param name="filesAdded"><see cref="AddedKey"/> of the files there are now.</param>
    /// <param name="factoryFiles">The fingerprint of the factory copy there is now.</param>
    public bool Matches(FactoryCardRecord? factory, string? osmFileName, string? filesAdded = null, string? factoryFiles = null) =>
        FactoryFiles == factoryFiles &&
        (FilesAdded is null || filesAdded is null || FilesAdded == filesAdded) &&
        factory is not null && factory.VolumeSerial == FactoryVolumeSerial &&
        string.Equals(osmFileName, OsmFileName, StringComparison.OrdinalIgnoreCase) &&
        BuiltBy == Reports.ErrorReport.AppVersion && IsWhole();

    bool IsWhole()
    {
        try
        {
            var list = Cards.FileManifest.Read(Cards.FileManifest.PathFor(NavigationPath));
            var damage = Cards.FileManifest.Damage(list, NavigationPath, Cards.FileManifest.Navigation, checkContents: false);
            if (damage is not null)
                AppLog.Write($"build: the finished maps can't be used again: {damage}");
            return damage is null;
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            AppLog.Write("build: the finished maps can't be used again: " + e.Message);
            return false;
        }
    }
}

/// <summary>OpenLion's checked copy of a factory map disc.</summary>
/// <param name="Year">The year its map was made.</param>
/// <param name="Warning">For the owner of a version of the disc we haven't seen before, or "".</param>
public sealed record DiscCopyRecord(string Path, int Number, int? Year, string Sha256, long Bytes, string Warning = "")
{
    public bool IsThere => File.Exists(Path) && new FileInfo(Path).Length == Bytes;
    /// <summary>"VDO Maps disc, 2012 (number 21373)".</summary>
    public string Describe() => $"VDO Maps disc{(Year is { } y ? $", {y}" : "")} (number {Number})";
}

/// <summary>A finished map disc image: which factory disc and downloads it came from.</summary>
/// <param name="Sources">The downloads it was built from.</param>
/// <param name="States">Set for a test build of these states only.</param>
public sealed record DiscBuildRecord(string Path, string FactorySha256, string Sources, DateOnly? OsmDate, string Sha256, long Bytes,
    int Roads, int HouseNumbers, int Places, DateTime BuiltUtc, string? States, string BuiltBy)
{
    /// <summary>Still usable: it's all there, and this version of OpenLion built it from this disc and these downloads.</summary>
    public bool Matches(DiscCopyRecord? factory, string? sources) =>
        factory is not null && factory.Sha256 == FactorySha256 && sources == Sources && BuiltBy == Reports.ErrorReport.AppVersion &&
        File.Exists(Path) && new FileInfo(Path).Length == Bytes;
}

/// <summary>Remembered between runs: the factory card that was copied and the cards OpenLion wrote.</summary>
public sealed class AppState
{
    public FactoryCardRecord? Factory { get; set; }
    public string? FactoryCopyPath { get; set; }

    /// <summary>The factory card copied in an earlier run, when its verified copy is still on this PC
    /// and was made by OpenLion 1.3 or later (older copies left out config/ and the card's other
    /// root folders); otherwise null. Its files are checked against its lists before a build and a write.</summary>
    public FactoryCardRecord? UsableFactoryCopy() =>
        Factory is { CopyVerified: true } f && FactoryCopyPath is { } p &&
        Directory.Exists(Path.Combine(p, "navigation")) && Cards.CardCopier.CardRootOf(p) is not null &&
        File.Exists(Path.Combine(p, Cards.CardCopier.ManifestName)) && File.Exists(Path.Combine(p, Cards.CardCopier.CardRootManifestName))
            ? f
            : null;

    /// <summary>The saved copy of the factory card turned out to be damaged, so it's never offered again. Which card
    /// it came from is still remembered, and that card still can't be written to.</summary>
    public void DistrustFactoryCopy() => Factory = Factory is { } f ? f with { CopyVerified = false } : null;
    /// <summary>As saved in state.json; read it through <see cref="WrittenByOpenLion"/>.</summary>
    public List<uint> WrittenVolumeSerials { get; set; } = [];

    /// <summary>Volume serials of the cards OpenLion has started writing. 0 means the system reported no
    /// serial, so it identifies no card and never counts.</summary>
    [JsonIgnore]
    public IReadOnlySet<uint> WrittenByOpenLion => WrittenVolumeSerials.Where(s => s != 0).ToHashSet();

    /// <summary>Remembers a card before the first write to it, so that one left incomplete by a stopped or
    /// failed write can be written again.</summary>
    public void RememberWritten(uint volumeSerial)
    {
        if (volumeSerial != 0 && !WrittenVolumeSerials.Contains(volumeSerial))
            WrittenVolumeSerials.Add(volumeSerial);
    }

    /// <summary>The last finished map build, if any.</summary>
    public BuildRecord? Build { get; set; }
    /// <summary>Countries to put on the card (MapCountry codes); null means Australia, as in 1.0.</summary>
    public List<string>? Countries { get; set; }
    /// <summary>States whose speed zone data goes on the card (SpeedZoneSource codes); null means none.</summary>
    public List<string>? SpeedZones { get; set; }
    /// <summary>Add house numbers from G-NAF (Australia); null means yes, the default.</summary>
    public bool? HouseNumbers { get; set; }
    /// <summary>Put speed cameras on the card; null means yes, the default.</summary>
    public bool? SpeedCameras { get; set; }
    /// <summary>Put school zones and level crossings on the card; null means yes, the default.</summary>
    public bool? RoadAlerts { get; set; }
    /// <summary>The voice pack to install (Voices.VoicePack id); null means the factory voice.</summary>
    public string? VoicePack { get; set; }
    /// <summary>Repair the map program of a card it's offered for (Cards.MapProgramRepair); off by default.</summary>
    public bool RepairMapProgram { get; set; }

    /// <summary>The factory map disc copied in an earlier run.</summary>
    public DiscCopyRecord? DiscCopy { get; set; }
    /// <summary>The last finished map disc image, if any.</summary>
    public DiscBuildRecord? DiscBuild { get; set; }
    /// <summary>Add house numbers from G-NAF to a map disc; null means yes, the default.</summary>
    public bool? DiscHouseNumbers { get; set; }

    /// <summary>The copy made in an earlier run, if it's still there.</summary>
    public DiscCopyRecord? UsableDiscCopy() => DiscCopy is { IsThere: true } copy ? copy : null;

    static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    public static AppState Load()
    {
        try
        {
            return File.Exists(AppPaths.StateFile)
                ? JsonSerializer.Deserialize<AppState>(File.ReadAllText(AppPaths.StateFile), Json) ?? new AppState()
                : new AppState();
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException)
        {
            // starting over is right, but keep the old file: the next Save() would overwrite it
            AppLog.Write($"state: couldn't read {AppPaths.StateFile}, starting with defaults: {e.Message}");
            try { File.Copy(AppPaths.StateFile, AppPaths.StateFile + ".bad", overwrite: true); }
            catch (Exception x) when (x is IOException or UnauthorizedAccessException) { }
            return new AppState();
        }
    }

    public void Save()
    {
        Directory.CreateDirectory(AppPaths.Root);
        var tmp = AppPaths.StateFile + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(this, Json));
        File.Move(tmp, AppPaths.StateFile, overwrite: true);
    }
}
