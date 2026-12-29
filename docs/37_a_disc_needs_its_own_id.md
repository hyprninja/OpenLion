# 37. A disc needs its own ID

Fresh Start (`fresh_start_victoria.iso`) was refused at load on 29 Dec 2026: "wrong or defect media",
like D, E, G, I and K. This went back to how the unit recognises a disc.

**Found:** every disc we have made says it is the original. The unit keeps map blocks from the last
disc through a disc change and a power-off, and reuses them when the next disc has the same ID.
**Not proven, and weaker than first thought:** that this is why our discs are refused. Fresh Start went
in first after a mains power pull and was refused anyway.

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

Against it: Fresh Start went in after a power pull, before any other disc, and was refused. If a power
pull clears the cache, this isn't the cause. BMW's build can keep the cache in memory or in flash (a
setting, `save_flash`); which one Holden's unit uses isn't known. 10, 11 and 12 loading cold may
only mean that their street index was unusable, so no street tile was reached.

## What can mark a disc as bad

In BMW's build only the program that watches the drive, `dbd`, ever does (0x86C). It checks that sector
16 can be read, the volume names (`NAV_DB`, `CARIN`), the release line in `BIBLIOGR`, and that a file
called `carindb` is listed. It doesn't open the map. This step can't be quite the same in Holden's unit:
BMW's looks for lines starting `DB-REL` or `BSW-REL`, and our disc has `DB-CA-REL` and `BSW-CA-REL`. All of that is the same on our working and refused
discs. The other programs contain the routine that sets the status, and none of them calls it.

If Holden's works the same way, a refusal at load comes from something the unit remembers, from an
address that sends the drive somewhere it can't read, or from the burned disc itself. No disc
known to be good has been tried since November, and no burned disc has been read back and
compared with its image.

## Each disc now gets a number

Fresh Start 3 is the first: 30086 for VIC and TAS. The unit's own code reads it and calls it a
"changed disc". Before burning it, three checks that need no new disc:

- Read the burned Fresh Start back on a computer and compare it with its image.
- Try a disc that worked in November (1, A or C). Refused now: the burning, the blanks or the drive.
- Put 12 or 7, which loaded cold, in straight after the original. Refused now: what the unit
  remembers decides it.

`carin_iso.with_own_id` replaces the five digits, and nothing else on the disc. The number comes from
the map itself, so a rebuilt map, or another state's disc, always looks like a different disc. That
matters between our own discs too: swapping VIC for NSW would mix them in the same way. It stays
between 20000 and 32767: five digits as on the original, and the unit compares it as a signed 16 bits.

`carin_probe` discs get one as well, so they are no longer byte for byte the discs of doc 30.
