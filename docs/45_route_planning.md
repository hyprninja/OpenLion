# Phase 45: Roads a route can run on

Date: 2026-12-30. Modules: `openlion/road_choice.py` (which roads go in), `openlion/turn_bans.py`, `openlion/main_roads.py` (the wider levels), `openlion/connectivity.py` (which places hang together). Tests: `tests/test_road_choice.py`, `tests/test_turn_bans.py`, `tests/test_main_roads.py`, `tests/test_card_rules.py`, with made-up maps from `tests/made_up_roads.py`.

A build was compared with the MY12 and MY17 factory cards as a route planner sees them: which roads hang together on each level, which can be both reached and left, and which turns are allowed. The numbers are for the 26 December 2026 Australian extract and the 3 November 2026 New Zealand one. All were measured on the files. What the unit does with them hasn't been tried in a car.

## Main roads: one network per level

`mg1` to `mg4` hold only the roads of rank 1 to 4 and up, for planning long trips. On the MY12 card each is one network a car can drive into and out of; all but a few kilometres hold together for a driver who obeys every one-way street and turn ban. Ranks taken from OpenStreetMap's road types alone left `mg4` in more than a thousand pieces: a highway that is a plain street through a town, a carriageway that ends short of the next one, a main road that can only be entered by a small street because the turn is banned.

`main_roads.join()` changes ranks, and nothing else, before the levels are derived. For each level, widest first:

1. The biggest part where every drive leads to every other is the main network.
2. Every other piece looks for the cheapest way to it and back. A road one level down counts 3 times its length, two levels down 6, a street 10, an unnamed one 20, a track or ferry 40; unsealed 3 times that again.
3. If the road to take in is longer than the piece itself, the piece moves down a level. Otherwise the roads on the way move up, and so does a road with only one direction on the network. This is repeated until nothing on the level is left over. Pieces are weighed outwards from the main network, and roads already taken in cost the next piece nothing.
4. On `mg2` to `mg4`, where a main road stops less than 3 km of lesser street short of another, and staying on main roads is over 3 times longer, the street is taken in too.

It works on *drives* (a road in one direction) rather than junctions, so a banned turn is a step that isn't there. A first version joined junctions: 3,875 km of `mg4` was then out of reach for a driver who obeys the signs. Random road grids with one-way streets and bans are tested too: everything on a level that can be reached at all has to be one network.

| Australia | Moved up | Moved down | Level now |
|---|---|---|---|
| `mg4` | 2,924 km | 242 km | 49,698 km |
| `mg3` | 2,962 km | 1,212 km | 83,132 km |
| `mg2` | 1,020 km | 515 km | 192,302 km |
| `mg1` | 968 km | 1,711 km | 332,503 km |

At most 10 metres of any level are cut off in Australia, and nothing in New Zealand. The preferences in step 2 were chosen by comparing four sets: with weaker ones, outback short cuts on dirt roads moved up and parts of the Western and Dukes highways moved down.

A landmass with 10,000 km of road that no ferry joins keeps main roads of its own, so Tasmania still has them if its ferry is ever missing from OpenStreetMap. Smaller ones have streets only. Bans over several roads (below) aren't considered when joining.

## Ferries

The factory stores a car ferry as a road of class 9, open both ways, without toll mark or speed limit. OpenLion had none, so Tasmania couldn't be reached.

`route=ferry` ways go in if a car tag (`motorcar`, `motor_vehicle`, `vehicle`) says cars may board and both ends meet a road or another such ferry. Names with "cargo" or "freight" stay out. That gives 60 in Australia (of 62) and 24 in New Zealand (all). Left out are the Darwin to Groote Eylandt freight barge, which ends on a yard's lane rather than a road, and one variant of a North Stradbroke route with a loose end.

A ferry's rank is the lower of the two roads it joins, or the level it joins an island to: 4 for the Tasmanian one, as on the factory card. A ferry is the last choice when a level is joined, so the way round the bay is on the level too and "avoid ferries" can find it.

