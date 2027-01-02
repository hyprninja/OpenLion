# VDO Maps (Siemens VDO, VDO Dayton, CARiN): technical specifications

How the map CD of the VY and VZ Commodore's factory navigation works, and how OpenLion builds a new one from OpenStreetMap. For developers and anyone curious, including anyone working on another car with a CARiN unit.

- Just want new maps? Start with the [README](../README.md).
- The VE Commodore's iQ cards are a different format: see [iQ Maps](iq-technical-specs.md).
- The app itself, and how to build and test it: [Development](development.md).

On this page: [The unit and its names](#the-unit-and-its-names) · [The four discs](#the-four-discs) · [What's on a disc](#whats-on-a-disc) · [The map database](#the-map-database-carindb) · [The signature](#the-signature) · [How a disc is built](#how-a-disc-is-built) · [What's been tested](#whats-been-tested) · [The engine](#the-engine) · [Running it yourself](#running-it-yourself) · [Format reports](#format-reports) · [Other CARiN projects](#other-carin-projects)

## The unit and its names

The navigation in the VY and VZ is a **VDO Dayton PC5400** made by **Siemens VDO**. Its maps are in **CARiN** format (Car Information and Navigation), which began at **Philips**. VDO took the business over, then became part of Siemens, so the same family of discs turns up under all of those names. **C-IQ** is the licensing system on the disc. The Australian map data came from Sensis, the company behind Whereis.

Other makes used CARiN units too, among them BMW, Land Rover, Renault and Opel. Their discs are close relatives of this one, not copies: record sizes and layouts change from one map release to the next.

## The four discs

OpenLion knows four editions. V19 was the last one made. The layout comes from the disc it's given, so a new disc is always in the layout its owner's unit already reads.

| | Original | V12 | V14 | V19 |
|---|---|---|---|---|
| Year | 2004 | 2005 | 2007 | 2012 |
| Disc number (`CD-ID`) | 11175 | 15210 | 19408 | 21373 |
| Map release (`DB-CA-REL`) | 27 | 32 | 34 | 34 |
| For unit software | 10 | 11 | 11 | 11 |
| `carindb` on the disc | plain | zlib chunks | zlib chunks | zlib chunks |
| `carindb` unpacked | 95.4 MB | 161.9 MB | 174.0 MB | 261.0 MB |
| House-number ranges | with the streets | with the streets | table 0x29 | table 0x29 |
| Covers | Australia | Australia | Australia | Australia and New Zealand |

An edition we haven't seen is used with a warning if the signature fits and the builder can follow its layout. If not, OpenLion stops before anything is downloaded. Report [40](vz/40_one_disc_for_each_year.md) has every difference between the four.

## What's on a disc

A plain ISO 9660 CD, with no Joliet or Rock Ridge:

| File | What it is | On a new disc |
|---|---|---|
| `carindb` | The map: roads, search, points of interest, background | New, apart from the parts listed [below](#how-a-disc-is-built) |
| `BIBLIOGR` | The disc number and the releases it needs | Same as the factory disc |
| `DAYTON`, `DAYTON2` | The disc's [signature](#the-signature) | Same as the factory disc |
| `TPD/` | C-IQ licence files | Same as the factory disc |
| `CARINET` | Wording of traffic messages in several languages | Same as the factory disc |
| `ABSTRACT`, `COPYRIGH` | Build notes and copyright notice | Same as the factory disc |

There's no unit software on the disc.

## The map database: `carindb`

- **Units.** The file is a big-endian chain of blocks called units, each a whole number of 512-byte pages with an 8-byte header: address, table type, codec. Units point at each other by address (`offset >> 8`, with the page count in the low byte), so moving one means updating everything that points at it.
- **Codecs.** A unit is stored plain, packed with zlib, or packed with VDO's own codec 0x0E. OpenLion reads and writes all three.
- **No encryption.** The map isn't encrypted, and names are plain lowercase ASCII. Some of the C-IQ licence files are, and OpenLion copies those as they are.
- **Coordinates.** Signed 32-bit, 1 unit = 1.8 × 10⁻⁷ degrees: `lat = y × 1.8e-7`, `lon = x × 1.8e-7 − 30`.

| Table | Holds |
|---|---|
| 0x00 | Street-level map tiles: roads, junctions, shapes, names, banned turns |
| 0x01–0x03 | The same for three zoomed-out levels |
| 0x04 | House numbers, one unit for each street tile |
| 0x06, 0x10, 0x11 | Points of interest: tiles, records, search index |
| 0x07 | The root: the list of map layers and kinds of place |
| 0x08, 0x09 | The grids that lead to the tiles of each layer |
| 0x0A, 0x0B | Country record and index |
| 0x0C, 0x0D | Place names, and the letter index over them |
| 0x0E, 0x0F | Streets of each place, and the letter index over them |
| 0x12, 0x13 | The size of every record type, where each table is, and details of the map |
| 0x14–0x16, 0x1C–0x1E | Background at six scales: sea, land, water, built-up shading |
| 0x17, 0x18 | Places that traffic messages speak of (V14 and V19) |
| 0x1F–0x28, 0x2A, 0x2C | C-IQ licensing |
| 0x29 | House-number ranges for the street search (V14 and V19) |

A disc describes itself: table 0x12 lists the record sizes and the root lists the layers. The unit reads everything by those two, and so does `carin_layout.py`. Byte-level layouts are in reports [29](vz/29_vz_map_disc.md), [32](vz/32_decoded_fields.md) and [33](vz/33_codec_0x0e.md).

## The signature

`DAYTON` (or `DAYTON2` on newer discs) is an ECDSA signature on the curve secp160r2, over a SHA-1 hash. It covers the start-up blocks at the front of the map, the disc number in `BIBLIOGR`, and some of the C-IQ licence files. It doesn't cover any street, place, search list or house number.

The public key in the unit can check a signature, not make one. So OpenLion leaves every signed byte as VDO made it and builds the new map around them: the place index, the nationwide lists and the layers sit where the signed blocks say they are. The finished image is checked the way the unit does it. In the car, every test disc with a changed signed byte was refused or broken. The first rebuilt map that left them all alone worked. Report [43](vz/43_what_the_discs_signature_covers.md) has the recipe and the evidence.

Two things follow:

- **A new disc has the same number as the factory disc it's built from.** The unit can keep blocks of the last disc in memory when the next has the same number, which is why its power has to be cut between discs.
- **A new disc is built from the owner's own factory disc**, and keeps that disc's licence files.

## How a disc is built

`openlion/make_disc.py` does it in one command:

1. **Check the factory image.** ISO, BIN/CUE, IMG and CCD images all work. A known disc has to match bit for bit. An unseen edition has to pass the signature and layout checks. A disc made by OpenLion is refused as a base.
2. **Read OpenStreetMap.** The reads are the same ones the iQ build uses and are kept until the extract changes.
3. **Join up the roads.** Roads are split at junctions, ranked into four levels the way the factory discs do it, and joined so main roads can be driven into and out of. One-way streets, banned turns, tolls and car ferries come from OpenStreetMap.
4. **Fit the streets onto the disc.** Tiles are cut to the factory's size limits, then written with their names and neighbours.
5. **Add house numbers** from OpenStreetMap, then from G-NAF for streets it has none on.
6. **Add points of interest** and airports, using only the kinds of place that edition lists.
7. **Lay out the disc** around the signed blocks. If the streets don't all fit before the licensing blocks, the rest go after them.
8. **Write and check.** Everything signed is unchanged and the signature fits, every other file is unchanged, and every link in the map leads where it should. The image is written under a temporary name, read back, then renamed.

**Kept from the factory disc:** every file except `carindb`, and inside it the signed and licensing blocks and the whole background, including the built-up shading. On V19, New Zealand also stays exactly as VDO made it (report [44](vz/44_keeping_new_zealand.md)).

**Same in, same out:** the same factory image and downloads give the same new image, byte for byte.

All of Australia, measured on a 12-core Mac with 24 GB of memory:

| | 2004 | V12 | V14 | V19 |
|---|---|---|---|---|
| Time | 28 min | 23 min | 24 min | 24 min |
| Peak memory | 5.2 GB | 5.3 GB | 5.6 GB | 6.0 GB |
| Size of the new image | 159 MB | 157 MB | 180 MB | 305 MB |

### Known differences from a factory disc

- A place in the search is a suburb. On the factory discs it's a city or region, so "Melbourne" finds only the streets in the suburb of that name.
- The built-up shading is the factory's, so a new estate can sit on countryside grey.
- Route numbers and second names aren't in the street search, and points of interest have no postcodes.
- Traffic messages show their place but aren't tied to a road.

## What's been tested

| | 2004 | V12 | V14 | V19 |
|---|---|---|---|---|
| Structure and signature checks | pass | pass | pass | pass |
| Run through the PC5400's own software (V9.80) in an emulator: trips, house numbers, names typed letter by letter | pass | House numbers pass. Trips and names passed on an earlier build and haven't been run again | pass | pass |
| In a car | Loads, draws and plans routes. A note about an expired activation period shows at start-up; OK clears it, and the cause isn't known | Not yet | Not yet | Loads, draws and guided a four-hour drive. Streets couldn't be chosen; that's fixed but the new disc hasn't been in a car |

The emulator runs the unit's real code, but not the software version in every car, so a pass there is evidence and not proof. Results are in reports [40](vz/40_one_disc_for_each_year.md), [41](vz/41_reading_the_firmware_for_what_is_left.md) and [48](vz/48_vz_app_build_plan.md).

## The engine

Pure Python 3.10 or later, with `osmium` to read OpenStreetMap. The modules are in [`openlion/`](../openlion):

| Module | Purpose |
|---|---|
| `make_disc.py` | What the app runs: OSM extract + factory image → finished, checked disc image |
| `carin.py` | Units, addresses, tables and the disc's files: read and write |
| `carin_image.py` | Any kind of disc image → plain ISO |
| `carin_disc.py` | Can this disc be built from? Editions, damage, unseen layouts |
| `carin_layout.py` | How an edition lays out its database, read from the disc itself |
| `carin_signature.py` / `carin_country.py` | The signature check, and what the signed blocks demand of a new map |
| `carin_codec_e.py` | VDO's own codec 0x0E: read and write |
| `carin_tile.py` | Road tiles: parse to a model and write back |
| `carin_net.py` / `carin_connect.py` / `carin_lines.py` | OSM roads → road network: junctions, levels, joining up, packed road lines |
| `carin_turns.py` | Banned turns |
| `carin_numbers.py` | House numbers |
| `carin_poi.py` / `carin_airports.py` | Points of interest, airports and terminals |
| `carin_search.py` | Place and street search |
| `carin_write.py` / `carin_build.py` | Road tiles from the network, then the whole new database |
| `carin_kept.py` | What stays VDO's: New Zealand on V19 |
| `carin_iso.py` | Puts the new `carindb` in the image, packed or plain as the disc has it |
| `carin_check.py` | Does everything in a disc's map lead where it should? |

[`tools/carin_research/`](../tools/carin_research) holds read-only tools for taking a disc apart.

## Running it yourself

From the repo root, with an image of your own disc:

```bash
# Inspect and check a factory disc
python -m openlion.carin info NAV_DB.iso
python -m openlion.carin_disc NAV_DB.iso
python -m openlion.carin_check NAV_DB.iso

# Build a new disc (what the app runs)
python -m openlion.make_disc australia-latest.osm.pbf NAV_DB.iso work new.iso \
    --addresses g-naf_aug26_allstates_gda2020_psv_110.zip

# A quick test build: every street of Tasmania, main roads everywhere else
python -m openlion.make_disc australia-latest.osm.pbf NAV_DB.iso work test.iso --states TAS

# Check the new disc against the factory one
python -m openlion.carin_check new.iso NAV_DB.iso
```

Other `make_disc` options: `--memory auto|low|high`, and `--json` for progress as JSON.

VDO's maps and the unit's firmware aren't in this repository. What may and may not go in it is under [Legal and data policy](development.md#legal-and-data-policy).

## Format reports

These are the working notes, in the order things were found out. Where a later report corrects an earlier one, the earlier one says so at the top.

| Topic | Report |
|---|---|
| The disc, the database and every table | [29](vz/29_vz_map_disc.md) |
| The licensing layer and the first full rebuild | [30](vz/30_protection_and_rebuild.md) |
| Structure check of an early disc | [31](vz/31_disc_j_structure_check.md) |
| Tile and search fields, decoded | [32](vz/32_decoded_fields.md) |
| Codec 0x0E | [33](vz/33_codec_0x0e.md) |
| Review from first principles | [34](vz/34_review_from_first_principles.md) |
| Banned turns, house numbers, brands | [35](vz/35_turns_numbers_brands.md) |
| Running discs through the unit's own code | [36](vz/36_the_units_own_code.md) |
| The disc number, and what the unit remembers | [37](vz/37_a_disc_needs_its_own_id.md) |
| What other CARiN projects have learned | [38](vz/38_what_other_projects_learned.md) |
| The PC5400's firmware and the four factory discs | [39](vz/39_pc5400_firmware_and_four_discs.md) |
| One disc for each year | [40](vz/40_one_disc_for_each_year.md) |
| What reading the firmware turned up | [41](vz/41_reading_the_firmware_for_what_is_left.md) |
| Every difference from the original disc | [42](vz/42_every_difference_from_the_original.md) |
| What the signature covers | [43](vz/43_what_the_discs_signature_covers.md) |
| Keeping New Zealand on V19 | [44](vz/44_keeping_new_zealand.md) |
| The plan for the app, with test results | [48](vz/48_vz_app_build_plan.md) |

## Other CARiN projects

Working on a CARiN unit in another car? These helped us, and might help you:

- **[OpenCarin](https://github.com/fdemusso/OpenCarin)** by Flavio De Musso and its contributors: documentation of the format, and an emulator that runs the unit's firmware.
- **[carin6000-emu](https://github.com/lycanananas/carin6000-emu)**: emulates a whole Renault CARiN unit and builds OpenStreetMap discs for it.
- **[CARiN_P38](https://github.com/daglitch/CARiN_P38)**: builds OpenStreetMap discs for a Range Rover.

OpenLion's code is under the [MIT License](../LICENSE), so you're welcome to reuse it. If you have a map disc or firmware disc for another car, [tell us about it](https://github.com/hyprninja/OpenLion/issues/new?template=add_car.yml).
