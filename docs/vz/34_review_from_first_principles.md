# Review from first principles (28 Dec 2026)

**Since then:** what the refusals have in common is a broken signature ([doc 43](43_what_the_discs_signature_covers.md)).

Disc K was refused at load on 18 Nov 2026 ("wrong or defect media"). This review went back
to the factory disc with no assumptions carried over from docs 29-33, and compared notes
with [OpenCarin](https://github.com/fdemusso/OpenCarin) (MIT), an independent project on the
same format that has traced CARiN firmware and driven hand-built tiles on a Renault CNI1.
Nothing below rests on OpenCarin alone unless it says so: each rule was measured on our
factory disc.

## Errors found on every rebuilt disc, 3 to K

| # | Rule | Factory | K |
|---|---|---|---|
| 1 | Road +0x0C is the road's **length in metres** (u16). It isn't a road ID | 1,161,712 of 1,161,715 street roads within 3 m or 2% | 34,662 of 734,116, by chance |
| 2 | Road +0x0E and +0x0F are the **bearings** leaving node A and node B: 1/256 turn, clockwise from north, rounded down | 243,765 of 244,043 straight roads over 100 m within 15° | 9,811 of 120,482 |
| 3 | A road list at a **tile-edge node ends with 0**. Only lists inside a tile close in a ring | 1,171,177 of 1,171,177 nodes | 0 of 141,100 edge nodes |
| 4 | A road cut by a tile edge has node flags `0x2500` plus the level bits. `0x1000` marks a real junction or road end that happens to sit on the edge | 175,302 of 175,302 lone cut roads without 0x1000 | `0x3500` on 99% |
| 5 | A street-search run names its tile by the tile's **centre** | 949,349 of 949,349 | the corner, 0 of 454,631 |
| 6 | The roads at a node are listed by stored bearing, smallest first | 992,302 of 992,317 | 266,643 of 709,663 |

Notes on these:

- **1 and 2.** The rebuild wrote a counter there, so the lengths came out as 0-33 m and the
  bearings were noise. On zoomed-out levels the length and bearings are those of the
  street-level road, not of the simplified line drawn there. This also explains what docs
  31-33 saw: "short IDs" are short roads, and carriageways "sharing an ID" are parallel roads
  of the same length.
- **3.** Code that follows an edge list until it reads 0 never stops on our discs. That would
  look like a hard lock. It isn't the only way to get one: disc 11 hard-locked with the
  factory's own tiles.
- **4.** OpenCarin's firmware trace says the route planner recognises an edge node by exactly
  this combination of bits, so on our discs it would recognise none. Not checked on a VDO
  unit.

None of the six is shown to cause a refusal at load. H has all of them and loaded.

## Disc B was a faulty test

B is the factory disc with the street grid copied over the first 239 units of the 0x04
block. Those units are the house numbers of 239 factory street tiles, which B still carries
and which still point there (header 0x54). Doc 30 looked for pointers into the block and
listed exactly this one, but didn't connect it with B. The damaged tiles are all in the
south of Western Australia, and one of them holds the tester's saved
destination in the photo of 3:38 PM.

So B says nothing about whether the grid may move. "B is refused although its content is
sound" was the main argument for a cause outside the map data, and it is withdrawn.

## What the refusals have in common

Ruled out on the 19 images:

- **A check of any fixed place on the disc.** I and K keep every page that all loading discs
  keep (19,608 pages), and were still refused.
- **A pointer that leads nowhere.** I and K have none in the grids, cells, tiles, tries,
  street runs, POI tiles or POI road links.
- **Sector or block alignment.** The factory breaks every alignment tried.
- **The root's unexplained word** `0x9A955A96`. OpenCarin reads it as packed yes/no fields
  before an optional block address (here the licensing root). It isn't a checksum.

What remains is an **untested idea**: the unit keeps addresses from the previous disc (saved
destination, last position) and reads them on the new one. A rebuild has the same disc
identity as the original, so the unit has no reason to drop them.

- For: at the factory address of that town's house numbers, all seven refused discs have
  something else. 2, 6, A, C, 7, 10 and 11 have the original data and loaded.
- For: 10, 11 and 12 went in after a mains power pull and loaded. B, D, E and G went in
  straight after a working disc and were refused.
- Against, or unexplained: 5, 12 and H don't have the data at that address either, and
  loaded. 12 went in cold; for 5 and H the order wasn't recorded.
- Against: B and D were refused again after the destination was cleared, though the photo
  shows a destination can come back.

To test it: pull mains power, then insert Fresh Start before any other disc. K has the six
errors above, so a refusal of K would be ambiguous.

**Since then:** Fresh Start was refused too. The unit does keep blocks from the last disc, and tells
discs apart by a number all of ours shared. It seems to keep them in flash, so a power pull clears
nothing and the order the discs went in isn't evidence: [doc 37](37_a_disc_needs_its_own_id.md).

## Fixed, and checked by

All six are fixed, in `carin_write` (1-4, 6) and `carin_search` (5). `tests/test_carin_build.py` covers
each, and each test was seen to fail with its fix removed. `tools/carin_research/check_rules.py`
has the rules, plus "house-number address is a house-number unit", which catches B.

## Second pass: everything else that differed

The first Fresh Start build was then compared with the factory again, on measures no earlier
doc had looked at. "First build" below is that disc.

### The roads weren't one network

On the factory every road can be driven to and from. Ours were thousands of loose pieces,
because each level kept only its own class of road and OSM changes class at awkward places.

| | Factory | First build | Now |
|---|---|---|---|
| Level 1 pieces | 1 | 1,223 | 1 |
| Level 2 pieces | 1 | 3,349 | 1 |
| Level 3 pieces | 4 (one holds 124,230 of 124,244 roads) | 39 | 1 |
| Roads that can't be both reached and left: street level | 166 of 1,161,715 | 22,163 | 418 of 734,186 |
| the same, levels 1 / 2 / 3 | 31 / 28 / 55 | 11,624 / 25,052 / 8,816 | 0 / 0 / 0 |

`carin_connect` joins each level up: it moves roads up from the finer level where a gap needs
filling, and moves loose scraps down. The street level takes in the lanes and cross-border
streets it needs. This is a likely cause of the search and route lock-ups on discs 10 and 12
(inferred, not proven). It doesn't explain a refusal at load: H had it and loaded.

The 418 left are cut off in OSM itself: French Island, gated estates, current roadworks.
Named ones stay on the map; unnamed scraps are left out.

### Other differences, now fixed

| What | Factory | First build |
|---|---|---|
| Car ferries (class 0x030E/0x830E, group 0) | Melbourne to Devonport | none, so Tasmania and islands were cut off. 63 added by `extract_ferries.py` |
| Header word 0x6C, compass correction | the magnetic declination of the place | Perth's 359 everywhere |
| Roundabouts, form in road +0x11 | always 0xB or 0xC, junction type 5 or 6 | form 4 and slip-road forms, type 0 |
| Longest road | 65,496 m | 268 roads clamped at 65,535 |
| Roads of no length | none | 7 |
| Two junctions at one point but not joined | none on a road | about 30, now moved 1-3 m apart |
| Minor country roads, speed class | 0x0B or 0x11 | up to 0x1B |
| Road type flipping between town and country | runs of 1 km and more | every 1.5 km, which cut level 1 into 9,790 extra pieces (factory 4,202) |
| Tables' order on the disc | place search first, each level's cells ahead of its tiles | grid cells first |
| Largest place-search trie unit | 1,536 bytes | 4,608 |
| Country record's POI lists | international airports and three others | empty. Now the airports |
| Level-2 tiles with no level-1 tile above | 27 | 485, now 29 |
| Airports | at the terminal | mostly missing: OSM marks the middle of the airfield, over 150 m from any road. `extract_airports.py` supplies the terminals |

### Size limits

The seven excesses of the first build are gone: `carin_envelope.py` reports none. Zoomed-out
curves are drawn more plainly (83, 42 and 26 m on levels 1, 2 and 3), tiles are cut to the
factory's largest road, shape, neighbour and byte counts, and in the one grid cell over inner
Melbourne 5,831 unnamed local road segments are left out. No named street was removed.

### Checked, and already the same

Grid structure, sub-grid sizes, empty cells, trie structure, header words 0x60-0x68 (within
what the factory shows), node flags, group tables.

## Known differences left as they are

Fresh Start has no junction type 9, brand lists, banned turns, house numbers or bridge and tunnel
marks, puts every place on the left of its road, and misses Brisbane Airport and the service
centres only a car park leads to. All but the bridge and tunnel marks came later:
[doc 35](35_turns_numbers_brands.md), which also has two faults Fresh Start still has.

## Fresh Start (disc L)

`fresh_start_victoria.iso`: Victoria, OSM POIs, every grid in its factory slot, OSM data of
26 Dec 2026. Not tested in a car.

Built with every option:

```
python -m openlion.carin_build 1-control-factory.iso fresh_start_victoria.iso --states VIC \
  --roads roads2_AU.pickle --boundaries boundaries4_AU.pickle --pois pois2_AU.pickle \
  --ferries ferries_AU.pickle --airports airports_AU.pickle
```

- SHA-256 `c435e7a53f3771a1600d094165c67ad9e274dc4d552b0b3776445295ae85634b`.
- `carin_envelope.py`: nothing over the factory. Fullest street tile 24,576 bytes (factory
  24,576), busiest street grid cell 264 tiles (267).
- `check_rules.py`: every rule the factory passes at 100% passes at 100%.
- `carin_check.py`: 31,574 units, 0 problems. No pointer leads nowhere.
- Root, start-up units, background, licensing and the other 11 files are identical to the
  factory; same size.
- 87,795 POIs and 79 airports in the national list. 23 POIs are on roads that can't be both
  reached and left (factory: 33).
- Filler: 207 units of table 0x05 fill the spare room. Disc 6 has 642 and works; H has 208
  and loaded.
