using System.IO;
using System.Runtime.CompilerServices;
using OpenLion.Core;

namespace OpenLion.ViewModels;

/// <summary>Optional step: which warnings go on the card. The engine downloads the official lists itself when
/// the build starts, so there's nothing to fetch here.</summary>
public sealed class RoadWarningsStep(Session session) : StepViewModel("Road Warnings")
{
    public bool SpeedCameras
    {
        get => session.SpeedCameras;
        set { session.State.SpeedCameras = value; Save(value); }
    }

    /// <summary>School zones and level crossings.</summary>
    public bool RoadAlerts
    {
        get => session.RoadAlerts;
        set { session.State.RoadAlerts = value; Save(value); }
    }

    /// <summary>Where each comes from, for the countries on the card.</summary>
    public string CameraNote => Core.Speed.SpeedCameras.Preview(session.Countries);
    public string AlertNote => Core.Speed.RoadAlerts.Preview(session.Countries);

    public override bool CanGoNext => true;

    public override void OnEnter()
    {
        Raise(nameof(CameraNote)); Raise(nameof(AlertNote)); // the countries may have changed on the Maps step
    }

    void Save(bool on, [CallerMemberName] string? choice = null)
    {
        try { session.State.Save(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { AppLog.Write("warnings: state not saved: " + e.Message); }
        AppLog.Write($"warnings: {choice} {(on ? "chosen" : "not wanted")}");
        Raise(choice);
    }
}
