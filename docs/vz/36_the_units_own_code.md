# 36. Our discs run through the unit's own code

**Since then:** the car results below come from discs whose signature no longer fitted ([doc 43](43_what_the_discs_signature_covers.md)),
so they don't show what the unit makes of our streets.

There is no program on the disc to check a map with. VDO's firmware for BMW's RoadRunner unit
reads the same family of database, and [OpenCarin](https://github.com/fdemusso/OpenCarin) has an emulator
that runs single functions of it. `V_2_RR_0101`, file `bsw2`, was run on the original disc, on
the discs with a known result in a car, and on ours.

It is BMW's build, not Holden's. Two things are translated on the way in: the compression codes
(0x0E and 0x0F are 1 and 2 there), and addresses, which count half sectors (256 bytes) on our disc
and whole ones there. **The original disc is the judge**: a check counts only if it comes out right
on the original.

## What each check says about discs tried in a car

| Check | Unit's code | Original | Work in the car: 6, A | No streets, froze in search: 7, 10, 12 |
|---|---|---|---|---|
| **A position to its tile, all five grids** | `rpmod` 0x63B3C | 100% | 100% | **over 80% wrong** on every road grid |
| Unpack every block | `db_pub` 0x2A48 | right | - | right (12) |
| Read every road | `dbq` 0xFC28, `rpmod` 0x1FD80, 0x4E02C | right | - | right (12) |
| Step from road to road | `rpmod` 0x47188, 0x4757C, 0x357D4 | right | - | right (12) |
| Type names in | `dbq` 0x26D44 | right | - | right (7, 12) |

So only the first check tells a disc that fails from one that works. The other four passing is
no sign that a disc won't freeze.

## The map grid: why 5, 7, 10 and 12 had no streets

The root has the address of a grid's first unit only. The unit works out the rest:

- bytes in a grid unit = page count in that address x 512;
- cells in a grid unit = (bytes - 16) / 4: 6,140 for the original's 48 pages;
- cell `i` is in unit `i / cells`, at first unit + `i / cells` x bytes.

Discs 5, 7, 10, 12 and G had their grids compressed and packed into 1-10 pages each, still with
6,140 cells. The unit then looked in the wrong place for nearly every cell, found nothing there, or
took some other block for a cell. That fits what was seen: no roads below 1 km on 7, 10 and 12, a
blank map on 5, and lock-ups in search on 7, 10 and 12. Measured: the lookup fails. Inferred: that
this is what locked them up.

From H on, the grids are in the original's own slots and the lookup is right. `check_rules.py` now
has the rule, and `test_carin_build` holds the builder to it.

It does **not** explain the discs refused at load: the lookup is right on B, D, E, H, I and K.

## Points on a road

The guidance reader (`dbq` 0xFC28) counts a road's points, both ends included, in **one byte**, and
hands over all of them whatever the count says: 511 points go out marked as 255. The original's
longest roads stop at exactly 253 between the ends. Its other levels are plainer still:

| Level | Original's most | `fresh_start_victoria` | Fresh Start 3 |
|---|---|---|---|
| Street | 253 (98 in unpacked tiles) | over 253 on 73 roads | 253 |
| 1 / 2 / 3 | 67 / 54 / 34 | 126 / 218 / 181 | 67 / 54 / 34 at most |

Docs 31 and 33 gave the limits in bytes, six times too high, so `check_rules.py` let them through.
Whether a wrong count ever froze a unit isn't known.

## Main roads open both ways

- The route planner works **backwards**, from the destination to the car.
- It turns a car round only at a real dead end, where no other street of any size meets the road.
  The mark for that, node flags 0x0100, counts every street, on the zoomed-out levels too. Where
  a main road merely runs into lesser streets it doesn't turn. We had assumed it did.
- Often half of a roundabout was missing, or the only place to turn at the end of a road, so whole
  main roads could be driven into and not out of.
- Banned turns are obeyed exactly as we write them: none ignored, none made up.

Main-road directions that can't be both reached and left on their level, as the unit turns:

| Level | Original | `fresh_start_victoria` | Fresh Start 3 (VIC, TAS) |
|---|---|---|---|
| 1 | 0.81%, 951 km | 7.83%, 45,688 km | 1.33%, 69 km |
| 2 | 0.62%, 920 km | 4.71%, 17,808 km | 1.19%, 105 km |
| 3 | 0.71%, 1,792 km | 0.78%, 1,831 km | 0.52%, 103 km |

Ours are more in number and far less in length: what is left is stretches of about 90 m that would
take more lesser street than they are worth.

`join_turns` works from the far end of a cut-off road inwards. Judged a stretch at a time from the
near end, the first 300 m of a 440 km outback road looked like a scrap, and dropping it cut off the
rest. It runs again after `join_streets`, because a lane added at a dead end stops the unit turning
round there.

## Fresh Start 3 through all of it

Each of the three discs: every block unpacks; 12,000 of 12,000 positions lead to the right tile;
218,000 to 250,000 names typed in, all found; over 76,000 roads read; tens of thousands of steps from
road to road, each junction right and every banned turn obeyed. None has been in a car.

## Drawing the map: Fresh Start 3 draws (29 Dec 2026)

Fresh Start 3 loaded in the car, but its map stayed blank at 200 m. So the map requests were run too, on
VDO's code for BMW's Mk3, a CD unit (`Mk3_0103_BMWC01S`, `bsw` for the navigation half, `usw` for the
screen half). `static_map` (screen) never reads the disc: it asks `dbq` (navigation) for each layer
and draws the answer. `dbq` was run with its own position maths, `lib_coord`. Ours are only the disc
reading, the unpacking, and turning addresses and 512-byte pages into that unit's.

| Request | What it gets | Where in `dbq` |
|---|---|---|
| 0x1BB | Streets, with names, lengths and classes | 0x9694 |
| 0x1C6 | Land, water and the zoomed-out roads, from the picture tiles (tables 0x14-0x16, 0x1C-0x1E) | 0x5E34 |
| 0x1BE, 0x1B9 | Kinds of place in view, then their icons | 0xAD48, 0x6F74 |

| Disc | Streets, zoomed in | In the car |
|---|---|---|
| Original, 6, C | every spot right | works |
| 5, 7, 12 | **none at any spot with streets**: it looks where nothing is | blank (5), no roads below 1 km (7, 12) |
| 11 | every spot right | no roads below 1 km: the drive can't read past the licence data, which this can't show |
| H | every spot right, icons too | media error on opening Map |
| K | every spot right | refused at load |
| **Fresh Start 3** | **every spot right (412), icons and ground too (150)** | **loads, blank at 200 m** |

In the car's suburb, painted from the unit's answers, Fresh Start 3 gives a complete street map that
matches the original's. The screen half takes its memory in small pieces as it needs them, and the
answers on Fresh Start 3 are about the original's size at the zooms tried, so no limit was found there.

- **What it rules out**, as far as BMW's code goes: our streets, icons, names and index being unreadable.
- **What it can't show:** Holden's own version, C-IQ, the car's position, and the real drive reading a
  burned disc. H passes here and failed in the car, so passing isn't proof.
- The picture tiles on Fresh Start 3 are the original's, and give the same answers. If the Map is blank
  when zoomed right out as well, our streets aren't the reason.
- Proved able to fail: 5, 7 and 12 fail, and so does Fresh Start 3 with its places' links to other
  blocks deliberately spoiled.

**Found on the way:** the unit hands over a flag (value 4 in the last flag byte) with every road of form 0
(motorway) on the original, 476 of 476 looked at, and with none of ours (0 of 614). Read straight from the original it is
bit 0x04 of the road's attribute word: on all 8,140 street-level motorway roads, and on none of the other
1,153,575. The builder now sets it by the same rule, and `check_rules.py` checks it (786,535 of 786,535 roads on a
new VIC and TAS build; 778,644 on the map of #3 and #4).
No sign that it matters for the blank map.

## Not covered

- Holden's own firmware, voice, place search by category, a whole route.
- The original's packed street tiles (BMW's version of that packing differs; ours has none).
- What a unit does with a disc at load: see [doc 37](37_a_disc_needs_its_own_id.md).
