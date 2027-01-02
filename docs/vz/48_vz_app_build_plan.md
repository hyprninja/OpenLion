# Build plan: VY/VZ map discs in the OpenLion app

Written 31 December 2026, for a session that starts with none of the background. Part 1 is for the project's owner. The rest is for whoever builds it.

Every claim is marked where it matters: **measured** (run and seen), **inferred** (follows from something measured) or **guess**.

---

## Part 1. The plan in plain language

### What we're building

OpenLion makes new maps for Holden iQ navigation cards today. After this work it also makes new map CDs for VY and VZ Commodores with the Siemens VDO Dayton unit (PC5400, C-IQ), from the owner's own factory map disc.

The owner opens OpenLion, puts in a card or a disc (or picks a disc image), and the app carries on with the right set of steps for what it found. iQ works exactly as it does now.

### What the first release does

| In | Not in the first release |
|---|---|
| Australia, whole country, from OpenStreetMap | New Zealand from OpenStreetMap (shown as planned) |
| House numbers from OpenStreetMap, plus G-NAF if the box is left ticked | Extra speed limits, speed cameras, school zones, level crossings, voices |
| Input from a disc in the drive or an image file | Any disc that isn't a VY/VZ map disc |
| Output to a blank CD, or a saved image | The pink built-up shading redrawn from OpenStreetMap. For now it's the factory's own (docs 29 and 30), so a new estate can sit on countryside grey. Looks only. Not known: how much work it is, or whether the unit accepts a changed layer |

### The steps an owner sees

1. **Welcome**, updated to mention VY/VZ units.
2. **Factory Maps**. Insert an SD card or CD, or pick a disc image. This is the only step in the left-hand list at first.
3. Then the list fills in:
   - iQ card: today's steps, unchanged.
   - VY/VZ disc: **Copy Disc → Maps → House Numbers → Build Maps → Save Disc**.

There are no numbers in the list. A finished step gets a tick.

### The order of work, riskiest first

| Phase | What | You'll know it's done when |
|---|---|---|
| 0 | Join the disc work with the app's current code | One branch has both, and every existing test passes |
| 1 | Try the four things that could sink the plan | Each has a yes or a no, with evidence |
| 2 | Turn the disc builder into something the app can run | One command builds a correct disc from only a factory image and the downloads |
| 3 | Factory Maps and the new left-hand list | An iQ owner sees the same workflow, a VY/VZ disc is recognised |
| 4 | The VY/VZ steps | You can go from factory disc to burned disc without leaving the app |
| 5 | Every factory year | Each genuine disc we have builds and passes the full checks |
| 6 | Try it in cars, then release | An app-built disc has worked in a real unit |

### What waits for a car

- **Settled 31 December: the all-Australia 2004 disc (Fresh Start 11) works** in the PC5400 tester's unit, software 0910. Its small streets in Hobart, Sydney and Perth all sit past the disc's licensing block, so this unit reads our map there. House numbers and a drive with guidance haven't been reported yet.
- **A note at start-up.** Fresh Start 10 and 11 make the unit say "The activation period for one or more products has expired". OK clears it and everything works. The tester says the original disc doesn't show it. Every licensing and start-up block is the original's, and software 9.80 answers licence questions the same for all three discs (measured), so the unit's own clock or memory after the power cut is suspected, not proven.
- **The all-Australia V19 disc** (built 30 December, SHA-256 `1fb1ae42…`) loads in the V19 tester's unit, draws streets the original disc doesn't have, and guided a four-hour drive from suburb to suburb. But no street can be chosen on it: "Road" is greyed out after a town. Fixed in the builder on 2 January (see "Fixes to come back to"); a repaired disc hasn't been in a unit yet. Not reported yet: whether the activation note appears.
- **A disc built by the app itself** has to work in a unit before release. It won't be the same disc as Fresh Start 11, because the road data under it is changing (Phase 0).

Phases 0 to 4 can go ahead without the rest. The state groups in "If a car test fails" aren't needed for the 2004 layout. V12 and V14 also go past the licensing block and haven't been in a unit.

### What it needs

- **A USB CD burner and a few blank CD-Rs.** This Mac has no disc drive (measured), so reading and burning can't be tested without one. A guess at the cost: $40 to $70. Check prices before buying.
- **Someone with a Windows PC and a CD burner**, for the same tests on Windows. The build servers have no disc drive.

### Decisions still open

The new session should ask these before the phase that needs them. My pick comes first.

| # | Question | My pick, and why | Needed by |
|---|---|---|---|
| 1 | Merge the two open pull requests first? | **Settled 31 December:** [route planning](https://github.com/hyprninja/OpenLion/pull/51) is in `main`. [House-number matching](https://github.com/hyprninja/OpenLion/pull/50) was closed, because route planning does the same job | Done |
| 2 | Who tests Windows burning? | **Settled 31 December:** one of the testers. Until that's done, the Windows version only saves the image, and the Burn button comes later | Done |
| 3 | How does OpenLion recognise its own discs? | **Settled 31 December, the owner's idea:** by a place called OpenLion HQ, alone on the Oodnadatta Track (1d). It's also an easter egg | Done |
| 4 | Put the unit's 40-byte public key in the public repo? | **Settled 31 December: yes.** OpenLion needs it to check a disc before anyone burns it. It can only check a signature, not make one | Phase 2 |
| 5 | What happens with a factory version we've never seen? | **Settled 1 January 2027, the owner's decision:** VDO put out a new version about every six months and nobody knows how many there are, so OpenLion uses any disc whose structure it can follow, with a warning. The warning asks the owner to raise an issue on GitHub and offer a copy of the disc, so the next version of OpenLion can know it. Only a disc it can't follow is refused | Done |
| 6 | Wording for New Zealand | **Settled 2 January:** "New Zealand is planned" rather than "is coming", because the only factory disc whose signed country list has New Zealand is V19. Owners of older discs may never get it | Done |
| 7 | Credit on the disc itself? | No. It was going to share a line of hidden text with the mark, and the mark doesn't need one now. No screen on the unit would show it. The credit goes in the app and README | Phase 2 |
| 8 | If the disc build can't fit in 8 GB of memory? | Get it as low as it will go first. If that is still over 8 GB, ask for the measured amount in the app and README, for VY/VZ discs only, and leave iQ at 8 GB. It peaked at 20.3 GB, and since 31 December at 7.8 GB, most of the build at 6 GB or less. That should fit, but nobody has tried it on an 8 GB computer (see "Time and memory") | Phase 1 |
| 9 | How the two testers want to be named in the README | Ask them. The agreed wording is in the project's memory notes, and you see the final text first | Phase 6 |
| 10 | Are V12, V14 and V19 offered before they've fully worked in a car? | **Settled 2 January, the owner's decision:** yes, with no note. The checks on the unit's own software carry them (Phase 5) | Done |

---

## Part 2. Decided already

Don't reopen these. They came from the owner.

- **Factory Maps** replaces "Factory Card". It takes an SD card, a CD, or a CD image. It is the only step in the list until something is recognised.
- **No step numbers**, for iQ as well.
- If a card and a disc are both in, show both and let the owner choose.
- Changing from one kind to the other clears the earlier choices.
- No explanations for discs that obviously don't belong (music CDs, other cars' discs).
- No help on making or burning disc images, in the app or beside the saved image. Anyone doing this knows how.
- Recognise discs OpenLion made, and don't build from them.
- G-NAF house numbers are optional, ticked to begin with.
- Owners always use their own current factory disc. The disc number is never changed, on any disc.
- **Signed data is never changed.** The map is built around it.
- The licensing blocks and files are copied as they are.
- Suburbs and streets: ask before removing any named street.

