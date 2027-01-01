using System.IO;
using OpenLion.Core;
using OpenLion.Core.Discs;
using OpenLion.Core.Drives;
using OpenLion.Core.Engine;
using OpenLion.Core.Osm;

namespace OpenLion.ViewModels;

/// <summary>What the map disc's steps need from outside: the disc drives, the map engine and the burner. Tests give their own.</summary>
public sealed record DiscTools
{
    public Func<List<MapDisc>> ReadDiscs { get; init; } = MapDiscs.InDrives;
    /// <summary>Opens the disc mounted there, to read its sectors.</summary>
    public Func<string, Stream> OpenDisc { get; init; } = DiscReader.OpenDrive;
    public Func<string, CancellationToken, Task<DiscCheckResult>> Check { get; init; } = DiscCheck.RunAsync;
    /// <summary>Checks an image and saves it as a plain ISO: (image, copy, ct).</summary>
    public Func<string, string, CancellationToken, Task<DiscCheckResult>> Save { get; init; } = DiscCheck.SaveAsync;
    public Func<DiscBuildRequest, IProgress<BuildProgress>?, CancellationToken, Task<DiscBuildResult>> Build { get; init; } = DiscBuild.RunAsync;
    /// <summary>Null where OpenLion can't burn yet.</summary>
    public IDiscBurner? Burner { get; init; } = Platform.Burner;
}

/// <summary>State shared between the steps for a factory map disc.</summary>
public sealed class DiscSession(AppState state, DiscTools tools) : MapSession(state)
{
    public DiscTools Tools { get; } = tools;

    public override IReadOnlyList<CountryChoice> CountryChoices { get; } = [new("Australia", "", [MapCountry.Australia])];

    /// <summary>Kept apart from the card's: nothing chosen for one goes into the other.</summary>
    public override bool WantsHouseNumbers { get => State.DiscHouseNumbers ?? true; set => State.DiscHouseNumbers = value; }

    /// <summary>The disc or image chosen on Factory Maps; null when an earlier copy is used.</summary>
    public DiscCandidate? Source { get; set; }

    /// <summary>OpenLion's checked copy of it (set by the Copy Disc step).</summary>
    public DiscCopyRecord? Copy { get; set; }

    /// <summary>The finished disc image (set by the Build Maps step).</summary>
    public DiscBuildRecord? Build { get; set; }

    public void UseSavedCopy()
    {
        Source = null;
        Copy = State.UsableDiscCopy();
    }

    /// <summary>What a build is keyed on, besides the factory disc: the very files, by when they were added.</summary>
    public string? Sources() => Osm is { } osm ? BuildRecord.AddedKey(osm, [], Gnaf) : null;

    /// <summary>What to tell the owner. The system's own words for a full disk end with the path of the unfinished file.</summary>
    public static string Explain(Exception e) => e is IOException && e.HResult is NoSpaceOnMac or NoSpaceOnWindows
        ? "The disk is full. Free some space and try again." : e.Message;

    /// <summary>ENOSPC, and ERROR_DISK_FULL as an HRESULT.</summary>
    const int NoSpaceOnMac = 28, NoSpaceOnWindows = unchecked((int)0x80070070);

    /// <summary>Not being able to save only matters the next time OpenLion starts, so it never stops a step.</summary>
    public void SaveState()
    {
        try { State.Save(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { AppLog.Write($"disc: state not saved: {e.GetType().Name}"); }
    }
}
