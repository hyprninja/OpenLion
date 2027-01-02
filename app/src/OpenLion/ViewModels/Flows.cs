using OpenLion.Core.Flow;

namespace OpenLion.ViewModels;

/// <summary>
/// Every state machine in the wizard, in one place. The steps run from these tables, the tests check
/// them, and docs/28_app_states.md is generated from them (AppFlowTests). To change a flow, change the
/// table here, then the step, then regenerate the doc.
/// </summary>
public static class Flows
{
    public static readonly StateFlow<ActivityState> Activity = new("activity",
        "The foreground job on a download step (Maps, Speed Limits, House Numbers, Voice): a download, " +
        "an import, or an immediate problem such as a missing engine. Checking what's online runs alongside it " +
        "(IsChecking) and is not part of this machine. A stop is not a failure: it shows a neutral notice.",
        ActivityState.Idle,
        (ActivityState.Idle, [ActivityState.Working, ActivityState.Failed]),
        (ActivityState.Working, [ActivityState.Idle, ActivityState.Failed, ActivityState.Stopped]),
        (ActivityState.Failed, [ActivityState.Idle, ActivityState.Working]),
        (ActivityState.Stopped, [ActivityState.Idle, ActivityState.Working, ActivityState.Failed]));

    public static readonly StateFlow<MapsPhase> Maps = new("maps",
        "Factory Maps: a factory card or map disc in the drives, or a disc image, which the engine checks first " +
        "(Checking). One find is chosen by itself. Between a card and a disc the owner chooses. Only Chosen lists the " +
        "steps that follow and lets the wizard go on. NotUsable keeps the reason an image was refused on the page.",
        MapsPhase.Looking,
        (MapsPhase.Looking, [MapsPhase.Checking, MapsPhase.Choosing, MapsPhase.Chosen]),
        (MapsPhase.Checking, [MapsPhase.Looking, MapsPhase.Choosing, MapsPhase.Chosen, MapsPhase.NotUsable]),
        (MapsPhase.Choosing, [MapsPhase.Looking, MapsPhase.Checking, MapsPhase.Chosen]),
        (MapsPhase.Chosen, [MapsPhase.Looking, MapsPhase.Checking, MapsPhase.Choosing, MapsPhase.NotUsable]),
        (MapsPhase.NotUsable, [MapsPhase.Looking, MapsPhase.Checking, MapsPhase.Choosing, MapsPhase.Chosen]));

    public static readonly StateFlow<CopyPhase> Copy = new("copy",
        "Copy Card: copy the factory card and check every file, then check OpenLion can re-create its map " +
        "tables byte for byte. A copy from an earlier run goes straight to Verified, or to Failed if it can't be used any " +
        "more. Only Verified lets the wizard go on.",
        CopyPhase.Waiting,
        (CopyPhase.Waiting, [CopyPhase.Copying, CopyPhase.Verified, CopyPhase.Failed]),
        (CopyPhase.Copying, [CopyPhase.Checking, CopyPhase.Failed, CopyPhase.Cancelled]),
        (CopyPhase.Checking, [CopyPhase.Verified, CopyPhase.Failed, CopyPhase.Cancelled]),
        (CopyPhase.Verified, [CopyPhase.Copying, CopyPhase.Failed]),
        (CopyPhase.Failed, [CopyPhase.Copying, CopyPhase.Verified]),
        (CopyPhase.Cancelled, [CopyPhase.Copying, CopyPhase.Verified, CopyPhase.Failed]));

