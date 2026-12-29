# 37. A disc needs its own ID

Fresh Start (`fresh_start_victoria.iso`) was refused at load on 29 Dec 2026: "wrong or defect media",
like D, E, G, I and K. This went back to how the unit recognises a disc.

**Found:** every disc we have made says it is the original. The unit keeps map blocks from the last
disc through a disc change and a power-off, and reuses them when the next disc has the same ID.
**Not yet proven:** that this is why our discs are refused. That needs a car.

## What the unit's code does

Read in BMW's RoadRunner build (see [doc 36](36_the_units_own_code.md)), not Holden's.

| Step | Where |
|---|---|
| Opens the bibliography file the volume descriptor names (ours: `BIBLIOGR`) and reads the number after `CD-ID` | `dbd` 0x244C |
| Same number as the last disc: "known disc". Another number: "changed disc" | `dbd` 0xFC8 |
| At power-off, saves its block cache, with the number beside it | `db_con` 0x90C4, 0x953C |
| At power-on, compares the two numbers and puts the cache back if they match | `db_con` 0x68F8, 0x691C |

`BIBLIOGR` is plain text: `CD-ID  11175`, `DB-CA-REL  27`, `BSW-CA-REL 10`. VDO gave each edition its
own number. All 26 of our images up to Fresh Start 2 have 11175. The number isn't in the licensing
files as text, and nothing in BMW's build uses it for licensing; Holden's may differ.

A block is found by its place on the disc. On a disc with the original's number, the unit can be
handed the original's block from a place where ours has something else.

## Does it fit the discs already tried?

The original's blocks around the car and its saved destination, 64
in all, were laid over each disc, a random part of them at a time, 30 times. The unit's own lookup
then went from the root to the street tiles and the blocks they link to.

| Disc | Clashes in 30 | In the car |
|---|---|---|
| 1, 2, 6, A, C | 0 | worked |
| B (original, one index moved) | 3 | refused |
| D, E | 22 | refused |
| H | 27 | loaded, then a media error on opening Map |
| I, K, Fresh Start | 27 | refused |
| 3, 5, 7, 10, 12, G | 30 | refused or broken; their grids are wrong without any old blocks |
| 4, 11 | 0 | failed for reasons already known (licence files, index past the licence) |

Every disc that worked can't clash, because its blocks are where the original's are. That is also
why those tests never showed the problem. It isn't proof: a rebuilt map moves blocks, so *any* fault
in our map would split the discs nearly the same way.

What separates this from a fault in the map is the order the discs went in:

- 10, 11 and 12 went in after a mains power pull, and loaded.
- B, D, E and G went in straight after a working disc, and were refused. G has the same grid fault as
  7, 10 and 12, which loaded.

Not known: whether Holden's unit keeps its cache in memory that a power pull clears, and whether
Fresh Start went in cold. If it did, and a power pull clears the cache, this isn't the cause.

## Each disc now gets a number

Fresh Start 3 is the first: 30086 for VIC and TAS. The unit's own code reads it and calls it a
"changed disc". The next test is that disc, put in straight after the original; only if it's refused,
again after a power pull.

`carin_iso.with_own_id` replaces the five digits, and nothing else on the disc. The number comes from
the map itself, so a rebuilt map, or another state's disc, always looks like a different disc. That
matters between our own discs too: swapping VIC for NSW would mix them in the same way. It stays
between 20000 and 32767: five digits as on the original, and the unit compares it as a signed 16 bits.

`carin_probe` discs get one as well, so they are no longer byte for byte the discs of doc 30.
