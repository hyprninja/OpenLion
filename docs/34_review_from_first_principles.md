# Review from first principles (28 Dec 2026)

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
south of Western Australia, and one of them holds **Mount Barker**, the tester's saved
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

- For: at the factory address of Mount Barker's house numbers, all seven refused discs have
  something else. 2, 6, A, C, 7, 10 and 11 have the original data and loaded.
- For: 10, 11 and 12 went in after a mains power pull and loaded. B, D, E and G went in
  straight after a working disc and were refused.
- Against, or unexplained: 5, 12 and H don't have the data at that address either, and
  loaded. 12 went in cold; for 5 and H the order wasn't recorded.
- Against: B and D were refused again after the destination was cleared, though the photo
  shows a destination can come back.

To test it: pull mains power, then insert Fresh Start before any other disc. K has the six
errors above, so a refusal of K would be ambiguous.

## Fixed, and checked by

All six, in `carin_write` (1-4, 6) and `carin_search` (5). `tests/test_carin_build.py` covers
each, and each test was seen to fail with its fix removed. `tools/carin_research/check_rules.py`
has the rules, plus "house-number address is a house-number unit", which catches B.

## Known differences left as they are

- **Junction type** (road +0x11, low 4 bits). OpenCarin: 6 roundabout, 5 small roundabout, 9
  short link inside a junction. We write 0 (ordinary), so guidance won't announce a
  roundabout. Doc 31's "two 2-bit fields" is wrong.
- **Brand lists** (0x0C section 5) and the brand copy of each POI: we have none. OpenCarin
  found discs with none.
- **Side of road** in a POI's road link (0, 1 or 2): we write 0, as the factory does on 51%.
- **Forbidden turns** (s10), house numbers and ferries, as before.

## Fresh Start (disc L)

`fresh_start_victoria.iso`: K's recipe (Victoria, OSM POIs, every grid in its
factory slot) with the six fixes, from OSM data of 26 Dec 2026. Not tested in a car.

- `check_rules.py`: every rule the factory passes at 100% passes at 100%.
- `carin_check.py`: 31,304 units, 0 problems. No pointer leads nowhere.
- Root, start-up units, background, licensing and the other 11 files are identical to the
  factory; same size.
- `carin_envelope.py`: the same seven small excesses as K (the largest that matters: 276
  street tiles in the Melbourne CBD cell against 267).
