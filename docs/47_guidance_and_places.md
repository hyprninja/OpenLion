# Phase 47: What guidance reads, and where places are

Date: 2026-12-31. Modules: `openlion/guidance.py` (junctions, ramps, towns, tunnels, angles), `openlion/exit_signs.py`, `openlion/place_streets.py`, `openlion/osm_import.py`, `openlion/osm_poi.py`. Tests: `tests/test_guidance.py`, `tests/test_exit_signs.py`, `tests/test_place_streets.py`, `tests/test_osm_poi.py`, `tests/test_card_rules.py`.

A build was compared with the factory cards, mostly MY12 and MY17. The numbers are for the 26 December 2026 Australian extract and the 3 November 2026 New Zealand one. All were measured on the files. What the unit does with these marks is inferred from their names in its own map software (`dbal_dll.dll`), and hasn't been tried in a car.

## Pieces inside a junction

Where a street crosses a divided road, the factory marks the short piece between the two halves `landmark = 5`. Builds never did, so on paper one crossing was two junctions. Now marked:

| Piece | Rule | The MY17 card marks it too |
|---|---|---|
| Between the halves of a divided road | under 40 m, one-way roads that cross it in opposite directions at its two ends | 92% |
| Between the halves of a side road that ends here | under 15 m, and the side road has a name or number | 66% |
| A turning lane that cuts a corner | under 80 m, one-way, nameless, a link other than a motorway's, and the way round by the junction turns more than 45° | 74% |

The last column is for places where the factory card draws the junction alike. For side roads between 15 and 25 m it is 31%, and for nameless ones (two driveways of a car park) about 20%, so those are left alone. A roundabout keeps its own mark.

## Ramps

Every OSM `*_link` used to be class 6, a ramp. On the factory cards only motorway ramps are. The other links are ordinary roads there, mostly class 2, or 3 for `tertiary_link`, so that is what they get. An Australian build goes from about 42,000 ramps to 13,900. How far a road reaches into the wider levels (`rank`) hasn't changed.

Class 5 is a ramp from motorway to motorway. Where every way in and every way out of a ramp is a motorway, the factory has class 5 on 98 to 99%. It has it on others as well: the rule finds 60 to 64% of the factory's.

OSM names some links after what they are ("Pacific Motorway Onramp"). No factory card lists such names among the streets, so they are left off (`street_names.is_ramp_name`). A street name on a ramp, a route number and a real second name stay.

## Angles

On the factory cards no two roads leave a junction in exactly the same direction (one junction on MY13 aside). In an Australian build they did at about 1,600 junctions, mostly because two roads shared a first step of a metre or two after rounding. `guidance.part_same_angles` leaves out first bends within 3 m. Where that isn't enough it moves one bend sideways, by a metre if that does it and 9 at most, to the side the road goes to later. Junctions never move. A change is only kept if it leaves fewer such pairs, counted over both ends of the road, so the work always comes to an end.

A road OSM has twice along the very same line is kept once, with the names, directions and turn bans of both (132 pieces).

## Towns

`urban` used to go by speed limit and road type, which agreed with the factory on 67% (MY12) and 71% (MY17) of road pieces. It now goes by how many junctions are in the square of about 1.5 km around the piece: 70 or more make a town. That agrees on 87% and 89%. `detailedcity` is set together with it, as before.

## Tunnels and bridges

On motorways, trunk and primary roads and their links: `landmark = 3` for a tunnel, `landmark = 1` for a bridge of 200 m or more, from OSM's `tunnel` and `bridge`. A bridge is as long as its OSM way, so one mapped in short ways isn't marked. An Australian build has 460 tunnel pieces and 721 bridge pieces.

## Exit signs

The factory's signs ([report 06](06_signposts_lanes.md)) come from OSM's `destination`, `destination:ref`, `destination:street` and `junction:ref`, and from the `ref` of the motorway exit itself. What the five factory cards show:

- `signLevel` is the direction of travel: 0 from the road's lower end, 1 from its upper end. No exceptions.
- A sign sits on the road it points into, on the piece that leaves the fork. OSM often has the wording further along, so it is moved back to the fork. It is dropped if there is nothing to choose on the way.
- Roads and places are two records, roads first. Every name starts with the card's own number for English (2, 4, 10, 10 and 9 on MY10, MY12, MY13, MY15 and MY17).
- MY15 and MY17 have no pronunciations at all, so a sign works without them. Builds have none on any year.

`exit_signs.encode` was checked by rebuilding the factory's own signs: 99,259 of 99,259 come out byte for byte on MY12, MY13, MY15 and MY17, and 7,630 of 7,632 on MY10. The other two are longer than 255 characters, where the factory's length field has overflowed.

An Australian build has about 8,500 signs, 570 of them with an exit number, and a New Zealand one 3,100. A sign has at most five roads and five places. An OSM `ref` that is a name ("Greta Road") isn't used as an exit number. Signs also go on other one-way roads that leave a fork, not only on ramps.

## The street of a place

Most points of interest have no `addr:street` in OSM. Their street is now filled in where the nearest named road (within 50 m) and the nearest house number (within 100 m) give the same name. This was checked on the Australian places whose street OSM does have:

| House numbers | Right | Places with a street, before and now |
|---|---|---|
| OSM only | 90% | 23%, 37% |
| OSM and G-NAF | 92% | 23%, 45% |

The nearest road alone is right for only 5 to 7 in 10 where no house number is near. Motorways, ramps, ferries and bare route numbers don't count as a street. A street OSM has is never replaced.

## Airports

An airport was put in the middle of its grounds, often on a runway. It is now at the biggest passenger terminal inside its outline. Hangars, freight, charter and flying club buildings that OSM calls terminals don't count (`osm_poi._for_passengers`). An airport with two or more named terminals has an entry for each as well, as in `MELBOURNE TERMINAL 4`.

## Nothing found before is lost

All five card years were built and pass the check. The MY12 (Australia) and MY17 (with New Zealand) data were compared with builds from before these changes. The turn bans are the same, and so are the junctions and the road levels apart from the roads drawn twice. In the search only ramp names are gone, 951 of them. Two real addresses can no longer be found where they were: 17 Berry Place in Seaford, which was on the second copy of a road drawn twice, and 233 Moggill Road, now only under Taringa and not Indooroopilly. The two addresses OSM has on a "King Street Offramp" went with its name.

## Left out

- **Fork marks** (`bifurcation_left` and `bifurcation_right`) stay empty.
- **Lanes** stay empty.

## The check on a finished card

`tests/card_check.py` refuses a card on which two roads leave a junction at one angle, a sign is on a road that isn't open in its direction or lacks the card's number for English, or no piece at all is marked as inside a junction (not asked of a small test area, with `--skip-lookups`). All five factory cards pass the last two, and all but MY13, with its one junction, the first.
