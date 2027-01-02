# Holden iQ: technical specifications

How the maps of the Holden iQ work (VE Commodore Series II, MY11–MY16) and how OpenLion builds a new card. For developers and anyone curious.

- Just want new maps? Start with the [README](../README.md).
- The VY and VZ Commodore's map CD is a different format: see [Siemens VDO, VDO Dayton and CARiN](vdo-carin-technical-specs.md).
- The app itself, and how to build and test it: [Development](development.md).

On this page: [Map format](#the-iqs-map-format) · [Supported cards](#supported-cards) · [How a card is built](#how-a-card-is-built) · [Protecting the factory card](#protecting-the-factory-card) · [Format reports](#format-reports) · [The engine](#the-engine) · [Running it yourself](#running-it-yourself)

## The iQ's map format

The iQ reads its maps from a full-size FAT32 SD card. The map data is an unencrypted Siemens VDO / Continental database ("Arriba" data model, table format 5.0.5) built from Navteq data. Most tables are zlib-compressed `zip\x01` FLAT containers. The `navigation/` folder holds:

- `db_aunz/db/`: the map database
  - `au.mod`, the schema, which also names the datamodel version
  - `auz.rd` / `auz.str`, road records and street names
  - `auz.mp0`, the detailed map tiles: a kd-tree of parcels holding nodes, segments, curve shapes, turn restrictions, signposts, lanes and cross-tile joins
  - `auz.si`, segment attributes: road class, speed limits, name links, roundabouts
  - `auz.mg1`–`mg4`, routing overview layers, all derivable from `mp0`
  - `auz.fea`, background features: water, parks, land use, rail, coastline, labels, overview roads
  - `auz.tmc`, the road pieces each live-traffic location covers; new maps get it without roads
  - search tables (`ctr`, `stt`, `cny`, `cty`, `cl`, `ct`, `rl`, `rt`, `cal`, `cat`) and their speller trees
- `edb/POI/*.db3`: points of interest, a SQLite database whose "road sense" categories also hold speed cameras, school zones and level crossings
- `voices/`: voice prompts as WAV clips, joined using a phrase table in each language's grammar file (`.bgl`)
- the unit's software, libraries, version and configuration files, which OpenLion doesn't change, except for the optional MY13 map program repair (report [29](29_my13_card.md))

## Supported cards

The five supported cards differ in their datamodel:

| Card | Map data | Datamodel | Notes |
|---|---|---|---|
| MY10 (CD_7172) | AUNZ 2009Q4 | Arriba 5.2.1, compact | varint positions, nodes and lengths; shapes and road links inside `mp0` segments |
| MY12 (CD_7597) | 2011 | Arriba 5.2.1 | the card the format was first worked out on |
| MY13 (CD_7924) | AUNZ 2012Q1 | Arriba 5.2.1, truck lists | 330-byte parcel headers: 5.3's truck lists, 5.2.1's tmcp fields |
| MY15 (CD_8217) | AUNZ 2014Q1 | 5.2.1 road records, 5.3 map-file layout | |
| MY17 (CD_8418) | 2016 | Arriba 5.3 | 26-byte road records, 326-byte parcel headers, u16 feature name lengths |

The datamodel is detected from `au.mod` and `auz.mp0`. For every card, every replaceable table round-trips byte-identical through OpenLion's readers and writers, and every structural claim in the reports was checked against the full factory dataset (for example, all 11,282 map parcels and 192,282 feature parcels on the MY12 card decode and frame exactly).

## How a card is built

1. **Copy and check.** The app copies the factory card and hash-checks every file. `openlion.compat` re-encodes every replaceable table and requires byte-identical output, so a card OpenLion doesn't fully understand is stopped here. A new map layout or a damaged map file is reported against the file it's in (`auz.mp0`), not the schema file.
2. **Read OpenStreetMap** (`osmium`): roads and their attributes, turn restrictions, boundaries and names, areas and lines for the background, POIs, addresses, cameras, school zones and level crossings. Each read runs in its own process and is cached, with a SHA-256 sidecar, until the extract changes.
3. **Add official data**: speed limits where OSM has none, G-NAF and LINZ house numbers, LINZ suburbs, government camera, school zone and level crossing lists.
4. **Write the tables**: the road graph is tiled into `mp0` with a kd-tree, its main roads are joined into one network per level, `mg1`–`mg4` are derived from it, and the road records, names, search tables, background features and POI database are written in the card's own datamodel. Australia and New Zealand each get their own search catalog.
5. **Assemble** a complete `navigation/` folder: only map tables (and voice files, with a voice pack, and the map program, with the MY13 repair) are replaced, and every other file is copied and hash-verified against the factory copy.
6. **Check** the result (`tests/card_check.py`): every parcel frames, the kd-tree reaches each parcel once, no road piece is without length, each wider road level is one network, no turn ban leaves a road without a way on, no two roads leave a junction at the same angle, the pieces inside junctions are marked, every exit sign is on a road open in its direction, every name link lands on a road record, no street list is empty, no two suburbs of a state look the same, no street has lost its house numbers, no traffic location points at the factory's roads, every feature parses, POIs keep the factory structure, and sample address lookups in each capital succeed.
7. **Write** it to the blank card (app only), reading every file back before the folder is put in place.

The build picks a memory plan from the PC's free RAM: about 3.6 GB peak on an 8 GB PC, or in parallel on a big one (Australia and New Zealand in about 25 minutes on 44 threads). The maps are identical either way.

## Protecting the factory card

OpenLion only ever **reads** the factory card. Before it writes anything, it checks the target card several ways and refuses it if any check fails:

- Is this the factory card you copied (same volume serial)?
- Does it hold any navigation maps?
- Is the factory card still in the reader?
- Is any other card inserted?
- Is it a removable SD card of a sensible size, formatted FAT32?

It runs these checks again right before writing, in case cards were swapped. The new maps go to a temporary folder on the card and only become the card's maps once every file has been read back and checked.

## Format reports

The numbered reports in this folder describe the format and each part of the build in detail.

| Topic | Reports |
|---|---|
| Card layout, file inventory, FLAT container | [01](01_inventory_report.md) |
| Schema, road records and street names | [02](02_road_table_format.md) |
| Map tiles, curve shapes, segment attributes, speed limits | [03](03_map_tiles_format.md), [04](04_shapes_attributes.md) |
| Turn restrictions, long nodes, cross-tile joins, one-way streets | [05](05_turns_nodes_joins.md) |
| Signposts, exit numbers, lanes, junction views | [06](06_signposts_lanes.md) |
| Background features (`.fea`) | [07](07_features_fea.md) |
| Routing layers `mg1`–`mg4` | [08](08_overview_layers.md) |
| Table writers and identity builds | [09](09_writer.md) |
| Address search tables and speller trees | [10](10_search_tables.md) |
| Tiling and the kd-tree | [11](11_tiling.md) |
| OSM roads, attributes, turn restrictions, roundabouts | [12](12_osm_import.md) |
| OSM names and address search | [13](13_osm_names_search.md) |
| OSM background layer | [14](14_osm_background.md) |
| Full-country builds | [15](15_full_australia.md) |
| Card assembly and the in-car test | [16](16_test_card.md) |
| Points of interest | [17](17_poi_canberra.md) |
| Australia, New Zealand or both | [18](18_countries.md) |
| MY17, MY10 and MY13 cards (MY15: see [`schema.py`](../openlion/schema.py)) | [19](19_my17_card.md), [21](21_my10_card.md), [29](29_my13_card.md) |
| Memory and parallel builds | [20](20_memory.md) |
| Government speed limits | [22](22_gov_speed_zones.md) |
| Speed cameras | [23](23_speed_cameras.md) |
| House numbers: format, OSM, G-NAF | [24](24_house_numbers.md), [25](25_gnaf_house_numbers.md) |
| Voice packs | [26](26_voice_packs.md) |
| School zones, level crossings, LINZ addresses and suburbs | [27](27_alerts_linz.md) |
| What differs between card years, and the live-traffic table | [30](30_card_years.md) |
| Main roads, ferries, tolls and turn bans for route planning | [45](45_route_planning.md) |
| Route numbers, second names, border streets and spellings in the address search | [46](46_search_and_names.md) |
| Junction, ramp and town marks, exit signs, streets of places and airports | [47](47_guidance_and_places.md) |
| The app's state machines: every step's states and moves, as logged in `app.log` | [28](28_app_states.md) |

Not done yet: making the `.fea` smaller, and the other road-sense alerts (blackspots, "check speed").

## The engine

| Module | Purpose |
|---|---|
| `download.py` | The one way the engine fetches anything: allowed hosts, size limit, timeout, certificates |
| `card_rules.py` | The final card check's rules on files, block sizes, road networks, suburb names and house numbers |
| `flat.py` | Unpack and re-pack `zip\x01` FLAT tables |
| `common.py` | Shared 0x5E table header |
| `schema.py` | Datamodel versions (MY10 compact, 5.2.1, MY13, MY15, 5.3), detected from `au.mod` and `auz.mp0` |
| `roads.py` | Road records (`.rd`) and street names (`.str`): read and write |
| `mapfile.py` | Map tiles (`mp0`, `mg1`–`mg4`) reader: nodes, segments, shapes, attributes, names, speeds, turn bans, signposts, lanes |
| `mapwrite.py` | Map tile writer: parcel container, list codecs, file assembly |
| `features.py` / `feawrite.py` | Background feature file (`.fea`) reader / writer |
| `search.py` | Address search tables and speller trees: read, write, build, validate |
| `graph.py` | Layout-independent road graph, and an extractor from any map file |
| `tiler.py` | Road graph → map file: kd-tree, parcels, border copies, all lists |
| `layers.py` | Derive routing layers `mg1`–`mg4` from the `mp0` graph |
| `countries.py` | Australia and New Zealand: catalogs, states and regions, how each is mapped |
| `osm_import.py` | OSM roads → road graph and segment attributes (speed limits, roundabouts, turn restrictions) |
| `road_choice.py` | Which ferries, car park lanes, unnamed roads and tolls go on the map |
| `turn_bans.py` | Which OSM turn restrictions count for a car, and how the map stores them |
| `main_roads.py` / `connectivity.py` | Joins the main roads of each level into one network a car can drive into and out of |
| `osm_names.py` | OSM boundaries and names → road records, cities and all search tables |
| `street_names.py` | How names are written: which route numbers count, when two spellings are one street, ferry and council names |
| `suburb_borders.py` | Which suburbs lie on either side of a road |
| `osm_fea.py` | OSM areas, lines and coastline → background feature file |
| `osm_poi.py` | OSM amenities → POI database, keeping the factory schema and statements; categories matched by name |
| `osm_addr.py` | OSM addresses → house-number ranges on street segments |
| `gov_speed.py` | Government speed zones (lines and polygons) → speed limits where OSM has none |
| `gov_addr.py` | G-NAF house numbers, OSM first |
| `gov_nz.py` | LINZ addresses and suburbs for New Zealand |
| `gov_cameras.py` / `cameras.py` | Government camera lists, and cameras snapped onto the carriageway with direction and speed limit |
| `alerts.py` | School zones and level crossings as road-sense POIs |
| `voice_grammar.py` / `voicepack.py` | The grammar file's phrase table, and checking and installing voice packs |
| `pipeline.py` | OSM extract → every replaceable table (cached stages, checks, sample lookups) |
| `resources.py` / `memory.py` | Memory plan from free RAM and CPU count; memory measurement |
| `make_card.py` | What the app runs: pipeline → `build` → `tests/card_check.py`, with JSON progress (`--json`) |
| `build.py` | Writes a complete `navigation/` folder (`--identity` or `--tables <dir>`), replacing only map tables and hash-verifying everything else |
| `compat.py` | Card compatibility check: re-encodes every replaceable table and requires byte-identical output (`--json` for the app); reports hold no map data |
| `render.py`, `render_fea.py` | Draw decoded roads and features to PNG, no third-party libraries |
| `fat32_list.py` | Read-only file lister and hasher for a raw SD image |

## Running it yourself

From the repo root, given your own copy of a card's `navigation/` folder:

```bash
# Inspect and check a factory card
python -m openlion.compat navigation
python tests/roundtrip.py navigation/db_aunz/db
python tests/retile.py navigation/db_aunz/db
python -m openlion.flat navigation/db_aunz/db/auz.si auz.si.raw
python -m openlion.render navigation/db_aunz/db/auz.mp0 auz.si.raw out.png 144.95 -37.86 145.06 -37.79
python -m openlion.build navigation out/navigation --identity

# Build a card (what the app runs)
python -m openlion.make_card australia-latest.osm.pbf navigation work card/navigation
python -m openlion.make_card AU=australia-latest.osm.pbf navigation work card/navigation --extract NZ=new-zealand-latest.osm.pbf
python -m openlion.make_card australia-latest.osm.pbf navigation work card/navigation \
    --speed-zones vic.bin --speed-zones nsw.bin \
    --addresses g-naf_aug26_allstates_gda2020_psv_110.zip \
    --cameras cameras --gov-data govdata \
    --voice-pack openlion-voice-elodie-v1.zip
python -m openlion.make_card australia-latest.osm.pbf navigation work test/navigation --bbox 148.76 -35.92 149.40 -35.12

# The same in steps
python -m openlion.pipeline australia-latest.osm.pbf navigation/db_aunz/db work
python -m openlion.build navigation card/navigation --tables work/db --poi work/edb/POI/aunz_sql.db3
python tests/card_check.py card/navigation navigation

# Voice packs
python -m openlion.voicepack check openlion-voice-elodie-v1.zip navigation
```

Other `make_card` options: `--no-speed-cameras` and `--no-road-alerts` (leave speed cameras, or school zones and level crossings, off the card), `--memory auto|low|high`, `--no-camera-download` and `--no-gov-download` (use the lists already downloaded), `--manifest` (the factory copy's file list).

Work on copies. Image your original card first, ideally with its lock switch on and a reader that honours it, and try things only on a separate full-size SD card.

What may and may not go in this repository is under [Legal and data policy](development.md#legal-and-data-policy).
