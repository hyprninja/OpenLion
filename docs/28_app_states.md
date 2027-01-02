# 28. App states

Generated from [`app/src/OpenLion/ViewModels/Flows.cs`](../app/src/OpenLion/ViewModels/Flows.cs) by
`AppFlowTests`: don't edit it by hand. After changing a flow, run the app tests with `OPENLION_UPDATE_DOCS=1`
to rewrite it; without that, the tests fail while it's out of date.

Each machine below is the table the app runs from. Every move is written to `app.log` as
`state: <machine> <from> -> <to>`, and every step change as `state: wizard <step> -> <step>`, so a log
reads as one timeline. A move a table doesn't list is still made (the app never stops the user over it)
but is logged as `UNDECLARED`, which is a bug to fix here or in the step.

Not machines, on purpose: what a download row shows (nothing yet / latest / newer online / couldn't
check) is worked out from what's on disk and what the last check found, so it can't get out of step; and
the engine's build stages are the ordered `STAGES` list in `openlion/make_card.py`.

## maps

Factory Maps: a factory card or map disc in the drives, or a disc image, which the engine checks first (Checking). One find is chosen by itself. Between a card and a disc the owner chooses. Only Chosen lists the steps that follow and lets the wizard go on. NotUsable keeps the reason an image was refused on the page.

```mermaid
stateDiagram-v2
    [*] --> Looking
    Looking --> Checking
    Looking --> Choosing
    Looking --> Chosen
    Checking --> Looking
    Checking --> Choosing
    Checking --> Chosen
    Checking --> NotUsable
    Choosing --> Looking
    Choosing --> Checking
    Choosing --> Chosen
    Chosen --> Looking
    Chosen --> Checking
    Chosen --> Choosing
    Chosen --> NotUsable
    NotUsable --> Looking
    NotUsable --> Checking
    NotUsable --> Choosing
    NotUsable --> Chosen
```

## activity

The foreground job on a download step (Maps, Speed Limits, House Numbers, Voice): a download, an import, or an immediate problem such as a missing engine. Checking what's online runs alongside it (IsChecking) and is not part of this machine. A stop is not a failure: it shows a neutral notice.

Logged as `osm`, `speed`, `gnaf` and `voice`, one for each step that runs it.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Working
    Idle --> Failed
    Working --> Idle
    Working --> Failed
    Working --> Stopped
    Failed --> Idle
    Failed --> Working
    Stopped --> Idle
    Stopped --> Working
    Stopped --> Failed
```

## copy

Copy Card: copy the factory card and check every file, then check OpenLion can re-create its map tables byte for byte. A copy from an earlier run goes straight to Verified, or to Failed if it can't be used any more. Only Verified lets the wizard go on.

```mermaid
stateDiagram-v2
    [*] --> Waiting
    Waiting --> Copying
    Waiting --> Verified
    Waiting --> Failed
    Copying --> Checking
    Copying --> Failed
    Copying --> Cancelled
    Checking --> Verified
    Checking --> Failed
    Checking --> Cancelled
    Verified --> Copying
    Verified --> Failed
    Failed --> Copying
    Failed --> Verified
    Cancelled --> Copying
    Cancelled --> Verified
    Cancelled --> Failed
```

## copy disc

Copy Disc: read every sector of the factory disc (an image goes straight on to Checking), then check that it can be built from. A copy from an earlier run goes straight to Verified, or to Failed if it has gone. Only Verified lets the wizard go on.

```mermaid
stateDiagram-v2
    [*] --> Waiting
    Waiting --> Copying
    Waiting --> Verified
    Waiting --> Failed
    Copying --> Checking
    Copying --> Failed
    Copying --> Cancelled
    Checking --> Verified
    Checking --> Failed
    Checking --> Cancelled
    Verified --> Copying
    Verified --> Failed
    Failed --> Copying
    Failed --> Verified
    Cancelled --> Copying
    Cancelled --> Verified
    Cancelled --> Failed
```

## build

Build Maps, for a card and for a disc: run the engine. Entering the step lands on Done (an earlier build still matches), Ready, or Blocked (the copy or the OSM data is missing). A build checks the factory copy first: a damaged one is Blocked too, until the card is copied again. Only Done lets the wizard go on.

```mermaid
stateDiagram-v2
    [*] --> Ready
    Ready --> Building
    Ready --> Done
    Ready --> Blocked
    Building --> Done
    Building --> Failed
    Building --> Cancelled
    Building --> Blocked
    Done --> Ready
    Done --> Building
    Failed --> Ready
    Failed --> Building
    Failed --> Done
    Cancelled --> Ready
    Cancelled --> Building
    Cancelled --> Done
    Blocked --> Ready
    Blocked --> Done
```

## write

Write Card: choose a card CardGuard allows, then write, read back and check. The guard runs again on a fresh drive list right before Writing.

```mermaid
stateDiagram-v2
    [*] --> Choosing
    Choosing --> Writing
    Writing --> Done
    Writing --> Failed
    Done --> Choosing
    Failed --> Choosing
```

## eject

After a write, on macOS: eject the card from the app. Writing again starts over at None.

```mermaid
stateDiagram-v2
    [*] --> None
    None --> Ready
    Ready --> None
    Ready --> Ejecting
    Ejecting --> Ejected
    Ejecting --> Failed
    Ejected --> None
    Failed --> None
    Failed --> Ejecting
```

## save

Save Disc: save the new disc's image to a file, or burn it to a blank CD and read the CD back (Comparing). The burner is looked at again right before Burning. Opening the page again starts over at Choosing.

```mermaid
stateDiagram-v2
    [*] --> Choosing
    Choosing --> Saving
    Choosing --> Burning
    Saving --> Done
    Saving --> Failed
    Burning --> Comparing
    Burning --> Failed
    Comparing --> Done
    Comparing --> Failed
    Done --> Choosing
    Failed --> Choosing
```
