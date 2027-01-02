# 41. Reading the firmware for what is left

The PC5400's V9.80 programs that load, read, search and route over the map disc were read and run against the four genuine discs
and ours (30 December 2026), looking for anything the unit expects that our discs don't give it. The tester's unit reports
software 0910, which we don't have. So this says what V9.80 does. That his unit does the same is an inference.

**Since then:** the disc with everything below fixed, Fresh Start 9, was refused in the car the same day. The copy of the
original loaded every time. [Doc 42](42_every_difference_from_the_original.md) goes through what was still different.

## What was wrong

| | What the unit does with it | Discs | Now |
|---|---|---|---|
| The unit can take the last disc's blocks for ours | `db_con` keeps its block memory when the next disc has the same `CD-ID`, and gives a block back when its address and size match. With only the original's index remembered, H, Fresh Start 3 and Fresh Start 6 draw no streets and show no error | all of ours | no block of ours has the address and size of one of the original's, except 18 index blocks whose place is fixed. For those the power has to be cut between discs |
| Unnamed roads were in no place, state or country: about 1 road in 10 | the route planner takes such a road as being in another country; the count of its names works out as over 100 junk names. V9.80 stops at the empty name first | all | a road takes its own suburb, else the nearest road's, else the state |
| Traffic messages' places pointed at the original's street tiles | the map reader follows the address. On our V14 it asked for a block that isn't there in 272 of 496 tries, and crashed in 94 | V14, V19 | the addresses are cleared, as they are for 1,207 of the genuine V14's 5,262 places. 8,254 tries, no problem |
| Empty squares of the V12 grid had sub-squares that don't divide the square | near the edge the unit reads past the end of the list | V12 | an empty square is a zero, as on the genuine later discs |
| Two of three points of interest had no street | shown without one | all | they take their road's name, as on the genuine discs |
| Small towns, leafy suburbs and city motorways weren't marked as in town | the mark sets the speed a street is reckoned at (22 km/h for a back street in town, 40 in the country) and which name leads (street or route number), and guidance is told it at every turn | all | [see below](#in-town-or-not) |
| No road was marked as a toll road | with "avoid toll roads" on, the planner makes a road with this mark dearer. Without the marks the setting did nothing | all | [see below](#toll-roads) |

### In town or not

Every road says whether it is in town. The builder called a street without a speed sign in town where a 1.5 km square had at least 40
junctions, and any road signed 90 km/h or more in the country. Both were guesses. Compared street by street in Victoria and Tasmania
with roads of the same name on two genuine discs (354,717 streets and 548,210):

| Right on | Original (2004): town | country | all | V19 (2012): town | country | all |
|---|---|---|---|---|---|---|
| Before (40 junctions) | 85.6% | 59.9% | 84.8% | 78.7% | 82.5% | 79.3% |
| Now (12 junctions, motorways too) | 97.2% | 40.0% | 95.4% | 93.3% | 76.3% | 90.9% |

The original's country side is the weaker yardstick: suburbs have been built there since. On both discs a sign of 60 or less means in town
(98% and 96% of the time), and so mostly does 70 or 80 (91% and 87%). Counting junctions within 750 m of each street, instead of in a fixed
square, is right for 1 to 2 streets more in every 100. It wasn't worth the extra code.

Motorways take the same test, whatever their sign: the original marks 1,586 km of motorway in town, and the builder marked almost none.

### Toll roads

Bit 0x40 of a road's class byte (+0x0B) says toll road. All four genuine discs have it on 1,300 to 2,900 pieces of road: CityLink and its
tunnels, EastLink, the Sydney motorways, the Logan and Gateway motorways. The builder now sets it where OpenStreetMap says `toll=yes`,
on every zoom level. It is a flag of its own, not part of a fixed list of road types: V19 has it with dozens of speeds and forms that the
original never pairs it with. Planned with V9.80's own planner, with "avoid toll roads" off and then on:

| Trip | Original (2004) | V19 (2012) | Ours before |
|---|---|---|---|
| Melbourne Airport to Malvern: km on toll roads | 18.8, then 0 | 18.5, then 0 | same route both times |
| Ringwood to Frankston | not built yet | 34.0, then 0 | same route both times |

"Avoid ferries" already worked: Melbourne to Hobart changes on ours as it does on the original.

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
- **Trips that never finish.** Random trips across six cities on ours left a few unfinished, and all of them started in open water.
  Started more than about 2 km from the nearest road, the planner (`rpmod`) looks for one again and again without end. VDO's 2004 disc and V19 do the
  same: spots up to about 1.9 km from a road plan, and those further out don't. Driving *to* such a spot plans normally.
- **Finding an address again by its names**, which a saved destination needs when the disc changes: no problem on the original, V14 and
  two of ours. A street is found for 81 to 90 of 100 spots on ours, 37 to 54 on the genuine discs. The rest are streets that the
  search doesn't list, mostly route numbers, and the answer is "not found".
- **The kept blocks.** Everything carried over from the genuine disc was searched for addresses of blocks we replaced. All tables were
  read in full except the background shapes (0x14 to 0x16), where at least one block in eight was on V12, V14 and V19. Only the traffic
  places (0x17) had any.
- **The turn-instruction program** (`gd_bjl`), whole, on planned trips across the country on the original, V19 and ours. Every trip reached its end
  with nothing refused. Its turn angles match the roads, apart from merged double junctions and U-turns, on genuine discs as on ours. Over the same
  7 trips it gives 86 instructions in 2,406 km on the original and 78 in 2,410 km on ours. Every value it passes on to the announcements
  (`gd_man`) occurs on the genuine discs too.
- **One junction announced as two.** Of the short roads inside junctions that the original marks (type 9, 13,513 in Melbourne), ours marks about 40%.
  To see whether a driver would notice, 40 random trips across Melbourne were planned on both and put through `gd_bjl` (33 had a route on each):
  238 instructions on the original and 219 on ours, with 3 and 8 of them within 60 m of the one before. Looked at one by one, none of the 8 is
  such a junction. Six are off-ramps that split just before the road, so "keep right" is followed by "turn right".
- **The positioning program's memory** (`dp`, in `NAVBOOT`). It keeps the roads near the car in at most 32 blocks of 3,072 bytes and drops them all
  when they run out. For the largest square it asks for, about 500 m each way, the densest spots take up to 17 blocks on the original and V19
  and 16 on ours. It finds a road in them by halving, which needs each tile once and its roads in falling order: so in all 3,345 tile lists tried.
- **How many tiles a grid square lists.** Ours goes past every genuine disc on four counts: 289 street tiles in one square (276 at most on
  the genuine ones), 63 on level 2 (35), 76 on level 3 (62), and a tile with 11 neighbours (10). The reader looks up each tile singly
  (`dbq` 0x30244) and chains them in a sorted list of any length (0x56b40). Neither the planner, on two trips, nor any of the reader's
  requests reads the list of neighbours.
- **Division by a road's length**, which guidance does without checking for 0: no road on any disc, genuine or ours, has a length of 0.
- **How much a screen of map takes**: at every street zoom no more than on the genuine discs. Zoomed out, within the range of V14 and V19.
- **Every field of every street road**, street by street against roads of the same name on the original and V19. That is how the
  in-town and toll marks were found. What still differs is under [Left as it is](#left-as-it-is).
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
- V19 marks unsealed roads (0x0400 at a road's +0x18). The other three discs don't, V9.80 doesn't read it, and ours has none.
- The genuine discs mark roads that seem not to have been fully surveyed (0x8000 at +0x10, inferred: whole holiday towns have it). Ours has none.
- 98.2% of the directions on level 1 (the widest road map) can be driven both into and out of; 99.2% on the original. Every long trip tried still plans.
- Lane counts (+0x1C) are on motorways only on the original and on all roads on V19. Ours follows the original.

## Not covered

- Software 0910. A pass on V9.80 has been followed by a failure in the car before. The nearest we have, V9.41, has only had its disc reading run ([doc 39](39_pc5400_firmware_and_four_discs.md)).
- `gd_man` (announcements): its tables, divisions and limits were read, but it wasn't run. `mm` (the menus) and most of `dp` (positioning) weren't
  read. None of them reads the disc; what they are given was compared.
- The screen, voice, GPS and licensing programs.
- Four requests that need inputs we couldn't make up (0xE6, 0xED, 0xEF, 0x1F4): they stop the same way on the genuine discs.
- The drive: a burned disc read by a worn laser isn't in an emulator.

## In the tools

- `carin_check.py`: a traffic place points at a street tile that is there, or at none; a square is a whole number of sub-squares across.
- `check_rules.py`: every street road is in a place with a name (the original: all but 71 of 1,161,715).
- `check_rules.py`: every zoom level has toll roads (4 of 4 on the original, none on our earlier discs).
- `carin_envelope.py`: blocks that could be taken for the original's.
