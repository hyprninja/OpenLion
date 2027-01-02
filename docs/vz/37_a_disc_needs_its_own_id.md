# 37. The disc's ID, and what the unit remembers

**Settled, 30 Dec 2026:** the number in `BIBLIOGR` is signed, so a disc with another number has a signature that doesn't fit
([doc 43](43_what_the_discs_signature_covers.md)). Builds keep the number of the disc they are made from.

**Since then:** the PC5400's own V9.80 code keeps the blocks in RAM only, so a power cut clears them, and Fresh Start 3's blank map
is what it shows when it takes the original's index for ours ([doc 41](41_reading_the_firmware_for_what_is_left.md)).

Fresh Start (`fresh_start_victoria.iso`) was refused at load on 29 Dec 2026: "wrong or defect media",
like D, E, G, I and K. This went back to how the unit recognises a disc.

**Found:** every disc we have made says it is the original. The unit keeps map blocks from the last
disc through a disc change and a power-off, and reuses them when the next disc has the same ID. It
does the same with the last route. BMW's build keeps both in flash, so they outlast a mains power pull.
**Not proven:** that this is why our discs are refused, or that Holden's unit does the same.
**Tried:** the same map loaded with the original's number (#3) and was refused with its own (#4). An own
number is not the cure; see [#4 was refused](#4-was-refused-29-dec-2026).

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

BMW's Mk3, a CD unit, does the same (`dbd` 0xBE0-0x11F0): the number comes from `CD-ID` in `BIBLIOGR` and
nowhere else, and is compared with the one it saved. Another number is "New map CD", not an error. So on
BMW's units Fresh Start 4 would not be refused for its number, nor for the old number left in the header.
Whether Holden's compares them is still not known.

If Holden's works the same way, a refusal at load comes from something the unit remembers, from an
address that sends the drive somewhere it can't read, or from the burned disc itself. No disc
known to be good has been tried since November, and no burned disc has been read back and
compared with its image.

## C-IQ: could a new number need a new code?

Holden's unit is a C-IQ one. BMW's, whose code is quoted above, isn't, so it can't show this part.

- Holden's bulletin TL0658-0404 (May 2004, [holden.wiki](https://holden.wiki/docs/gmh_sip1/service%20communications/2004/04techlines/),
  PDF page 38) says that when a C-IQ map disc goes into a PC5400 "for the first time", a code to
  activate the map data is required, from Siemens VDO. The PC5400 replaced the PC5100 in cars built
  from 23 January 2004; our disc's map was built the day before.
