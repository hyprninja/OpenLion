using OpenLion.Core.Discs;

namespace OpenLion.Core.Tests;

public class DiscBurnerTests
{
    static readonly BurnerStatus Ready = new(1, HasDisc: true, IsCd: true, IsBlank: true, FreeBytes: 700_000_000);

    [Fact]
    public void OnlyABlankCdThatIsBigEnoughWillDo()
    {
        Assert.Null(Ready.WhyNot(700_000_000));
        foreach (var (status, why) in new[]
        {
            (new BurnerStatus(0), "No CD burner"),
            (Ready with { Burners = 2 }, "More than one"),
            (Ready with { IsBusy = true }, "busy"),
            (Ready with { HasDisc = false }, "Put a blank CD-R"),
            (Ready with { IsCd = false }, "isn't a CD"),
            (Ready with { IsBlank = false }, "isn't blank"),
            (Ready with { FreeBytes = 699_999_999 }, "too small"),
        })
            Assert.Contains(why, status.WhyNot(700_000_000));
    }

#if !WINDOWS
    /// <summary>In the shape that drutil's own document type gives. No real burner has been tried.</summary>
    static string Xml(params string[] deviceStatuses) =>
        """<?xml version="1.0" encoding="UTF-8" standalone="yes"?><!DOCTYPE statusdoc [<!ELEMENT statusdoc (statusfordevice)*>]><statusdoc>""" +
        string.Concat(deviceStatuses.Select(s => $"""<statusfordevice><device index="1"><vendor name="ACME"/></device><deviceStatus><writeSpeed currentSpeed="0"/>{s}<trayState value="closed"/></deviceStatus></statusfordevice>""")) +
        "</statusdoc>";

    static string Disc(string kind, bool blank, string free) =>
        $"""<mediaInfo>{(blank ? "<blank/>" : "")}<usedSpace msf="00:00:00"/><freeSpace msf="{free}"/><overwritableSpace msf="{free}"/><mediaClass value="{kind}"/><mediaType value="{kind}-R"/></mediaInfo><mediaIsPresent/>""";

    [Fact]
    public void ReadsWhatMacOsSaysAboutTheBurner()
    {
        Assert.Equal(new BurnerStatus(0), MacDiscBurner.Parse(Xml()));
        Assert.Equal(new BurnerStatus(1), MacDiscBurner.Parse(Xml("")));
        Assert.Equal(new BurnerStatus(1, IsBusy: true), MacDiscBurner.Parse(Xml("<mediaIsInTransition/>")));
        Assert.Equal(new BurnerStatus(1, false, true, true, true, 359_847L * 2048), MacDiscBurner.Parse(Xml(Disc("CD", true, "79:57:72"))));
        Assert.Equal(new BurnerStatus(1, false, true, true, false, 0), MacDiscBurner.Parse(Xml(Disc("CD", false, "00:00:00"))));
        Assert.False(MacDiscBurner.Parse(Xml(Disc("DVD", true, "510:00:00"))).IsCd);
        Assert.Equal(new BurnerStatus(2), MacDiscBurner.Parse(Xml(Disc("CD", true, "79:57:72"), "")));
    }

    [Fact]
    public void AsksMacOsNotToChangeWhatItBurns()
    {
        var args = MacDiscBurner.Arguments("/a b/new.iso");
        Assert.Equal(("burn", "/a b/new.iso"), (args[0], args[^1]));
        Assert.Subset(args.ToHashSet(), new HashSet<string> { "-nosynthesize", "-noaddpmap", "-nooptimizeimage", "-forceclose", "-noeject" });
        Assert.DoesNotContain(args, a => a.Contains("erase"));
    }

    /// <summary>A warning beside drutil's answer mustn't make it unreadable.</summary>
    [Fact]
    public async Task ErrorOutputIsKeptApart()
    {
        var lines = new List<(string, bool)>();
        await MacDiscBurner.RunAsync("/bin/sh", ["-c", "echo answer; echo warning >&2"], (line, isError) => lines.Add((line, isError)), TimeSpan.FromSeconds(20), default);
        Assert.Equal([("answer", false), ("warning", true)], lines.Order());
    }

    /// <summary>What's left when a burner is unplugged: a tool that never ends by itself.</summary>
    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task AToolThatNeverFinishesIsEnded(bool stopped)
    {
        using var stop = new CancellationTokenSource(stopped ? 200 : Timeout.Infinite);
        var run = MacDiscBurner.RunAsync("/bin/sleep", ["600"], (_, _) => { }, stopped ? TimeSpan.FromMinutes(5) : TimeSpan.FromMilliseconds(200), stop.Token);
        Assert.NotEqual(0, await run.WaitAsync(TimeSpan.FromSeconds(20)));
    }

    /// <summary>A tool stuck on a burner can't even be ended. Here it's a process the tool leaves behind.</summary>
    [Fact]
    public async Task OneThatCantBeEndedIsLeft()
    {
        using var stop = new CancellationTokenSource();
        var run = MacDiscBurner.RunAsync("/bin/sh", ["-c", "(sleep 15 &); echo left; sleep 15"], (_, _) => stop.CancelAfter(1), TimeSpan.FromMinutes(5), stop.Token);
        await Assert.ThrowsAsync<DiscException>(() => run.WaitAsync(TimeSpan.FromSeconds(10)));
    }
#endif
}
