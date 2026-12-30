# 38. What other CARiN projects have learned

29 December 2026: the four forks of OpenCarin, its issues and pull requests, and the other projects they led to.
"Measured" below means tried on our original and on a new VIC and TAS build.

## The projects

| Project | What it adds |
|---|---|
| [OpenCarin](https://github.com/fdemusso/OpenCarin) forks: electricduck, dmcallejo, Tintom1, lugovskovp | Nearly all of it is in the main project already. What isn't: a note on CDs, U-turn bans and one reading of traffic flags (partly taken up) |
| [daglitch/CARiN_P38](https://github.com/daglitch/CARiN_P38) (MIT) | Builds OSM discs for a Range Rover CD unit, DB-REL 26 (ours is 27). No car result published as of 6 December |
| [lycanananas/carin6000-emu](https://github.com/lycanananas/carin6000-emu) | Emulates a whole Renault CARiN unit running its own software, and builds OSM discs for it. Needs Renault's software disc, which it doesn't include |
| [domints/carin6000-emu](https://github.com/domints/carin6000-emu) | A fork that starts on two later Opel units (DVD90, CD70). Not finished |

## Found wrong on our discs, now fixed: zoomed-out lengths and bearings

carin6000-emu's router moves between zoom levels by finding the same junction and a road leaving it with exactly
the same stored bearing. Without one, no route was found. When it goes back down to the streets, it needs the length of a
zoomed-out road to be the exact sum of the street-level lengths; 1-2 m off on 7% of roads stopped a route part-way.

Measured on 5,000 roads per level for lengths and all of them for bearings. "Before" and "after" are the same
Victoria and Tasmania map, built either side of the fix:

| | Original | Before | After |
|---|---|---|---|
| Length is the shortest street way's: level 3 / 2 / 1 | 98% / 97% / 98% | 88% / 83% / 81% | 98% / 96% / 97% |
| No street way of that length leaves and arrives with those bearings, of 15,000 | 0 | 1,932 | 0 |
| Bearing exists on the street-level junction (three levels) | 453,622 of 453,622 | 572,192 of 574,340 | 574,340 of 574,340 |

The first row never reaches 100%, even on the original: a road isn't always the shortest way between its ends. The
second row looks for any way. It gave up on 4 roads of the original, 136 before and 1 after, where there were too many ways.

Cause: the builder joined the streets' lines, cut the result to the zoomed-out tiles and measured it afresh. Lengths were
rounded once instead of per street road. Bearings were taken from a longer first stretch, because a street road is
cut at more tile edges, and each cut point moves onto the grid.

Now a zoomed-out road is put together from the finished street pieces: it takes the sum of their lengths, the first one's
bearing and the last one's. `check_rules.py` checks both. No street road changed, and no zoomed-out length by more than 65 m.

It concerns routes, not the blank map: nothing in the drawing code reads either (doc 36). Whether Holden's router
is as strict isn't known, and no disc with the fix has been in a car.

## A unit upset by home-made discs

electricduck ran home-made discs on a Renault CNI1, as far as the notes show all with one original's number. On 1 October 2026 they
[wrote](https://github.com/fdemusso/OpenCarin/pull/32) that after some bad data the unit was "rather unusable with
anything but the original 1999 CD", that they believe it caches, and that it was unplugged to clear it. No update since.

That is the pattern [doc 37](37_a_disc_needs_its_own_id.md) looks for: a unit that keeps something from a bad disc, then
fails on later ones with the same number while the original still works. It's one owner's belief about another model,
not proof for Holden's.

## A blank map with a cause

A carin6000-emu disc with about 1,000 small background tiles in one index cell came up with no background at 500 m and 1 km.
The unit read the index and never read a tile. Its index blocks were 6-9 units of 2,048 bytes; the original's largest was 5.

Measured: not our case. Our biggest index block (0x09) is 8,704 bytes and the original's 9,728; our fullest street cell
has 265 tiles and the original's 267.

## Checked, and fine on our discs

- Every junction of a zoomed-out tile is in the child tile its grid names; no child is smaller than a grid cell;
  each slot's tile covers the middle of the cell. 100% on both.
- Names end in a zero byte even where a packed block ends early. 100% on both.
- The CNI1's two ordering rules, whose breach crashed it whenever the map loaded: already in `check_rules.py`.

## Useful to know

- The CNI1 refuses an ordinary ISO burn: its CDs use another sector format (Mode 2, CD-i Bridge). Ours doesn't mind:
  disc 1, an ordinary copy of the original, works.
- On the CNI1 a disc with one edition's `BIBLIOGR` around another edition's database works fully.
- carin6000-emu reads the street header words 0x60, 0x64 and 0x68 as travel time to each zoomed-out level. Measured on our
  original, distance fits better than time (rank correlation 0.52-0.61 against 0.34-0.46), so the formula is still open.
- In [issue 52](https://github.com/fdemusso/OpenCarin/issues/52) (20 December) the author of NavCoder offers copies of map CDs from
  a few countries outside Europe and the US. Which ones isn't said. A second Australian edition would show what VDO itself
  changes between two discs for the same unit.