## Part 3. What must always be true

Agree these with the owner before writing tests. Each needs a test that has been seen to fail.

1. The factory disc and its saved copy are only ever read.
2. Every signed block and file on the new disc is the same as on the factory disc, byte for byte, and the signature check passes on the finished image.
3. The disc's number, `BIBLIOGR`, `DAYTON`, `DAYTON2`, `TPD/` and `CARINET` are the factory disc's own.
4. A build that fails, is stopped, or fails a check leaves no image the app would offer to burn.
5. Burn and Save are only offered for an image that passed every check, and that was built from the factory disc and choices now showing.
6. After a burn, the disc is read back and compared with the image. "Done" only shows if they match.
7. OpenLion never builds from a disc it made, when it can tell.
8. A disc whose layout the builder can't follow stops the workflow before any download. One it can follow is used, with a warning if it isn't a version we know.
9. The steps in the list always belong to the kind of source chosen. Nothing chosen for one kind carries into the other.
10. Nothing done for the VY/VZ disc affects the iQ card.
11. A `state.json` from an earlier OpenLion still loads, and its saved iQ copy and build are still offered.
12. The app never writes to a disc that isn't blank.
13. Errors say what failed and what to do next, and the log and report hold no user name or home folder path.

---

## Part 4. Where things stand

### Known to work

- **Measured, in a car:** Fresh Start 10 (Victoria and Tasmania, 2004 layout, software 0910) loads, draws at every scale to 1,000 km, and planned a 550 km route. Fresh Start 11 (all of Australia, same layout and unit) works too, past the licensing block included.
- **Measured, in emulators:** the whole-country discs for 2004 and V19 pass the checks on software 9.80. Software 9.41 reads all 21,267 blocks past the licensing block correctly. See docs 39, 41 and 43.
- **Measured, 31 December: the signature can be checked in plain Python**, with no firmware except the 40-byte public key. The four genuine discs fit (2004, V12, V14, V19). So do Fresh Start 10, Fresh Start 11, the V19 whole-country disc, and discs 2, 6, A and C. Discs 3, 4, 10 and B and Fresh Starts 4 and 9 don't fit, which matches doc 43. Changing one bit was caught every time. It takes about a second or less for each disc.

### Not known

- What makes the unit show the activation note at start-up (see "What waits for a car").
- Whether a V12 or V14 rebuild works in a unit, and whether streets can be chosen on V19 in the car now (it loads, draws and guides; fixed and checked on software 9.80).
- House-number search, street search and a driven route with guidance on any rebuild.
- Whether macOS lets an ordinary app read a CD drive block by block, and whether burning works from the app on either system.

### Branches

| Branch | At | Holds |
|---|---|---|
| `vz-app` | | This work: `vz-map-disc` with `main` merged in |
| `main` | `c30e7a7` | OpenLion 2.0.0 and route planning (PR 51), not released yet |
| `vz-map-disc` | `242f1e2` | The disc builder before the join |

The iQ reports are in `docs/`, the disc's in `docs/vz/`. Both have a 29 and a 30.

### Code the plan touches

**Engine, disc side** (`openlion/`): `carin.py` (reads images and blocks), `carin_build.py` (1,505 lines, the build and its `main`), `carin_country.py` (signed blocks), `carin_iso.py`, `carin_kept.py`, `carin_layout.py` (differences between years), `carin_net.py`, `carin_lines.py`, `carin_turns.py`, `carin_connect.py`, `carin_search.py`, `carin_poi.py`, `carin_numbers.py`, `carin_tile.py`, `carin_write.py`, `carin_codec_e.py`. Standard library only.

**Engine, iQ side, to copy the pattern from:** `make_card.py` (stages, `--json`, result), `compat.py` (`--json` check), `pipeline.py` (cached map reads, `READS`), `memory.py`.

**App, shared logic** (`app/src/OpenLion.Core`): `Engine/EngineRunner.cs`, `Engine/MapBuild.cs`, `Engine/CompatCheck.cs`, `AppState.cs`, `Drives/DriveService.cs` (Windows), `Mac/DriveService.cs`, `Drives/FactoryCards.cs`, `Cards/CardCopier.cs`, `Reports/ErrorReport.cs`.

**App, steps** (`app/src/OpenLion/ViewModels`, used by both windows): `MainViewModel.cs` (the list of steps), `Steps.cs`, `FactoryMapsStep.cs`, `Flows.cs` (every state machine), `DrivePoller.cs`, `CopyCardStep.cs`, `GetOsmStep.cs`, `HouseNumbersStep.cs`, `BuildMapsStep.cs`, `WriteCardStep.cs`.

**Windows:** `app/src/OpenLion/MainWindow.xaml` (Windows), `app/src/OpenLion.Mac/MainWindow.axaml` (Mac).

**Tests:** `tests/test_carin*.py`, `app/tests/OpenLion.Core.Tests`, `app/tests/OpenLion.Windows.Tests` (a picture of every page).

### Tools outside the repo

They stay outside because they need VDO's firmware or genuine discs. Paths are relative to the folder that holds the app's checkout.

