namespace OpenLion.Core.Discs;

/// <summary>The CD burners connected now, and what's in the one that will be used.</summary>
/// <param name="Burners">How many are connected.</param>
public sealed record BurnerStatus(int Burners, bool IsBusy = false, bool HasDisc = false, bool IsCd = false, bool IsBlank = false, long FreeBytes = 0)
{
    /// <summary>Why an image of this size can't be burned now, or null if it can. OpenLion only ever writes to a blank disc.</summary>
    public string? WhyNot(long bytes) => this switch
    {
        { Burners: 0 } => "No CD burner is connected.",
        { Burners: > 1 } => "More than one burner is connected. Unplug the others, so OpenLion can't use the wrong one.",
        { IsBusy: true } => "The burner is busy. Wait a moment.",
        { HasDisc: false } => "Put a blank CD-R in the burner.",
        { IsCd: false } => "That disc isn't a CD. Put a blank CD-R in, not a DVD.",
        { IsBlank: false } => "That CD isn't blank. OpenLion only writes to a blank one, so put a new CD-R in.",
        _ when FreeBytes < bytes => $"That CD is too small: it holds {FreeBytes / 1e6:N0} MB and the maps need {bytes / 1e6:N0} MB.",
        _ => null,
    };
}

public interface IDiscBurner
{
    BurnerStatus Status();

    /// <summary>Burns the image to the blank CD in the burner, and leaves the CD in. Throws <see cref="DiscException"/> if it fails.
    /// Stopping it once it's writing spoils the CD.</summary>
    /// <param name="progress">0 to 100, or null while it can't tell.</param>
    Task BurnAsync(string image, IProgress<double?>? progress, CancellationToken ct);
}