    public static readonly StateFlow<CopyPhase> CopyDisc = new("copy disc",
        "Copy Disc: read every sector of the factory disc (an image goes straight on to Checking), then check that it can be " +
        "built from. A copy from an earlier run goes straight to Verified, or to Failed if it has gone. Only Verified lets the wizard go on.",
        CopyPhase.Waiting,
        (CopyPhase.Waiting, [CopyPhase.Copying, CopyPhase.Verified, CopyPhase.Failed]),
        (CopyPhase.Copying, [CopyPhase.Checking, CopyPhase.Failed, CopyPhase.Cancelled]),
        (CopyPhase.Checking, [CopyPhase.Verified, CopyPhase.Failed, CopyPhase.Cancelled]),
        (CopyPhase.Verified, [CopyPhase.Copying, CopyPhase.Failed]),
        (CopyPhase.Failed, [CopyPhase.Copying, CopyPhase.Verified]),
        (CopyPhase.Cancelled, [CopyPhase.Copying, CopyPhase.Verified, CopyPhase.Failed]));

    public static readonly StateFlow<BuildPhase> Build = new("build",
        "Build Maps, for a card and for a disc: run the engine. Entering the step lands on Done (an earlier build still matches), " +
        "Ready, or Blocked (the copy or the OSM data is missing). A build checks the factory copy first: a damaged one is " +
        "Blocked too, until the card is copied again. Only Done lets the wizard go on.",
        BuildPhase.Ready,
        (BuildPhase.Ready, [BuildPhase.Building, BuildPhase.Done, BuildPhase.Blocked]),
        (BuildPhase.Blocked, [BuildPhase.Ready, BuildPhase.Done]),
        (BuildPhase.Building, [BuildPhase.Done, BuildPhase.Failed, BuildPhase.Cancelled, BuildPhase.Blocked]),
        (BuildPhase.Done, [BuildPhase.Ready, BuildPhase.Building]),
        (BuildPhase.Failed, [BuildPhase.Ready, BuildPhase.Done, BuildPhase.Building]),
        (BuildPhase.Cancelled, [BuildPhase.Ready, BuildPhase.Done, BuildPhase.Building]));

    public static readonly StateFlow<WriteStepPhase> Write = new("write",
        "Write Card: choose a card CardGuard allows, then write, read back and check. The guard runs " +
        "again on a fresh drive list right before Writing.",
        WriteStepPhase.Choosing,
        (WriteStepPhase.Choosing, [WriteStepPhase.Writing]),
        (WriteStepPhase.Writing, [WriteStepPhase.Done, WriteStepPhase.Failed]),
        (WriteStepPhase.Failed, [WriteStepPhase.Choosing]),
        (WriteStepPhase.Done, [WriteStepPhase.Choosing]));

    public static readonly StateFlow<EjectPhase> Eject = new("eject",
        "After a write, on macOS: eject the card from the app. Writing again starts over at None.",
        EjectPhase.None,
        (EjectPhase.None, [EjectPhase.Ready]),
        (EjectPhase.Ready, [EjectPhase.Ejecting, EjectPhase.None]),
        (EjectPhase.Ejecting, [EjectPhase.Ejected, EjectPhase.Failed]),
        (EjectPhase.Failed, [EjectPhase.Ejecting, EjectPhase.None]),
        (EjectPhase.Ejected, [EjectPhase.None]));

    public static readonly StateFlow<SavePhase> Save = new("save",
        "Save Disc: save the new disc's image to a file, or burn it to a blank CD and read the CD back (Comparing). The burner is " +
        "looked at again right before Burning. Opening the page again starts over at Choosing.",
        SavePhase.Choosing,
        (SavePhase.Choosing, [SavePhase.Saving, SavePhase.Burning]),
        (SavePhase.Saving, [SavePhase.Done, SavePhase.Failed]),
        (SavePhase.Burning, [SavePhase.Comparing, SavePhase.Failed]),
        (SavePhase.Comparing, [SavePhase.Done, SavePhase.Failed]),
        (SavePhase.Done, [SavePhase.Choosing]),
        (SavePhase.Failed, [SavePhase.Choosing]));

    public static IReadOnlyList<IStateFlow> All => [Maps, Activity, Copy, CopyDisc, Build, Write, Eject, Save];
}
