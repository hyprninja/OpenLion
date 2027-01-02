# Development

The app, the repository, and how to build and test them. For the map formats and the map engine, see the technical specifications for [iQ Maps](iq-technical-specs.md) and for [VDO Maps](vdo-carin-technical-specs.md).

On this page: [Repository layout](#repository-layout) · [The app](#the-app) · [The Mac app](#the-mac-app) · [Building and testing](#building-and-testing) · [Legal and data policy](#legal-and-data-policy)

## Repository layout

```
app/          the app (.NET 10): the wizard, card copy and write, downloads, engine runner; a WPF window
              for Windows and an Avalonia window for macOS, sharing everything else
openlion/     the engine: pure-Python (3.12) readers, writers and the OSM build (osmium for OSM reads);
              the VDO Maps modules are carin*.py and make_disc.py
tests/        engine unit tests, plus round-trip, re-tiling, region and card checks against your own card copy
docs/         technical specifications and format reports (docs/vz for VDO Maps);
              docs/reference/manifest_sha256.tsv is the file list + SHA-256 of the reference MY12 card
packaging/    release builds: embedded Python + engine + app → MSI (WiX 6) and macOS .app/.dmg; pinned engine wheels
tools/        carin_research/ and carin_*.py: read-only tools for taking map discs apart
tools/voice/  making voice packs with ElevenLabs (see tools/voice/README.md)
.github/      CI and the card report issue form
.githooks/    checks that keep personal names and email addresses out of commits and tags
```

## The app

The app (`app/src/OpenLion`, with the logic in `app/src/OpenLion.Core`) is a wizard. It starts with the warning and **Factory Maps**, where the owner puts in a card or a map disc, or chooses a disc image. What was found decides the steps that follow:

| | Steps after Factory Maps |
|---|---|
| iQ Maps (card) | Copy Card, Maps, Speed Limits, Road Warnings, House Numbers, Voice, Build Maps, Write Card |
| VDO Maps (disc) | Copy Disc, Maps, House Numbers, Build Maps, Save Disc |

Every step's states and moves are in report [28](28_app_states.md).

- **Drives and safety.** `DriveService` watches for cards. `CardGuard` runs the [factory-card checks](iq-technical-specs.md#protecting-the-factory-card), again on a fresh drive list right before writing. `CardWriter` writes to `navigation.partial`, reads every file back to its full length and hash-checks it (a file the card returns short is an error), then renames the folder and gives the card the factory card's volume label.
- **Card copy.** `CardCopier` copies and hash-verifies the factory card, including its other folders (such as `config/`), and refuses a copy folder that contains the card or sits inside it. `KnownCards` compares it with known file lists (one it can't read is logged and skipped), and the engine's compatibility check (`CompatCheck`) decides whether it can be built. If not, `ErrorReport` saves a zip with no map data, the user's paths and any name they gave the card left out, and points to the [card report form](../.github/ISSUE_TEMPLATE/card_report.yml).
- **Disc copy.** `MapDiscs` finds a map disc in the drives. `DiscReader` reads it sector by sector, as an image has it, because the unit goes by where each file sits. `DiscCheck` runs `openlion.carin_disc`, which decides whether it can be built from.
- **Saving a disc.** The new image is saved and read back. On a Mac with a burner, `MacDiscBurner` can also burn it to a blank CD with `hdiutil` and compare the CD with the image. Windows only saves the image.
- **Downloads.** `OsmDownloader` (Geofabrik, MD5-checked), `SpeedZones`, `Gnaf` (every address table compared with its checksum in the zip) and `VoicePacks` (SHA-256-checked) all fetch through `Downloads/FileDownload.cs`. It only takes a file over HTTPS from the source's own hosts, redirects included, stops at a size cap, gives up when nothing arrives for a minute, and carries on from the `.part` file next time. A leftover `.part` file that can't be deleted is logged, not fatal, and importing a file whose `.md5` doesn't match never deletes the user's own file. Speed cameras, school zones, level crossings, LINZ data and most states' speed limits are downloaded by the engine through `openlion/download.py`, which has the same rules; the lists fetched during a build keep the last good copy if a download fails.
- **Build.** `EngineRunner` runs `openlion.make_card --json` (`MapBuild`) or `openlion.make_disc --json` (`DiscBuild`) on the bundled Python and shows progress per stage. `KeepAwake` stops the PC sleeping (logging it if Windows refuses).
- **Settings.** The wizard's choices and progress are kept in `state.json`. If it can't be read, the app starts with defaults, logs why in `app.log` and keeps the old file as `state.json.bad`.

The installed app is self-contained: the .NET runtime, an embedded Python 3.12 with `osmium` (wheels pinned by SHA-256), and the engine (`openlion/`, the `tests/` checks and the reference manifest) all sit in its folder. Nothing else needs to be installed.

## The Mac app

The Mac app (`app/src/OpenLion.Mac`, solution `app/OpenLion.Mac.slnx`) is an [Avalonia](https://avaloniaui.net) window over the same view models (`app/src/OpenLion/ViewModels`) and the same `OpenLion.Core`. What the two apps need from their window toolkit (file pickers, sounds, timers, "show in Finder/Explorer") is in each app's `Platform.cs`. `OpenLion.Core` builds twice: `net10.0-windows` for Windows, and `net10.0` for macOS, where `Core/Mac/` stands in for the Windows-only files:

- `DriveService` reads volumes with `diskutil`. A card is removable media or in an SD slot, never a disk image; a FAT volume's UUID (made by macOS from its FAT serial number) stands in for the volume serial, so `CardGuard` applies the same rules.
- `CardWriter` removes macOS's `._` attribute files from the new card, then unmounts and mounts it again before the read-back, so every file is read from the card (Windows reads unbuffered instead). It names the card with `diskutil rename`.
- `KeepAwake` runs `caffeinate`. The bundled Python and engine are in `OpenLion.app/Contents/Resources`. Working files are in `~/Library/Application Support/OpenLion`.

## Building and testing

After cloning, turn on the commit checks, once:

```bash
git config core.hooksPath .githooks
```

They stop a commit, tag or push that carries a real email address, the computer's name, the account's full name or the home folder's path. The names are looked up when a check runs, so none are stored in the repo. CI checks the email addresses again.

To build the MSI (needs the .NET 10 SDK, WiX 6 and any Python with pip):

```powershell
dotnet tool install -g wix --version 6.0.2
wix extension add -g WixToolset.UI.wixext/6.0.2
pwsh packaging/build-release.ps1 -Version 3.0.0     # → dist/OpenLion-3.0.0.msi (+ .sha256)
```

Pushing a version tag (`v3.0.0`) also builds the MSI on GitHub Actions (`.github/workflows/release.yml`), once every CI check has passed on Windows and macOS, and keeps it as the run's artifact. GitHub also records publicly which commit it was built from: `gh attestation verify OpenLion-3.0.0.msi --repo hyprninja/OpenLion` checks a download against that.

To build the Mac app (on an Apple silicon Mac with the .NET 10 SDK and the Xcode command line tools):

```bash
packaging/build-mac.sh 3.0.0     # → dist/OpenLion-3.0.0-mac.dmg (+ .sha256) and dist/mac/OpenLion.app
```

On a Mac, the same tests run with `dotnet build app/OpenLion.Mac.slnx -c Release -warnaserror` and `packaging/engine-requirements-mac.txt`.

Tests (CI runs all of these on every push and pull request, on Windows and on macOS, then builds the MSI and the Mac disk image to prove they still build):

```powershell
dotnet build app/OpenLion.slnx -c Release -warnaserror
dotnet test app/tests/OpenLion.Core.Tests -c Release --no-build
dotnet test app/tests/OpenLion.Windows.Tests -c Release --no-build     # Windows only: opens every page of the window
python -m pip install --only-binary=:all: --require-hashes -r packaging/engine-requirements.txt
python -m unittest discover -s tests -p "test_*.py"
dotnet format whitespace app --folder --verify-no-changes     # without the last option, it fixes the files
```

NuGet packages are locked in each project's `packages.lock.json` and the .NET SDK in `global.json`. After changing a package version, run `dotnet restore` and commit the new lock file: CI refuses a restore that doesn't match. CI also fails when a package has a published security hole, and looks again every week. The bundled Python isn't covered by that: its version is at the top of both packaging scripts. The tests have one lock file per platform; `dotnet restore app/tests/OpenLion.Core.Tests -p:OS=Windows_NT -p:EnableWindowsTargeting=true` writes the Windows one from a Mac.

Settings for development:

| Variable | Effect |
|---|---|
| `OPENLION_HOME` | Keep the app's working files here instead of `%LOCALAPPDATA%\OpenLion` (macOS: `~/Library/Application Support/OpenLion`) |
| `OPENLION_PYTHON`, `OPENLION_ENGINE` | Python with `osmium` installed, and the folder holding `openlion/` (used when there's no bundled engine next to the app) |
| `OPENLION_BBOX` | Build only this area, e.g. `148.76 -35.92 149.40 -35.12` (Canberra), for quick test builds; the app marks the result as a test build |
| `OPENLION_STATES` | For VDO Maps: full streets for these states only, e.g. `TAS` or `VIC,TAS`; the app marks the result as a test build |
| `OPENLION_MEMORY` | `low` or `high`, instead of choosing the memory plan from the free RAM |
| `OPENLION_FACTORY_NAV` | A factory `navigation/` copy, so the app tests can run the full compatibility check |

## Legal and data policy

- **No factory map data is in this repo**: no card or disc contents, no unit firmware, no decoded tables, no renders made from factory data, no junction-view artwork. (The "before" pictures are photos of the cars' own screens.) The Whereis/Sensis/Navteq/Holden map data and the GM, Continental and Siemens VDO software are proprietary. Work from your own card or disc.
- Format documentation and tools are original work.
- Maps built from OpenStreetMap are © OpenStreetMap contributors and must be distributed under the **ODbL**, with attribution.
- Government data is used under the licences in [Credits](../README.md#credits). OpenLion modifies it: speed limits are matched onto OSM roads, and camera, school zone and level crossing points are snapped onto them.
- Cards with New Zealand on them contain LINZ addresses and suburbs, sourced from the LINZ Data Service (Toitū Te Whenua Land Information New Zealand) and licensed for reuse under CC BY 4.0. OpenLion modifies them: numbers are matched to OSM streets and stored as ranges, and suburb boundaries are simplified to about 10 m (report [27](27_alerts_linz.md)).
- Cards and discs built with G-NAF house numbers (the app's House Numbers step, or `--addresses`) contain G-NAF data. Incorporates or developed using G-NAF © Geoscape Australia licensed by the Commonwealth of Australia under the [Open Geo-coded National Address File (G-NAF) End User Licence Agreement](https://data.gov.au/data/dataset/19432f89-dc3a-4ef3-b943-5326ef1dbecc) (CC BY 4.0, plus a rule against using it to compile addresses for sending mail). OpenLion modifies it: house numbers are matched to OSM streets and stored as ranges (report [25](25_gnaf_house_numbers.md)).
- **Voice packs** contain only OpenLion's own audio, never factory clips. The factory beeps, pauses and other languages stay as they are on your card, and the longer phrases are added to your own card's grammar file when the card is built. The Elodie and Jimbo voices were made with ElevenLabs (on a paid plan, which allows this use) and are licensed **CC BY 4.0**: credit "Elodie voice" or "Jimbo voice, OpenLion, made with ElevenLabs".