The map stores each step of a curve in 16 bits, about 0.33°. No road has a longer straight leg, but the Auckland to Great Barrier Island ferry does, so such legs get extra points.

## Turn bans

- **Over several roads** (a `via` way), such as the U-turn across a median: 11,684 in Australia, 360 in New Zealand. They go into the turn list as [report 30](30_card_years.md) describes, from the first road and, backwards, from the last. The formula gives 3,359 of 3,359 pairs on MY12's `mg3`, 6,619 of 6,619 on `mg2`, and 4,327 of 4,333 on MY17's `mg3`. More than 5 junctions don't fit in the list; such bans are left out.
- **Part-time bans** (also those lifted at certain hours) **and bans cars are exempt from** are left out. A `restriction:motorcar` tag overrules the general one. The factory cards have no hours for a turn ban, so these would hold always. Builds up to 2.0.0 applied some.
- **A ban that leaves no legal way on** is dropped: 117 in Australia, 11 in New Zealand. Where two signs together close every way, both are, as either may be the wrong one. A U-turn counts as a way on, as at 257 junctions of the MY12 card.
- On a wider level a ban over several roads is kept only if every junction on it is there. Half of one bans something else.

## Tolls

OpenStreetMap tags park entry fees and outback permits as `toll=yes` too. A toll now counts only if the road is, or connects by tolled roads to, a tolled freeway, highway or main road. Pieces marked as toll went from 4,896 to 3,758 in Australia and from 706 to 169 in New Zealand. CityLink, EastLink, Batman Avenue, Go Between Bridge and Takitimu Drive are among those that stay.

## Small roads

- **Named driveways** open to the public go in, about 5,100.
- **Car park lanes** and other driveways go in only where a street can't be reached or left without them: 992 in Australia, 137 in New Zealand. Taking whole car parks would have added over 20,000.
- **Unnamed roads nothing leads to** stay out: 26,590 ways in Australia, 8,105 in New Zealand. If anything in the group has a name or number, all of it stays.

## The check on a finished card

`tests/card_check.py` reads the levels back and refuses a card if more than 100 km of one can't be driven to and from its main network by a car that obeys the signs, a big landmass has no roads on one, a ferry has a loose end, or a ban at a junction leaves a road no way on. The most on any level:

| | Cut off |
|---|---|
| MY12 factory card | 4.4 km |
| MY12 build, 2.0.0 | 78,525 km |
| MY12 build now | 0.0 km |

The limit leaves room for a road whose signs in OpenStreetMap leave one direction unreachable, as that shouldn't stop a card. Bans over several roads aren't followed in this check. It needs 4.3 GB for Australia and New Zealand, up from 2.1 GB; the build before it needs more.

## Cost

Joining takes about 100 seconds for Australia, 12 for New Zealand. Reading the roads on a small PC peaks at 4.3 GB, up from 3.9 GB; the roads stage is still the biggest step. Its peak on the low plan, in builds on a Mac, was 3.9 to 5.6 GB, against 3.9 to 5.2 GB with 2.0.0; matching names is what needs it, not joining.

## Against the factory cards

What each detailed level (`mp0`) holds:

| | Ferries | Toll roads | Bans over several roads |
|---|---|---|---|
| MY12 factory card | 104 pieces, 2,698 km | 535 km | 7,549 |
| MY12 build (Australia) | 60 pieces, 753 km | 850 km | 11,684 |
| MY17 factory card | 405 pieces, 3,211 km | 631 km | 10,893 |
| MY17 build (with New Zealand) | 85 pieces, 1,410 km | 948 km | 12,044 |

Both factory cards hold New Zealand too. The extra toll roads include ones opened since, such as the M8, NorthConnex and West Gate tunnels. Most of the factory's extra ferry kilometres are long unnamed lines to islands in the north that OpenStreetMap doesn't have as car ferries.

The MY10, MY12, MY13, MY15 and MY17 builds all pass the card check, with 0.0 km cut off on every level.