| What | Where |
|---|---|
| Genuine 2004 image | `Test discs/1-control-factory.iso` |
| Genuine V12, V14, V19 images | `Research/vdo_maps/iso/` |
| Test discs, and what each one did | `Test discs/`, `DISC RESULTS.txt` |
| Raw image converter to move into the engine | `Research/vdo_maps/tools/unraw.py` |
| Plain-Python signature check to move into the engine | `Research/vz_firmware/mine/puresig.py`, `sig160.py` |
| Build from a frozen copy of the code | `Research/vz_features/build_year.sh` (Fresh Start 11's code is `src/first1`) |
| Full emulator checks, software 9.80 | `Research/vz_firmware/mine/all98.sh`, `mine/whole.sh ISO NAME GENUINE CITIES`, then `mine/verdict.py NAME` |
| Map reads on software 9.41 | `Research/vz_firmware/mine/all941.py` |

In-repo checks: `openlion/carin_check.py ISO`, `tools/carin_envelope.py GENUINE ISO`, `tools/carin_research/check_rules.py`.

The emulator scripts run with `venv/bin/python` from `Research/vz_firmware`.

### Time and memory

The README promises that OpenLion works with 8 GB of memory. **The disc builder probably does now, but nobody has tried it on an 8 GB computer.** Whole country, measured on 31 December on a 12-core Mac with 24 GB. Memory is the `peak memory footprint`, which counts what macOS compressed or moved to disk:

| Disc | Before | After, Python 3.9 | After, the app's Python 3.12 |
|---|---|---|---|
| V19 | 20.3 GB, 33 min | 7.1 GB, 28 min | 7.8 GB, 19 min |
| 2004 | 19.5 GB, 31 to 43 min (another build was running) | 6.8 GB, 27 min (a few savings short of the final code) | 5.8 GB, 19 min |

These don't include reading OpenStreetMap and G-NAF, which the iQ pipeline does in about 3.6 GB on an 8 GB computer (README).

On V19 everything but the last few seconds stays at 6.1 GB or less. At the end about 2.7 GB is memory Python is done with and hasn't handed back, while the finished disc is copied. Running the build up to there in a process of its own, as the iQ stages do, would hand it back. Not done: it's the next thing to try if an 8 GB computer struggles.

What saved the most: road lines packed instead of a Python object per point (`carin_lines.py`), sets of tiles never held twice (banned turns tie tiles to each other, so a discarded set stayed until `let_go`), house numbers matched a sixteenth of the street names at a time, and places looking only at roads near them.

**The discs are the same byte for byte** on Python 3.9, both the 2004 disc (Fresh Start 11) and V19 (the V19 tester's). Any later change that should only save memory can be checked the same way.

**Python 3.12 gives a slightly different disc from 3.9, and did before this work too** (measured on Melbourne with the older code). Python 3.12 adds up decimals more exactly. On both discs 10 blocks differ: eight roads whose house numbers have no clear direction, and two places as near to one road as to another. Every test disc so far was built with 3.9, and the app runs 3.12. Compare discs built with the same version.

---

## Part 5. The phases

Work on a new branch, `vz-app`, cut from `vz-map-disc`. Keep it off `main` until Phase 6, so an iQ release can go out at any time without half-finished disc screens.

Each phase ends with: all tests pass, a fresh reviewer has checked the change against Part 3, and the owner has been told in plain language what changed.

### Phase 0. Join the two lines of work

1. Fetch. Read what's new on `main`, `route-planning` and `vz-map-disc`.
2. Get the owner's answer to decision 1. Merge `main` (with PR 50 and 51 in it, or `route-planning` directly) into `vz-app`.
3. Move the VY/VZ docs to `docs/vz/`, keeping their numbers, so "doc 43" still finds the right one. Update links to them.
4. Run every test: Python, .NET, formatting. Record any that failed before you started.

**Check:** the same iQ tests pass as on `main`, and all disc tests pass.

**Done 31 December** (measured on the Mac). Before the join every test passed on both sides, and `vz-map-disc` failed only the formatting check, which `main` had already fixed. After it: 794 engine tests, 257 app tests and the formatting check pass. Outside the disc files, nothing differs from `main`.

16 disc tests broke in the join and none was changed to pass. The address matcher returns its results by street name now, and `way_ok` lets named public driveways through for the iQ card. With the road data the discs have used so far (`roads2`) driveways stay off the disc. With the new data they wouldn't: see 1b.

### Phase 1. Four trials

Small throwaway scripts, not app code. Write up each result in a doc.

**1a. Discs in and out, on a real drive.** The biggest unknown. Waiting for a drive: on 31 December the owner chose not to buy a burner for the Mac yet. Saving a disc image doesn't need one and can go ahead.

| Question | Mac | Windows |
|---|---|---|
| Is a disc noticed when it goes in? | A mounted image appears as `/Volumes/NAV_DB`, type `cd9660`, and its map file reads the same as in the image (measured with an image, not a real disc) | `MapDiscs` looks for `DriveType.CDRom`, apart from `DriveService`, so that no step that writes a card ever sees a disc. Not tried on Windows |
| Does a scratched or slow disc hold up the list of cards? | Cards and discs are read in the same look, so it could. Not tried | Same |
| Can the app copy it block by block without an administrator password? | Try reading `/dev/rdiskN`. If refused, try `/usr/libexec/authopen`, which asks the owner | Try opening `\\.\D:` for reading |
| Can it burn an image? | Try `hdiutil burn` and `drutil burn` | Try IMAPI2, then `isoburn.exe` |
| Can it read the burned disc back and compare? | Same method as the copy | Same method as the copy |
| Can it tell a blank disc from a used one? | `drutil status` | IMAPI2 |

Watch for two traps. The 2004 image has 47,110 sectors but its label says 46,960, so copy to the end of the disc's data and don't trust the label. And some drives add unreadable sectors at the end of a disc burned track-at-once.

*If block-by-block copying is refused on the Mac:* every file is still readable from the mounted disc, but not where each sits on it. The fallback is then to ask for an image file.

*If burning fails from the app:* save the image and hand it to the system's own burner.

**1b. New road data.** Done 31 December. The builder now reads the app's own cached reads, `roads6` and `pois3`, and takes ferries, banned turns and car park lanes from them. `extract_ferries.py`, `extract_lanes.py` and `extract_restrictions.py` are gone. Airports still have their own script, because the app has no read of them.

`roads6` is `roads5` plus `spare_lanes`, the ids of the driveways and car park lanes, so the builder can tell them from streets. The iQ card doesn't use it: the roads, banned turns and exits are the same as in `roads5` (measured). Since 2 January 2027 it's `roads7`, which also keeps the limits of roads that have a different one each way.

*Named driveways* (owner's decision, 31 December): a driveway with a street's name is a street and goes on the disc. Any other stays off, unless it's the only way to a street, and then it has no name. Many real streets in villages and caravan parks are mapped as driveways. Of 5,196 named ones, 3,991 go in (Third Avenue, Quarter Circuit) and 1,205 don't: Hotel Car Park, Bogong Access, one Turning Lane, and about 230 house addresses such as 103 Marginata Road. `is_street_name` in `carin_build.py` decides, with the street words of the iQ card's search. (Since 2 January 34 fewer go in: see "Fixes to come back to".)

*Only `highway=service` can be a driveway.* Some ordinary streets carry a stray `service=driveway`. The first build took their names off 325 pieces of road, and comparing the two networks road by road showed it.

The whole country was built on the 2004 disc from the old and the new data, with the same Python and the same OSM extract, and compared (measured). These discs have no driveways yet. The one from the old data stands for Fresh Start 11: same code family, built on Python 3.12.

| | Old data | New data | Why |
|---|---|---|---|
| Street level, roads | 2,003,668 | 2,004,919 | Lanes that join streets up. Roads are also cut in other places, where lanes used to meet them |
| Levels 3, 2, 1, roads | 134,834, 131,729, 49,064 | 134,985, 131,873, 49,203 | Freeway service centres and airport ramps that a car park lane now joins up |
| Streets nothing leads to | 7,052 | 5,129 | About 1,250 are joined up and 1,140, nearly all unnamed, are left out. The 449 new ones are on Hamilton Island and Groote Eylandt: see ferries |
| Street and suburb pairs | 802,083 | 802,095 | 35 gained, 10 lost. A piece that crosses a suburb's edge now counts under the neighbour. The only name lost is Gardeners Link Trail, a track |
| Suburbs and towns | 15,208 | 15,208 | |
| Ferries | 63 | 60 | Hamilton Island's cargo boat, the 96-hour Darwin to Groote Eylandt barge, and a second line for Cleveland to North Stradbroke. That crossing is still there |
| Banned turns | 52,097 | 51,943 | The 154 are about unnamed lanes that aren't on the disc any more |
| House numbers matched | 10,172,140 | 10,172,142 | |
| Place icons | 119,853 | 119,895 | Airports only: 46 gained, among them the terminals at Brisbane, Cairns and Perth. Kyneton is lost, because its icon now sits over 150 m from a road |
| Memory, time | 5.8 GB, 19 min | 5.9 GB, 20 min | |

43 trips in the PC5400's own planner (software 9.80), Melbourne to Mildura and to Phillip Island both ways among them: the same distances to within 10 m and times to within half a minute. Trips on Hamilton Island and Groote Eylandt still work. Airlie Beach to Hamilton Island, which used to take the cargo boat, now gives no route.

The full check on software 9.80 (measured): 32 of 32 named trips planned, 22 followed road by road (7,743 roads, none wrong), 166 of 168 random trips, 1,311 of 1,311 house numbers and all 79,281 names typed. The two random trips that ran out of time are the same two as on the earlier 2004 disc. `carin_check` finds no problems, `check_rules` and `carin_envelope` give the same results as for the old data, and everything the signature covers is unchanged.

*With the street-named driveways added* (measured, same comparison again): 2,011,306 roads on the street level, 804,784 street and suburb pairs, 811 street names the disc didn't have, about 6,600 more house numbers and 70 more place icons. No name is lost. 56 of the new pieces can't be reached, and 400 m of one side of Chevallum Road in Queensland leaves level 1, where trips take the same roads as before. Of 27 trips to a sample of the new streets, 26 end within 10 m; without them on the disc it was 5. A 28th, to Mann Road near Margaret River, gets no route on either disc. One church in inner Melbourne loses its icon, probably with an unnamed lane in the one square that is full (inferred). It peaked at 5.5 GB and took 18 minutes.

The full check again: 32 of 32 named trips, 22 followed (7,745 roads, none wrong), 176 of 179 random trips, 1,380 of 1,380 house numbers, all 79,344 names, no structure problems, the same rules and sizes as before. The three random trips that ran out of time are the two above and one that starts in Port Phillip Bay, which the factory disc can't plan either.

**The new disc hasn't been in a car.**

**1c. Memory.** Done on 31 December but for a try on an 8 GB computer, or on this Mac held to 8 GB. See "Time and memory" above.

**1d. The mark on our own discs** (decision 3). Every disc gets one more place: *OpenLion HQ*, a sight 40 m off the Oodnadatta Track between Marla and Oodnadatta (27.3178 S, 135.0891 E), 17 km from the next road and 33 km from the next place. The track is a main road, so a disc of any state has it. `carin_poi.is_ours` looks for the name among the disc's places, in under a second. None of the four genuine discs has it (measured). `carin_build` refuses a disc that has it, and says so in the log if a disc it made doesn't, for example after the track has moved in OSM.

It replaces a line of text in the disc label, so the label stays the factory's own. Discs built before 31 December, Fresh Start 11 among them, don't have the mark.

Built whole for 2004 and V19, on the new road data (measured):

| | 2004 | V19 |
|---|---|---|
| Against the disc without the mark | one icon more, no other street, place or icon differs | not compared: the last V19 was from the old road data |
| Memory, time | 6.5 GB, 20 min | 8.0 GB, 26 min |
| Software 9.80 at the spot | one sight | one sight |
| Its route from Adelaide, and on to Melbourne | 1,090 km, 1,819 km | 1,090 km, 1,818 km |
| Named trips, trips followed | 32 of 32; 22, none wrong | 32 of 32; 22, none wrong |
| Random trips | 162 of 165 | 183 of 186 |
| House numbers | 1,305 of 1,305 | 1,191 of 1,192 |
| Names typed | 69,948, all right | 88,920, all right |

The three random trips that run out of time are the same on both, and are the three under 1b. The house number is 14 Rise Rankin, Mackenzie, one of VDO's own New Zealand streets: their V19 doesn't find it either. `carin_check` finds nothing on 2004 and 3,782 `trie_leaf_target_bad` on V19, the leftovers doc 44 explains (3,818 on the earlier build). `check_rules` can't read V19's packed street tiles, VDO's own included, so V19 doesn't have that check. A disc of Victoria and Tasmania alone has the mark too, and the builder refused it as a base.

**Neither disc has been in a car.**

**Check:** a yes or no for each, and the owner has agreed any change of plan.

### Phase 2. The engine

The owner's limits for this phase (31 December): it's about the disc side only, and **the map is locked**. Any fix to the map that turns up is noted under "Fixes to come back to" and not made.

The app talks to the engine in commands that print one JSON object per line. Follow `make_card.py` and `compat.py`.

**New or changed**

| File | Job |
|---|---|
| `carin_image.py` | Open an image of any kind: ISO, BIN/CUE, IMG/CCD. Raw 2,352-byte sectors are converted to plain ones, with sync, address and mode checked. From `unraw.py` |
| `carin_signature.py` | Check a disc's signature. From `puresig.py` and `sig160.py` |
| `carin_disc.py` | `check IMAGE --json`: what it is, which version and number, whether OpenLion made it, whether the builder can follow it, and a warning if we don't know it |
| `make_disc.py` | `make_disc PBF FACTORY.iso WORK OUT.iso --json [--addresses GNAF]`: the whole build, with stages and a result |
| `carin_build.py` | Loses its command line and globals. Gains stage reports |
| `carin_airports.py` | Airports and their terminals, from the OpenStreetMap download |

**Fix first: a gap in the builder's own check** (found 31 December, measured). `carin_country.signed_blocks` looks up the address of the edition block in the root (table 0x07) at 0x30. It is in the superblock (table 0x12) at 0x30. On the 2004 and V12 discs the check therefore misses that block, and on V14 and V19 it guards an unrelated one. Every disc sent out so far keeps the block, because their signatures fit. Start with a test that changes the block and expects a refusal. Correct doc 43 too, and the test fixture in `test_carin_country.py`, which has the address in the wrong place as well. Show the owner that change to the test.

**How a build runs**

1. Check what's needed is there and the disk has room (about 5.5 GB). Check the factory image: stop on a disc the builder can't follow, our own disc, or a damaged copy.
2. Read OpenStreetMap and G-NAF with the iQ build's own readers, or use what an earlier build read.
3. Make the map in a process of its own, so its memory is handed back.
4. Put the disc together and check it: the signature, everything it covers, the lists in the country record, every other file, New Zealand on V19, and `carin_check`.
5. Write it as `….partial`, read it back, and give it its name. Nothing else ever has that name.

`carin_envelope` isn't one of the checks. Each of our V19 discs has four block sizes over the genuine disc's, and the V19 tester's does too, so it can't be a pass or fail.

**What the app gets:** the whole country. On 2004, V12 and V14 the streets don't all fit before the licensing block. Those nearest Melbourne go before it and the rest past it, as on Fresh Start 11, which worked in a car. V19 has room for everything. `--states VIC,TAS` still makes a smaller disc, in case blocks past the licence are a problem on some units.

**Tests:** each image kind, a cut-short image, a scrambled sector, a missing `carindb`, a disc with one signed byte changed, an unknown layout, our own disc, stopping halfway, a full disk, the same build twice giving the same bytes, Unicode in folder names. Use made-up discs from factories in the tests, as `test_carin.py` does. No VDO data goes in the repo.

**Done 31 December.** `make_disc` builds a disc from the raw downloads and a factory image (measured, on the app's Python 3.12, two builds at a time):

| | 2004 | V19 |
|---|---|---|
| Against a disc built from the same data by the code from before Phase 2 | the same, byte for byte | the same, byte for byte |
| Time, with the downloads already read | 20 min | 22 min |
| Reading the downloads | 4 to 5 min | |
| Peak memory of all its processes together | 6.1 GB | 6.0 GB |

The memory is what `ps` counts, which leaves out what macOS has compressed. The figures under "Time and memory" count that too, so the two can't be compared exactly. Nobody has tried it on an 8 GB computer.

Full check on software 9.80, 2004 disc: 32 of 32 named trips, 22 followed (7,745 roads, none wrong), 177 of 180 random trips, 1,342 of 1,342 house numbers, all 81,657 names typed. The three trips that run out of time, the rules and the sizes are as on the disc before. Neither disc has been in a car. V12 and V14 weren't built whole (Phase 5).

*Stopping it halfway* leaves no disc, no temporary file and no process running. 48 rules broken on purpose, each caught by a test.

*Versions we haven't seen* (the owner's decision, 1 January 2027). At first a disc had to be, bit for bit, one of the four we have. Now that only decides whether there's a warning. Any other disc is used if:

- it isn't ours: no OpenLion HQ, and not one of the seven discs from before the mark whose signatures fit, which are known by fingerprint;
- VDO's signature fits;
- every kind of record it lists has a size the builder is written for. Each disc lists them. V14 and V19 are five years apart and list exactly the same, so the versions between them should too (inferred). A version between 2004 and V14 can have some old sizes and some new;
- its country record has Australia, and its place index and lists lead where that record says;
- the root lists every kind of place the builder uses, or its stand-in, and each map grid has the number of blocks the builder would make;
- the part a build replaces holds only kinds of block the builder makes. A kind it doesn't know would vanish from the new disc without a word;
- `carin_check` finds ten faults or fewer in its map (VDO's own have one at most), and none in the blocks a new map keeps, because the finished disc isn't allowed any;
- every packed block unpacks, and on a map that isn't packed as a whole, no block has a blank sector where VDO's have none. From 2005 on, every disc we have is packed as a whole, with a checksum for each piece.

Scratches are looked for first, so a damaged copy isn't taken for a new version. If a disc has a number we know and still can't be followed, it's a damaged copy too.

With the four known discs made unknown, all four pass with the warning (measured). None of our own test discs passes. Of 37 copies of the 2004 disc with one blank sector, 35 are refused. With random bytes in a sector it's 15 of 37, but copying software leaves blanks. What gets through has the warning, which also says to clean a marked disc and copy it again.

A version we haven't seen is laid out Melbourne first, as the 2004 disc is, because nobody knows whether everything fits before the licensing block.

*Tried in full:* V12, V14 and V19 built as if we had never seen them, Melbourne first, each with the warning. About 24 minutes each, two at a time, 6.2 GB at most. `carin_check` finds nothing wrong in any. On software 9.80:

| | V19 | V14 | V12 |
|---|---|---|---|
| Named trips planned | 32 of 32 | 32 of 32 | not run |
| Trips followed (7,788 roads) | 22, none wrong | 22, none wrong | not run |
| Random city trips | 152 of 155 | 74 of 75 | not run |
| House numbers | 2,181 of 2,183 | 3,044 of 3,044 | 2,257 of 2,257 |
| Names typed in, without choosing a town first | 88,920, all right | 82,464, all right | not run |
| **Towns where a street can be chosen** | **none of 1,904 tried in Australia** (one in eight) | **none of 1,903 tried** (one in eight) | not affected |

The random trips that weren't planned ran out of time, not off the road. VDO's own V19 misses house numbers the same way, 3 of 1,135: a number at one end of a stretch whose two ends mix odd and even. The other years never did. None of these three discs has been in a car, though an earlier V19 build has.

The tests typed street names without handing over the town, as a driver does, so they missed that no street comes up on V14 and V19. That was fixed on 2 January, and all four discs were built again. See Phase 5 for how they came out.

*What can still stop a build late:* the country record wants more first letters in a nationwide list than we have places for. The build then says to report it.

**For Phase 3:** show the warning on Factory Maps, with the address as a link. The owner can go on.

*What the independent reviews found.* The first: every V19 build would have failed at its last step, because the finished disc was read in the 2004 disc's map area. The second: `carin_build` had lost the import of its search module, so every build failed halfway. The tests used stand-ins for exactly those parts. Both are fixed and have a test now. The third found nothing that touches a disc, only that a full disk or a fault of ours was blamed on a good download. The fourth and fifth, on versions we haven't seen: some scratched copies were called a new version, one kind of fault was only found after the whole build, and a map with blocks, grids or kinds of place the builder doesn't know would have been taken. All fixed, each with a test. The sixth found nothing. **Before any long build, do a short real one:** `--states TAS` on the 2004 image takes 7 minutes and goes through every step.

*Reads kept from an earlier build:* the first reference discs listed 62 airports twice, because they were made from a read of 31 December's early code. `make_disc` reads for itself and was right.

**For Phase 4:** give the disc build a work folder of its own. If it shared the iQ card's, each would throw away the other's reads whenever the countries or downloads differ.

**Check:** `make_disc` on the 2004 image gives a disc that passes the in-repo and emulator checks. Building twice gives the same file. Killing it halfway leaves no output.

#### Fixes to come back to

Found in Phase 2, when the map was locked. The owner asked for all that can be fixed on 2 January, before the trial discs.

| What | What was done |
|---|---|
| Driveways with names like "School Access Road" were on the disc as streets | 34 driveways with 29 names come off (`is_street_name` in `carin_build.py`), unless one is the only way to a street. The "41 names" first noted here came from a loose word search: it also counted Coventry Crescent, which is a street, and 11 names such as Princes Highway Service Road. Those stay |
| A ban mapped twice, all day and with hours (20361069) | Counts as part time now, so the turn is allowed (`turn_bans.py`) |
| A ban that's lifted for everyone at some hours (`except:conditional`, 17811815) | The same |
| Two bans that give their hours only in a mapper's note | Still banned all day. They can only be fixed in OpenStreetMap |

Measured on the 26 December map: of 57,926 turn bans in Australia only those two change. The iQ card reads turn bans with the same code, so it allows those two turns as well.

### Phase 3. Factory Maps and the left-hand list

Do this in two commits, so the first can be proven to change nothing for iQ.

**3a. A list that can change.** `MainViewModel` has a fixed array and jumps by position (`SkipCopyRequested`). Make it hold the opening steps plus the steps of one *workflow*, chosen by Factory Maps. Two concrete workflows, no plug-in system. Take out `Number`, and change `Marker` to a tick or nothing. `Progress`, which a screen reader speaks, becomes "Copy Card, done". Keep the "What to Include" and "Your New Card" headings, dropping "Your Factory Card".

**3b. Factory Maps.** Shows what's in the drives and has a "Choose a Disc Image…" button. Each find shows its name, year and a tick if it's chosen.

| Found | What happens |
|---|---|
| iQ card | As now |
| VY/VZ map disc or image | The disc's steps appear |
| Card and disc together | Both listed, neither chosen |
| A card or disc OpenLion made | A note says so, and it can't be chosen |
| A map disc of a version we haven't seen | The disc's steps appear, with `carin_disc`'s warning (decision 5) |
| A map disc the builder can't follow | Says OpenLion can't use this version yet, and offers a report |
| A chosen image that isn't a map disc | One line: "This isn't a VY/VZ map disc." |
| Any other disc in the drive | Nothing |
| A copy from an earlier run | "Use This Copy", for each kind |

Recognise a disc by its label (`NAV_DB`, set `CARIN`) and a `carindb` file, then let `carin_disc check` decide.

**Saved state** (`AppState.cs`): add new optional entries for the disc's copy and the disc's build. Don't change the iQ ones. Discs have no useful serial number, so a disc is known by its number and the SHA-256 of its image. Copies go in a new `discs/` folder beside `cards/`.

**Check:** the pictures of every iQ page differ only in the list and the Factory Maps page. An iQ run on the previous version's `state.json` still offers its saved copy and build.

**Done 2 January 2027**, but for what's listed under "Left for Phase 4". Drawn on the Mac before and after, every iQ page is the same to the pixel right of the list, apart from Factory Maps (measured). `AppState.cs` hasn't changed, so an old `state.json` loads as before.

How it came out, where the plan left it open:

- *A disc in a drive* is known by its `carindb` and the number in its `BIBLIOGR`, not its label. Its year is the date of `carindb`. All four genuine discs give the right year that way. A mounted image of a genuine disc shows up in under a second (measured). No real disc drive has been tried, on either system.
- *Another car's CARiN disc* has the same files, so it would be listed too. The check after the copy refuses it. Hiding it would take a guess at how VDO named the Australian versions we haven't seen.
- *An image* is checked at once, in under a second for a disc we know and about four seconds for the one tried as unseen. *A disc in a drive* has to be read whole first, which takes minutes, so what the check says about it, the warning and "OpenLion made this disc" included, comes on Copy Disc.
- *Card and disc together:* a card that was only chosen because it was alone is let go when a disc goes in. One the owner clicked stays chosen. An image the owner picks is chosen whatever else is there.
- *Changing kind* starts afresh once the owner goes on with the other kind. Until then both kinds' steps are kept, so pulling a card out and putting it back loses nothing.
- *The report and the log* leave out every file name and keep the check's reason, because people name files after themselves.
- *An image refused on a second check* (the file changed after it was chosen) is no longer chosen.
- *The list is only made again when something in it changed.* The page looks every 2 s, and making it again each time took the keyboard out of it.
- *The reason an image was refused* stays until the owner chooses something, tries another image or leaves the page. A card chosen for them doesn't take it away.
- *The page scrolls as a whole.* In a small window the list of cards and discs used to be squeezed away to nothing.

**Left for Phase 4**, with the step that makes the copy: "Use This Copy" for a disc, and the entries in `state.json` for the disc's copy and build. Nothing makes either yet, so they couldn't be tried. Until then the disc's steps are only listed (`PlannedStep`), Next is off, and the page says they aren't built yet. **The app can't be released like that.**

### Phase 4. The VY/VZ steps

| Step | What it does | Reuse |
|---|---|---|
| **Copy Disc** | Copies the disc, or converts the image, to a plain ISO in OpenLion's folder. Then checks the signature and that every block reads. A scratched disc says so and suggests cleaning it | Pattern from `CopyCardStep` |
| **Maps** | Australia, download or use the saved one. "New Zealand is planned" | `GetOsmStep`, told which countries to offer |
| **House Numbers** | G-NAF, ticked | `HouseNumbersStep` |
| **Build Maps** | Progress, time left, Stop, then what's on the disc | `BuildMapsStep`'s pattern and `BuildPhase` |
| **Save Disc** | "Burn to CD" and "Save Disc Image…". Shows how many MB are needed. After a burn, reads it back | New |

The last page has to tell the owner two things, because otherwise a good disc looks broken:

- **Cut the unit's power for about a minute between discs.** The unit keeps blocks from the last disc when the disc number is the same, and ours always is (doc 43).
- Keep the factory disc. The next update is built from it.

Use a slow burn speed the blank is rated for. That's what the discs that worked were burned with.

**Two computers.** The owner expects people to build on a fast new computer with no disc drive, then burn on an old one. So saving the image is a main route, not a fallback:

- With no burner connected, "Save Disc Image…" is the main button, and nothing suggests a burner is needed.
- The whole workflow has to work on a computer that never has a disc drive: factory disc image in, new disc image out.
- The old computer may be too old to run OpenLion, so the image has to burn with ordinary software. It's a plain ISO, as the test discs that worked were.
- OpenLion can't read that disc back.
- "Done" after saving means the image is saved and checked. It doesn't claim a disc was made.
- The step is called "Save Disc" (the owner, 2 January). It was "Burn Disc" while planning.

**Check:** go through it as an owner would, with a disc and with an image, on both systems. Do it once on a computer with no disc drive, and burn the saved image on another one. Then go wrong on purpose: pull the disc out while copying, stop the build, fill the disk, put in a used CD, put in a DVD, unplug the burner, go Back and change from disc to card.

**Built 2 January 2027**, in both windows. *Not tried:* a real disc drive, a real burner, and the Windows app, which is only compiled here. **The app can't be released until Burn to CD has been tried on a real burner.** The owner chose to write it now, without one.

*Gone through in the real Mac window with the real engine* (measured; only Tasmania with all its streets, to save time):

| | 2004, mounted as a disc | V19, from an image, in the smallest window |
|---|---|---|
| Copy | the same as the factory image, byte for byte | the same |
| Build | 13 to 15 min, 96 MB, passed its checks | 15 min, 305 MB, passed its checks |
| Saved image | the same as the build | the same |
| Saving over the factory image | refused, untouched | refused, untouched |

*Gone wrong on purpose*, with the 2004 disc: the build stopped after 25 seconds (no image, no engine left running); the disc taken out halfway through the copy (says so; reads were made to fail as a drive's would, because macOS won't let go of an image that's being read); the copy stopped; the disk full while copying and while saving (says so, leaves nothing); the app opened again (copy and build offered again); house numbers turned off and on again (the build is only offered with them on). Used CDs, DVDs and an unplugged burner have only been tried with a made-up burner, in the tests.

About 95 rules broken on purpose, each caught by a test but one, which only Windows can show. Two independent reviews found no harm to a factory disc. What they did find is fixed.

How it came out, where the plan left it open:

- *Copies* are kept in `discs/` in OpenLion's folder, named by the disc's number and the start of its fingerprint, so two cars' discs don't replace each other. A copy has a temporary name until it has passed the check. What a crash leaves is cleared by the next copy.
- *Scratches:* the drive is asked for a big piece at a time, then sector by sector where that fails, three times each. Stop works at once even if the drive doesn't answer; the file goes when it does.
- *"Use This Copy"* means that copy, whatever disc is in the drive.
- *The disc build has its own folder,* `disc-build/`. Someone who makes a card and a disc therefore reads the OpenStreetMap file twice.
- *The old image is deleted when a new build starts,* so it can't be taken for the new one.
- *An earlier build is offered again* only if it came from the same factory disc, the same downloads and the same version of OpenLion. "The same downloads" means the same files, by when they were added: Geofabrik's newest file always has the same name. iQ builds went by the name alone, and now do this too. An iQ build saved by an earlier version is still offered.
- *Saving* writes beside the chosen file under a temporary name, reads it back, and only then gives it the name. It won't replace the factory disc's image, known by its place or by its content, nor any file that isn't an `.iso`. Stop works, and so does closing the window: neither leaves half a file.
- *Burning on the Mac* uses `drutil` to look and `hdiutil` to burn, at 8x, with everything off that would change the image to suit a Mac. It only burns to a blank CD, looked at again right before. With two burners connected it asks for one to be unplugged, because there's no telling which one macOS would use. Stop works, the burn is ended after an hour, and the page says whether the CD is spoiled. Closing the window during a burn warns about that first.
- *The burned disc* is the one that wasn't there before the burn, because the factory disc in another drive gives the same number. If the factory disc turns up instead, it's recognised by its content, and the wait for the new one goes on.
- *"Done" after saving* means every byte was written out to the disk and read back the same. The reading can come from the computer's memory instead of the disk, so a failing USB stick isn't always caught. (For a card, OpenLion reads from the card itself.)
- *Logs and reports* leave out the names and folders of the owner's own files, also where the engine's error names them.
- *Windows* has no burn button, and its page doesn't mention one.

### Phase 5. Every factory year

For each of 2004, V12, V14 and V19: build the whole country with `make_disc`, run the in-repo checks, then the full emulator checks on software 9.80. For 2004, also run the 9.41 map reads. (V14 was to have them too, but 9.41 can't read any disc from V12 on, VDO's own included. See below the table.)

The V12 and V14 images made earlier are out of date. None of their signatures fit (measured), because they were built before we knew what is signed. Nor does the V19 image in the folder "Newer layouts - not for his unit yet": the good one is in the V19 tester's own folder. None of them is worth sending to anyone.

**Which years the app offers, settled 2 January by the owner:** all four, and V12, V14 and V19 without a note about what has been tried in a car. Only a version we've never seen gets the warning (decision 5). So far 2004 works in a unit. V19 loads, draws and guides in one, but the disc tried there had no streets to choose; the fixed one hasn't been in a unit yet. V12 and V14 haven't been in a unit at all.

**Check:** a table in the docs with each year, each check and its result.

**The whole country on all four, 2 January 2027** (measured, on the build with streets that can be chosen; none of these has been in a car):

| | 2004 | V12 | V14 | V19 |
|---|---|---|---|---|
| Build time, peak memory | 28 min, 5.2 GB | 23 min, 5.3 GB | 24 min, 5.6 GB | 24 min, 6.0 GB |
| Size | 159 MB | 157 MB | 180 MB | 305 MB |
| `carin_check` | as before | as before | nothing wrong, 73,655 blocks | nothing wrong, 72,488 blocks |
| Named trips planned | as before | 32 of 32 | 32 of 32 | 32 of 32 |
| Trips followed (about 7,800 roads each) | as before | 22, none wrong | 22, none wrong | 22, none wrong |
| Random city trips | as before | 151 of 153 | 89 of 91 | 155 of 157 |
| House numbers | as before | 1,079 of 1,079 | 1,339 of 1,339 | 1,098 of 1,098 |
| Names typed in | as before | 69,810, all right | 84,159, all right | 87,495, all right |
| **Towns where a street can be chosen** | **all 15,207** | **all 15,216** | **all 15,222** | **all 18,445** |
| Map blocks read by software 9.41 | all 59,385, all right | can't read this layout | can't read this layout | can't read this layout |

"As before": the disc is the same byte for byte as the one checked in Phase 2, so the fix didn't touch it. The towns were run on each disc's own setting: V14 and V19 offer only the streets of the chosen town, 2004 and V12 offer any street, and so do VDO's own 2004 and V12.

- **Random trips that weren't planned** ran out of time. V12's two start in the water, in Botany Bay and the Derwent, over 2 km from any road. VDO's own V12 runs out of time on the Derwent one too, but plans the Botany Bay one in 470 seconds; ours hadn't in 1,500. From 11 places on land around both, ours planned every trip.
- **Software 9.41** is from 2003. It reads the 2004 disc whole, 21,363 blocks of it past the licensing block. (The first block "differs" for a known reason, as on VDO's own disc; see doc 39.) It can't read V12, V14 or V19, VDO's own included: those need software release 11, and it's a release 10. So whether units of that time read past the licensing block on V12 and V14 rests on software 9.80 alone, until one has been in a car.

**Phase 5 is done.** What's left needs a car, or a real CD drive and burner (1a).

### Phase 6. Cars, then release

1. Build the release-candidate discs **with the app**, not with scripts. Include the mark from 1d.
2. Send one to each tester. Ask for: it loads, the map draws near home and far away, a street and house number search, a long route, a short drive with guidance, and the original disc going back in.
3. README: VY/VZ in the opening lines, what you need, the steps, memory and disk space, the credit, and the thank-you to the two testers (decision 9).
4. Packaging: `packaging/build-mac.sh`, `build-release.ps1`, the engine file list, the app's description and version.
5. Regenerate `docs/28_app_states.md` with `OPENLION_UPDATE_DOCS=1` and the app flow tests.
6. Merge to `main` and release only when the owner says so.

**Check:** a disc made by the released app, from a factory disc, has worked in a unit.

**Where it stands, 2 January 2027:**

- *Map fixes* put aside in Phase 2 are in (see "Fixes to come back to").
- *Packaging.* `build-mac.sh` and `build-release.ps1` needed no change, because they copy the whole engine. The packaged Mac app starts and builds discs. The Windows installer hasn't been built with this version yet. Its terms (`License.rtf`) now cover both systems.
- *Trial discs* for 2004 and V19 are ready for the two testers, with a page of steps each. V12 and V14 were built the same way.
- *README* and the technical documents are being written on the `readme-v3` branch.
- *App states:* `docs/28_app_states.md` was already up to date.

Every disc below was built by going through the app's own pages with the packaged app's engine and Python, then checked on software 9.80 (measured; none has been in a car):

| | 2004 | V12 | V14 | V19 |
|---|---|---|---|---|
| Built in | 27 min | 39 min | 45 min | 28 min |
| Named trips planned | 32 of 32 | 32 of 32 | 32 of 32 | 32 of 32 |
| Trips followed | 22, none wrong | 22, none wrong | 22, none wrong | 22, none wrong |
| Random city trips | 129 of 131 | 148 of 150 | 153 of 155 | 138 of 140 |
| House numbers | 1,018 of 1,018 | 1,537 of 1,537 | 1,011 of 1,011 | 849 of 849 |
| Names typed in | 57,228, all right | 87,288, all right | 76,413, all right | 58,023, all right |
| Towns where a street can be chosen | all 15,207 | all 15,216 | all 15,222 | all 18,445 |

The two random trips that don't finish are the same on every disc, and both start in the water. One more on 2004 ran out of time while the Mac was busy, and was planned when run by itself. V12 and V14 took longer because the checks ran beside them. Software 9.41 reads all 59,383 blocks of the 2004 disc as before.

SHA-256: 2004 `a7ca9767…`, V19 `6e4f43a6…`.

*Before a release:* the two trial discs in cars, a real CD drive and burner (1a), the Windows installer, and an iQ card from this version in a car, because its new route planning hasn't been in one.

### If a car test fails

| Result | What we do |
|---|---|
| Fresh Start 11 | It works (31 December) |
| A V12 or V14 disc loads, but goes blank or locks up away from Melbourne | That software can't use blocks past the licence. The Maps step offers three discs for that year instead: Victoria and Tasmania; NSW, ACT and South Australia; Queensland, NT and WA. The builder already has this (`--states`) |
| V19 doesn't work | Release for 2004 discs. Keep working on V19 with the bench unit |
| The release candidate fails where Fresh Start 11 worked | The new road data or the mark is the cause. Build one disc without each |

---

## Part 6. State machines

Add these to `Flows.cs` beside the iQ ones. The tests check them and the doc is generated from them.

**Factory Maps** (new)

| State | Moves to | Always true |
|---|---|---|
| Looking | Checking, Choosing, Chosen | No workflow steps in the list |
| Checking (an image or disc) | Chosen, NotUsable, Looking | Next is off, Cancel works |
| Choosing (more than one found) | Chosen, Checking, Looking | Nothing is chosen for the owner |
| Chosen | Looking, Checking, Choosing | Exactly one source. The list shows its workflow |
| NotUsable | Looking, Checking, Choosing | The reason is on screen |

Could get stuck: the disc is pulled out during Checking. A read error must go to Looking. The drive poller must not restart a check on a disc that has already been refused.

**Copy Disc** (new)

| State | Moves to | Always true |
|---|---|---|
| Waiting | Copying | |
| Copying | Checking, Failed, Cancelled | Back is off. The copy has a temporary name |
| Checking | Verified, Failed, Cancelled | |
| Verified | Copying | Only this state allows Next |
| Failed, Cancelled | Copying | No half copy is offered later |

Could get stuck: a scratched disc makes the drive retry for minutes. Show progress by blocks, and let Stop work during a slow read.

**Build Maps:** the existing `BuildPhase` table. "Done" must also mean the image still exists and matches the source and choices.

**Save Disc** (new)

| State | Moves to | Always true |
|---|---|---|
| Choosing | Burning, Saving | The image passed every check |
| Burning | Comparing, Failed | Back is off. The disc was blank just before. Stop works, and says it spoils the CD |
| Comparing | Done, Failed | |
| Saving | Done, Failed | Written under a temporary name first |
| Failed | Choosing | Says whether the CD is spoiled |
| Done | Choosing | Shows the "cut the power" step |

Could get stuck: the burner is unplugged during Burning. The burn has Stop, and is ended after an hour.

**Whole workflow:** going Back to Factory Maps and choosing the other kind returns every later step to its first state. Choosing the same source again keeps everything.

---

## Part 7. Working rules for the new session

- Work in the app's one checkout, on a branch for each piece of work.
- Read the project's memory notes first, above all the ones about the VY/VZ disc and app.
- `git fetch` before starting and before each phase.
- Commit locally. Push, open pull requests, merge and release only when the owner says so.
- Before each commit and push, do the identity and privacy checks in the owner's global instructions. This repo is public.
- Nothing that identifies a tester or their car goes in the repo. That includes unit serial numbers, suburbs and saved destinations.
- VDO's maps and firmware stay out of the repo and out of releases.
- One whole-country build at a time on this Mac when measuring time or memory. Two need about 16 GB of its 24.
- `docs/vz/36`, `39`, `41`, `42` and `43` say what the unit reads and what is signed. Read 43 and 40 before touching the builder.