- European owners [describe the code](https://www.naviboard.de/index.php?thread/2088065/) as tied to
  one unit and one map edition. The [MS 5400 manual](https://www.manualslib.com/manual/366102/Vdo-Ms-5400.html?page=12)
  says that without one there is only a 1000 km map and no guidance.

The tester's C-IQ screens (29 Dec 2026) make this less likely. The disc is shown as "CD AUS 2004/1", and
the active products as "47041, Australia Whereis" and "47041, Australia C-IQ Information". 47041 is the
map edition. On the disc it appears as text in `ABSTRACT` and in the map's description block (0x13),
and nowhere readable next to `CD-ID` 11175; the unit may well take it from the encrypted `DAYTON`. Our
discs keep all of those unchanged. Not ruled out: that `DAYTON` also holds 11175 and the unit compares
the two. The three state discs built last (30086 for VIC and TAS) have a new number. The VIC and TAS one was refused
with a media error, and no request for a code was reported.

C-IQ doesn't explain the refusals. Every disc, loaded or refused, had the original's number and its
licensing files byte for byte (disc 4 apart), and H, 5, 7, 10 and 12 loaded with a rebuilt map.

## The error log, and a lock-up (29 Dec 2026)

Holden's VZ manual, [section 12L](https://holden.wiki/docs/gmh_sip1/service%20information/my05vz/sect12/v05_12l)
(3.1 and 3.5): Settings > System Information > Diagnosis Menu, code 6330, then Read Error.

The unit is a PC5400/00, hardware 0109, software 0910, language 0520, made in week 36 of 2004. The
tester started with the original, then put in Fresh Start (refused), then the original again:

- **The original locked the unit up.** It worked again after the power was pulled.
- The two photos of the error log are the same: code 1, 4 times, "HW failure". This says nothing yet
  about the refusal. The log gives no dates, so the 4 may include earlier discs, Fresh Start's first
  refusal that morning among them, and which photo was taken when isn't confirmed. A
  [Dutch owner](http://www.navigatiehelpsite.nl/forum/vaste-vdo-dayton-systemen/vdo-ms3200-t14790.html)
  of another C-IQ unit had the same entry, put down there to a likely read problem.

The lock-up is what the shared number predicts in reverse: the original goes in, has the same number as
Fresh Start, and gets Fresh Start's blocks. Tried with the unit's own lookup, 30 random parts of the
earlier disc's blocks laid over the original:

| In before the original | Clashes in 30 |
|---|---|
| 1, 2, 6, A, C | 0 |
| B | 14 |
| I | 27 |
| K, Fresh Start | 28 |
| H | 29 |

It also means Fresh Start probably got far enough for its map to be read. The power pull fits too: BMW's
unit writes its memory to flash at a normal power-off, so pulling the plug leaves the older copy, made
with the original in.

It isn't proof. A unit left in a bad state by any refused disc could also lock up on the next one. Whether
the original locked up after the earlier refused discs isn't recorded.

## #3 loaded (29 Dec 2026)

`fresh_start_3_factory_id_vic_tas` went in with **no media error and no lock-up**. Map opened, but at the
200 m scale it stayed blank, with the position marker and an hourglass that never stopped. #4 hasn't been
tried. Not known: whether the power was pulled first, how long it was left, and what other scales show.

So a rebuilt disc with the original's number can load. Fresh Start, with the same number, was refused
twice. Between the two are the later map corrections, a different burn, and whatever the unit held in
memory. Which of them mattered isn't known.

The blank map is the same picture as disc 5's, whose street index was unusable. #3's isn't: read with the
unit's own lookup, the area around the car has every index, tile and linked block, at 0.5, 1 and 3 km.
With parts of the original's blocks laid over it, it fails in 27 to 29 of 30 tries.

BMW's unit does notice such a clash. `db_bh_read` 0x1790 compares each start-up block's own address and
size with what was asked for, and returns 5 if they differ; `db_con` 0x4370 makes the same comparison. Run on
#3, that check passes #3's own blocks, and refuses 1,489 of 1,500 of the original's street tile and index
addresses. How Holden's unit then behaves (an endless wait, or a media error) isn't known. An address
left over from the original would look to it like a disc it can't read.

## #4 was refused (29 Dec 2026)

`fresh_start_4_new_id_vic_tas`: media error, no Navigation or Map option. No request for a code was reported.
Its map is #3's byte for byte, and #3 had loaded.

**The test had a fault.** The original's number is on the disc in four places, and the builder's `with_own_id` (since removed) changed one:

| Where | Text | On #4 |
|---|---|---|
| Disc header (sector 16), system identifier | `MAPCD_11175_EHV` | still 11175 |
| Its copy in sector 17 | `MAPCD_11175_EHV` | still 11175 |
| `ABSTRACT`, "CD number" | `MAPCD_11175_EHV` | still 11175 |
| `BIBLIOGR` | `CD-ID  11175` | 30086 |

BMW's `dbd` checks the volume identifier (`NAV_DB` or `CARIN`), not the system identifier, so it wouldn't notice.
Holden's may. The encrypted `DAYTON` may hold the number as well.

What could have refused #4, none of it shown:

- **The number**: a mismatch with the header or `DAYTON`, or any number the unit doesn't know.
- **The burn**: neither disc has been compared with its image.
- **Our map**: with a new number BMW's unit throws its leftovers away and reads everything afresh. If Holden's
  does too, leftovers can't be what refused #4, and a fault in our map or its burn could be.
- **The unit's state**: which disc was in before #4, and whether the power was pulled, isn't known.

What it does settle: an own number isn't enough for our disc to be accepted. #3 going in again tells more
than another new number would: if #3 is now refused too, the number isn't what separated them.

## Keeping the number: could leftovers be made harmless?

VDO no longer issues C-IQ codes, so if a new number did ask for one, there would be no way
back. That makes a disc that keeps 11175 and survives leftovers worth more than one with a new number.

Trying #3 at a town far from home doesn't avoid the leftovers. With the original's blocks for the car's area and
its saved destination held, all ten other towns tried in Victoria and Tasmania fail too (12 or 13 of 13 tries), because
the index pages at the top cover everywhere.

Those pages could match the original's. Measured on #3 against the original:

- All 23 index pages (0x08) are at the original's addresses already, and all 91,427 entries are filled on both.
- The entries lead to 4,893 area lists (0x09) on the original and 7,836 on ours. 4,218 of the original's
  match one of ours that fits in its space. 3 match one that is too big.
- 672 of the original's lists, one page each, stand for several of ours (33 at worst) and would need them merged.

If every list kept the original's address, the index pages would be the original's byte for byte, and only the
lists and tiles of places the unit had already shown could be wrong. Not built. Places already shown, home
above all, would still need an answer.

## The test with a new number, as planned

Two discs with exactly the same map, differing only in the five digits of `CD-ID`:

- **#3**, `fresh_start_3_factory_id_vic_tas`: the original's 11175.
- **#4**, `fresh_start_4_new_id_vic_tas`: 30086. This is the disc [doc 35](35_turns_numbers_brands.md) and
  [doc 36](36_the_units_own_code.md) call `fresh_start_3_vic_tas`, renamed.

In the car, after the original: #3, #4, #3, #4, original. Done so far: #3 once (loaded, blank map), #4 once (refused).

| Step | If the shared number is the cause | If it isn't |
|---|---|---|
| #3 after the original | refused, as Fresh Start was | same result as #4 |
| #4 after #3 | loads, or asks for a C-IQ code | same result as #3 |
| #3 after #4 | loads | same result as the first time |
| Original after #4 | works, no lock-up | may lock up |

One result alone doesn't settle it: #3 refused with a software error could be the number or our map.
#3 refused **and** #4 accepted points to the number or a bad burn of #3; #3 then loading after #4 rules out
the burn. If #3 loads straight after the original, the
number isn't needed, and what stopped Fresh Start was its map (since corrected) or its burn.

Not known: whether a disc with another number can disturb the original's activation.

## How a disc gets its number

Every disc keeps the original's 11175 in all four places: `carin_build` and `carin_probe` replace `carindb`
and leave the other files' contents alone. `check_rules.py` checks all four; #4 fails it, the original and #3 pass.

For one day, 29 December, the builder gave each map its own number (`with_own_id`). That went after #3 loaded and #4
didn't. One try each doesn't prove the number was the reason, but it is the only planned difference between them.

The cost: if Holden's unit keeps blocks the way BMW's does, two of our own discs (VIC and NSW, or an old
build and a new one) can be mixed up with each other as well as with the original. Nothing handles that yet.

A VIC and TAS disc built this way (29 December, not in a car) differs from #3 in three things only: the motorway
mark on 7,891 street-level roads ([doc 36](36_the_units_own_code.md)), six blocks packed or not packed because
one now saves a page and another doesn't, and the addresses and empty filler that shift with them. Every other
file is the original's, byte for byte.
