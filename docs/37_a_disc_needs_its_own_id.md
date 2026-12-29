# 37. The disc's ID, and what the unit remembers

Fresh Start (`fresh_start_victoria.iso`) was refused at load on 29 Dec 2026: "wrong or defect media",
like D, E, G, I and K. This went back to how the unit recognises a disc.

**Found:** every disc we have made says it is the original. The unit keeps map blocks from the last
disc through a disc change and a power-off, and reuses them when the next disc has the same ID. It
does the same with the last route. BMW's build keeps both in flash, so they outlast a mains power pull.
**Not proven:** that this is why our discs are refused, or that Holden's unit does the same.

## What the unit's code does

Read in BMW's RoadRunner build (see [doc 36](36_the_units_own_code.md)), not Holden's.

| Step | Where |
|---|---|
| Opens the bibliography file the volume descriptor names (ours: `BIBLIOGR`) and reads the number after `CD-ID` | `dbd` 0x244C |
| Same number as the last disc: "known disc". Another number: "changed disc" | `dbd` 0xFC8 |
| At power-off, saves its block cache, with the number beside it | `db_con` 0x90C4, 0x953C |
| At power-on, compares the two numbers and puts the cache back if they match | `db_con` 0x68F8, 0x691C |
| Saves the last destination and route, with the disc's number at the top | `rpmod` 0x27B08, 0x27EC8 |
| At power-on, compares that number and reloads the route if it matches | `rpmod` 0x2739C, 0x27490 |

All of these files are in `/pm/compunit/nav/data/` (`db_info`, `db_sc_admin`, `rp_stat`, `rp_dest`,
`rp_rout`, `rp_tree`). `/pm` is the flash side: `taxi`'s `save_nvr` copies the memory-held settings to
`/pm/compunit/NVR2` as "ram->flashdir". The saved route is a list of 16-byte entries that each start
with a tile's address and a road number (written at `rpmod` 0x28A20, read back at 0x294DC). The number
match is the only check on them before they are used.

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

The saved route was checked the same way: the 105 map tiles (all four zoom levels) around the car
and its saved destination, by address, on every image. On 1, 2, 4, 6, 11, A, B and C all of them are
where the original has them. On every rebuild at least 94 of the 105 are somewhere else, mostly the
middle of another block.

What this does and doesn't explain:

- Fresh Start was refused after a mains power pull. That fits if the memory is in flash, as BMW's is.
- 10, 11 and 12 loaded after a power pull, and B, D, E and G were refused straight after a working disc.
  If the memory is in flash, that order means nothing. It was the best evidence for this idea.
- 5, 7, 10, 12 and H are as wrong as the refused discs, and loaded. On 5, 7, 10 and 12 the street index
  was unusable, so no street tile was reached. H has no such excuse; it failed on opening Map.
- B and D were refused after the destination was cleared. That counts against the saved route, though
  a cleared destination has been seen to come back ([doc 34](34_review_from_first_principles.md)).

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

## C-IQ: a new number probably needs a new code

Holden's unit is a C-IQ one. BMW's, whose code is quoted above, isn't, so it can't show this part.

- Holden's bulletin TL0658-0404 (May 2004, [holden.wiki](https://holden.wiki/docs/gmh_sip1/service%20communications/2004/04techlines/),
  PDF page 38) says that when a C-IQ map disc goes into a PC5400 "for the first time", a code to
  activate the map data is required, from Siemens VDO. The PC5400 replaced the PC5100 in cars built
  from 23 January 2004; our disc's map was built the day before.
- European owners [describe the code](https://www.naviboard.de/index.php?thread/2088065/) as tied to
  one unit and one map edition. The [MS 5400 manual](https://www.manualslib.com/manual/366102/Vdo-Ms-5400.html?page=12)
  says that without one there is only a 1000 km map and no guidance.

How the unit tells one edition from another isn't known. `CD-ID` is the obvious candidate, and if it
is that, a disc with its own number needs a code that can probably no longer be had. The three
Fresh Start 3 discs (30086 for VIC and TAS) are built that way. None has been in a car.

C-IQ doesn't explain the refusals. Every disc, loaded or refused, had the original's number and its
licensing files byte for byte (disc 4 apart), and H, 5, 7, 10 and 12 loaded with a rebuilt map.

## The unit keeps an error log

From Holden's VZ manual, [section 12L](https://holden.wiki/docs/gmh_sip1/service%20information/my05vz/sect12/v05_12l)
(3.1 and 3.5), which covers this unit: Settings > System Information > Diagnosis Menu, code 6330, then
Read Error. It lists each error, how often it happened, and whether it was software (SW) or hardware
(HW). Reading it before and after a refused disc goes in should show whether the drive failed to read
the disc. It has not been tried yet.

## What to test next

1. With no new disc: the error log before and after the burned Fresh Start is refused, and photos of
   the C-IQ and System Information screens with the original disc in.
2. Only then, and with the car's own activation code to hand: Fresh Start 3, then straight after it
   the already burned Fresh Start. In BMW's code a disc with another number makes the unit drop what
   it saved, so Fresh Start, with the original's number, would follow with nothing left over. If it
   then loads, the saved memory was very likely the cause.

Not known: whether a disc with another number can disturb the original's activation.

## How a disc gets its number

`carin_iso.with_own_id` replaces the five digits, and nothing else on the disc. The number comes from
the map itself, so a rebuilt map, or another state's disc, always looks like a different disc. That
matters between our own discs too: swapping VIC for NSW would mix them in the same way. It stays
between 20000 and 32767: five digits as on the original, and the unit compares it as a signed 16 bits.

`carin_probe` discs get one as well, so they are no longer byte for byte the discs of doc 30.
