using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace OpenLion.Core.Discs;

/// <summary>Burns with macOS's own tools: drutil says what's in the burner, hdiutil burns.</summary>
public sealed partial class MacDiscBurner : IDiscBurner
{
    const string StatusTool = "/usr/bin/drutil", BurnTool = "/usr/bin/hdiutil";
    /// <summary>Slow burns are read best by an old drive. A burner that can't go this slowly uses its slowest speed.</summary>
    const string Speed = "8";
    /// <summary>A full CD takes 10 minutes at that speed. These only end a tool that will never finish, as when the burner
    /// is unplugged.</summary>
    static readonly TimeSpan BurnLimit = TimeSpan.FromMinutes(60), StatusLimit = TimeSpan.FromSeconds(30);
    /// <summary>For a tool that's stuck on the burner, which macOS can't end either.</summary>
    static readonly TimeSpan EndLimit = TimeSpan.FromSeconds(5);
    const int FramesPerSecond = 75, SecondsPerMinute = 60;

    public BurnerStatus Status()
    {
        var xml = new StringBuilder();
        int code = RunAsync(StatusTool, ["status", "-xml"], (line, isError) => { if (!isError) xml.AppendLine(line); }, StatusLimit, CancellationToken.None).GetAwaiter().GetResult();
        return code == 0 ? Parse(xml.ToString()) : new BurnerStatus(0);
    }

    /// <summary>Reads `drutil status -xml`. Its own document type says what each element means. Public for tests.</summary>
    public static BurnerStatus Parse(string xml)
    {
        using var reader = XmlReader.Create(new StringReader(xml), new XmlReaderSettings { DtdProcessing = DtdProcessing.Ignore });
        var burners = XDocument.Load(reader).Root!.Elements("statusfordevice").ToList();
        if (burners.Count != 1 || burners[0].Element("deviceStatus") is not { } status)
            return new BurnerStatus(burners.Count);
        var disc = status.Element("mediaInfo");
        return new BurnerStatus(1,
            IsBusy: status.Element("mediaIsInTransition") is not null || status.Element("mediaIsBusy") is not null,
            HasDisc: disc is not null,
            IsCd: disc?.Element("mediaClass")?.Attribute("value")?.Value == "CD",
            IsBlank: disc?.Element("blank") is not null,
            FreeBytes: Bytes(disc?.Element("freeSpace")?.Attribute("msf")?.Value));
    }

    /// <summary>"79:57:72" is minutes, seconds and 75ths of a second, one sector each.</summary>
    static long Bytes(string? length)
    {
        var parts = (length ?? "").Split(':');
        return parts.Length == 3 && long.TryParse(parts[0], out var m) && long.TryParse(parts[1], out var s) && long.TryParse(parts[2], out var f)
            ? ((m * SecondsPerMinute + s) * FramesPerSecond + f) * DiscReader.Sector
            : 0;
    }

    /// <summary>hdiutil's arguments. By default it may change what it burns to suit a Mac, so that's turned off: the unit
    /// needs every sector where the image has it. Public for tests.</summary>
    public static string[] Arguments(string image) =>
        ["burn", "-nosynthesize", "-noaddpmap", "-nooptimizeimage", "-forceclose", "-noverifyburn", "-noeject", "-speed", Speed, "-puppetstrings", image];

    public async Task BurnAsync(string image, IProgress<double?>? progress, CancellationToken ct)
    {
        var said = new List<string>();
        ct.ThrowIfCancellationRequested();
        int code = await RunAsync(BurnTool, Arguments(image), (line, _) =>
        {
            if (Percent().Match(line) is { Success: true } m)
                progress?.Report(double.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture) is >= 0 and var p ? p : null);
            else if (line.Length > 0)
                said.Add(line);
        }, BurnLimit, ct);
        foreach (var line in said)
            AppLog.Write("burn: " + line.Replace(image, "%IMAGE%"));
        ct.ThrowIfCancellationRequested();
        if (code != 0)
            throw new DiscException($"macOS couldn't burn the CD (error {code}).");
    }

    [GeneratedRegex(@"^PERCENT(?:AGE)?:\s*(-?[0-9.]+)")]
    private static partial Regex Percent();

    /// <param name="onLine">Each line, and whether it's from the tool's error output.</param>
    /// <returns>Its exit code. A tool that's stopped, or that runs past the limit, is ended, and its code isn't 0.</returns>
    /// <exception cref="DiscException">It couldn't be ended.</exception>
    public static async Task<int> RunAsync(string tool, string[] arguments, Action<string, bool> onLine, TimeSpan limit, CancellationToken ct)
    {
        using var process = Process.Start(new ProcessStartInfo(tool, arguments)
        {
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
        })!;
        process.StandardInput.Close();      // it can't stop to ask for a disc
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(ct);
        stop.CancelAfter(limit);
        using var end = stop.Token.Register(() => process.Kill(entireProcessTree: true));
        var gate = new object();
        async Task Pump(StreamReader from, bool isError)
        {
            while (await from.ReadLineAsync().ConfigureAwait(false) is { } line)
                lock (gate)
                    onLine(line, isError);
        }
        var pumps = Task.WhenAll(Pump(process.StandardOutput, false), Pump(process.StandardError, true));
        try { await pumps.WaitAsync(stop.Token).ConfigureAwait(false); }
        catch (OperationCanceledException)
        {
            try { await pumps.WaitAsync(EndLimit, CancellationToken.None).ConfigureAwait(false); }
            catch (TimeoutException e) { throw new DiscException("The burner doesn't answer.", e); }
        }
        await process.WaitForExitAsync().ConfigureAwait(false);
        return process.ExitCode;
    }
}
