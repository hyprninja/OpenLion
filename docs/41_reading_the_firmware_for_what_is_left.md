# 41. Reading the firmware for what is left

The PC5400's V9.80 programs that load, read, search and route over the map disc were read and run against the four genuine discs
and ours (30 December 2026), looking for anything the unit expects that our discs don't give it. The tester's unit reports
software 0910, which we don't have. So this says what V9.80 does. That his unit does the same is an inference.

## What was wrong

| | What the unit does with it | Discs | Now |
|---|---|---|---|
| The unit can take the last disc's blocks for ours | `db_con` keeps its block memory when the next disc has the same `CD-ID`, and gives a block back when its address and size match. With only the original's index remembered, H, Fresh Start 3 and Fresh Start 6 draw no streets and show no error | all of ours | no block of ours has the address and size of one of the original's, except 18 index blocks whose place is fixed. For those the power has to be cut between discs |
| Unnamed roads were in no place, state or country: about 1 road in 10 | the route planner takes such a road as being in another country; the count of its names works out as over 100 junk names. V9.80 stops at the empty name first | all | a road takes its own suburb, else the nearest road's, else the state |
| Traffic messages' places pointed at the original's street tiles | the map reader follows the address. On our V14 it asked for a block that isn't there in 272 of 496 tries, and crashed in 94 | V14, V19 | the addresses are cleared, as they are for 1,207 of the genuine V14's 5,262 places. 8,254 tries, no problem |
| Empty squares of the V12 grid had sub-squares that don't divide the square | near the edge the unit reads past the end of the list | V12 | an empty square is a zero, as on the genuine later discs |
| Two of three points of interest had no street | shown without one | all | they take their road's name, as on the genuine discs |

### The block memory

It is in RAM only: `db_con` writes nothing to flash in V9.80, unlike BMW's build ([doc 37](37_a_disc_needs_its_own_id.md)). A power
cut clears it and a disc change doesn't. The last destination and route are in flash (`rpmod`) and survive both.

What it explains: Fresh Start 3's blank map, with no error, after a live change from the original. What it doesn't: disc 11.

So a fair test in the car is: with the original in, cancel guidance and clear the destination, eject, cut the power for about a
minute with no disc in, then insert the new disc. The same when going back, and between any two of ours.

## What was run

`mine/` is the working folder for the firmware, outside the repository.

- **Every request the map reader answers** (`dbq`, about 100 kinds), with inputs taken from the disc itself: a real street's names,
  a real road, a map rectangle, a kind of place, a traffic place. Genuine and ours give the same kinds of answer. What differs is
  what is on the map, like whether a suburb has a pub.
- **Finding an address again by its names**, which a saved destination needs when the disc changes: no problem on the original, V14 and
  two of ours. A street is found for 81 to 90 of 100 spots on ours, 37 to 54 on the genuine discs. The rest are streets that the
  search doesn't list, mostly route numbers, and the answer is "not found".
- **The kept blocks.** Everything carried over from the genuine disc was searched for addresses of blocks we replaced. All tables were
  read in full except the background shapes (0x14 to 0x16), where at least one block in eight was on V12, V14 and V19. Only the traffic
  places (0x17) had any.
- **Every field of every record type** compared across the four genuine discs and ours: where each pointer leads and which values occur.
- **The answers guidance and positioning work from** (0xC8, 0xC9, 0xDB, 0xD5) at the busiest tiles: road shapes, surroundings and
  the roads near the car are no bigger on ours than on the genuine discs. The longest road (255 points, 2,092 bytes) and the biggest
  junction (8 roads) are the same.

## Left as it is

Known differences from the genuine discs that the code handles:

- A place is a suburb on ours. On the genuine discs it is a city or region, with the suburb as the street's second name. So
  "melbourne" lists only the streets of the suburb of that name, and a route list on ours splits at every suburb.
- No bridge and tunnel marks on bend points, no second names or route numbers in the street search, no postcodes for points of interest.
- Traffic messages show their place but aren't tied to roads.

## Not covered

- Software 0910. A pass on V9.80 has been followed by a failure in the car before.
- `gd_man`, `gd_bjl` (guidance), `mm`, `dp` (positioning): not read through. They don't read the disc; what they are given was compared.
- The screen, voice, GPS and licensing programs.
- Four requests that need inputs we couldn't make up (0xE6, 0xED, 0xEF, 0x1F4): they stop the same way on the genuine discs.
- The drive: a burned disc read by a worn laser isn't in an emulator.

## In the tools

- `carin_check.py`: a traffic place points at a street tile that is there, or at none; a square is a whole number of sub-squares across.
- `check_rules.py`: every street road is in a place with a name (the original: all but 71 of 1,161,715).
- `carin_envelope.py`: blocks that could be taken for the original's.
