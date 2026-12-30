# Phase 30: What differs between card years, and the live-traffic table

Date: 2026-12-27. Modules: `openlion/traffic.py`, `openlion/mapwrite.py`, `openlion/tiler.py`, `openlion/osm_import.py`, `openlion/osm_names.py`, `openlion/osm_poi.py`, `openlion/search.py`; tests `tests/test_traffic.py`, `tests/test_tiler.py`, `tests/test_codec_bounds.py`, `tests/test_osm_import.py`, `tests/test_osm_names.py`, `tests/test_osm_poi.py`, `tests/test_osm_fea.py`. `tests/card_check.py` fails a card that has any of the faults below.

Every value in every table of a finished MY12 build was compared with the MY10, MY12, MY13, MY15 and MY17 factory cards. The layouts already matched (`openlion.compat`: 19 of 19 tables byte-identical on all five). The differences below are in the content. Junctions, places and background areas were then matched by position between a factory card and a build, to compare what each says about the same spot. All were measured on the files; what each one does in the car is unknown.

## Turn bans

A plain ban ("no right turn here") was written into the wrong list, on every card year. The factory has two places:

- **The road's masks** (`restr_left/right`) hold bans at one junction: bit k = no exit through arm k. About 45,000 ordinary turns on MY12 and 66,000 on MY17, besides the one-way and U-turn bits.
- **`turn_res_list`** holds bans on a *chain* of three or more roads, such as a turn through the short link in a median. A record has **one arm more than its `count`**, and each ban is stored twice: from its first road (direction 0) and, backwards, from its last (direction 1). Read that way, 98% of the records within a block pair up on every card (the rest cross a block edge). This also settles what `direction` means (open since report 05).

Builds up to 1.7.0 wrote all 50,084 Australian bans as `turn_res` records with `count` 1 and direction 0. Read the factory way, that is "from A into B, then into B's first road": the real ban was missing, and an unrelated manoeuvre was banned. At 21,143 junctions matched with the MY12 card, the factory bans 978 turns; the build banned none of them.

Bans now go into the masks. OSM's bans through a link road (`via` way) go into `turn_res_list` since [report 45](45_route_planning.md).

## U-turns

Builds up to 1.7.0 banned the U-turn at every junction. The factory's masks, counted over every second block of MY10, MY12 and MY17:

| The road driven in on | U-turn banned on |
|---|---|
| One-way, towards the junction | all |
| Two-way, no other ban at the junction | 0.1–1% |
| Two-way, all but one of three other exits banned (a "straight ahead only" sign) | 69–78% |
| Two-way and marked `divided`, onto another such road | 39–90% |

Builds now ban it on a one-way road, where OSM has a `no_u_turn` sign, and beside an `only_*` sign. They have no road marked `divided`: OSM draws the two sides as separate one-way roads. What the unit does with an allowed U-turn when it plans a route wasn't tested.

## Live traffic (`auz.tmc`)

FLAT container, little-endian, the same layout on every card:

```
0x5E  u16 regions, u16 longest chain, u16 largest location
      regions x 20 B: char[4] table name, u32 first location code, u32 locations,
                      u32 offset of its forward list, u32 offset of its backward list
list  (locations + 1) x u32 file offsets: location k runs from entry k to entry k + 1
location  u8 chains (low 4 bits), then per chain
          u32 (side:1, block << 12 | piece), u16 pieces, u8 arms; then exploration bytes
```

The road pieces are numbered as in the factory's own `auz.mp0`. Builds up to 1.7.0 copied the table unchanged beside a new `auz.mp0`, where the same numbers mean other roads. On the MY12 build, of 56,321 road pieces the table points at:

- 16,910 (30%) don't exist: their block has fewer pieces than that
- the rest are a median 712 km from the road meant; none is within 1 km

The database library (`db_seg_node_V004`, disassembled from the MY12, MY13 and MY17 cards) checks the block number against the map's block count, but doesn't check the piece number against the block's piece count. A traffic message for a missing piece therefore makes it read past the block's list. This needs a traffic broadcast to be received, so it can only happen where there is one.

**New maps get the table without roads.** File, regions and location codes stay; every location's start and end are the same offset. That is how the factory writes the 26% of its locations that have no roads, and the library answers "no roads" for them. Traffic messages are no longer drawn on the new map.

*Alternative, not built:* find each location's roads on the new map by position, and write them. That would bring traffic back where it's still broadcast.

## Road pieces without length

OSM junctions under about a metre apart land on one point of the card's grid. The road between them became a piece with both ends in one spot. The MY12 build had 799 in `mp0` (264 around Melbourne, 76 Canberra, 53 Perth, 52 Sydney, 27 Brisbane, 242 outside the cities), and 10 to 463 in each of `mg1`–`mg4`. The five factory cards have none among about 14 million pieces.

Such junctions are now joined into one. Turn restrictions at either still apply. The second half of a split junction with more than 8 roads now goes 2 m to the east, so the road joining the halves has a length too.

## Language numbers

Each name carries a language number, and each card numbers the languages of its `au.abc` afresh:

| | MY10 | MY12 | MY13, MY15 | MY17 |
|---|---|---|---|---|
| English (names) | 2 | 4 | 10 | 9 |
| English (pronunciations) | 3 | 5 | 11 | 10 |

Builds wrote 4 and 5 on every card, which is another language on all but MY12 (French on MY10, Bulgarian on MY13 and MY15, Chinese on MY17). The number for names is now read from the card's `auz.stt`, byte 24 of a state record. The second number is only used with a written pronunciation, which builds don't have (see councils below).

## Suburb search

- **Root key of the city trees** (`auz.ct`): `1` on MY10, `2` on the others. Builds wrote `2` everywhere; it's now read from the card.
- **Suburbs without street names** had an empty street list (74 on the MY12 build, list end before list start). No factory list is empty. The factory gives such a suburb one entry: its road record is named `[<record number>]`, in language 2 on every card, and the tree's root key is `2`. Builds now do the same.

- **Suburb boxes** (`auz.cty` cover): the factory's box holds the suburb's centre and all its roads. In builds it missed a road in 6% of suburbs and the centre in 3%, because roads run past the border. It is now widened to hold both.

## Councils, states and time zones (`auz.cny`)

A suburb gets its state and time zone through its council's record.

- **Suburbs without a council** pointed at council 0, which is whichever comes first: SNAPPER ISLAND, NSW. That gave 264 suburbs the wrong council, among them all of Canberra, the unincorporated parts of South Australia, the Northern Territory, Tasmania and Victoria, and 16 places in New Zealand. Those outside NSW also got the wrong state, and the wrong time zone where it differs. They now belong to a council record named after their own state.
- **A council's state** came from the middle of its border, which can lie in the sea or over the state line (Goondiwindi, Shire of Broome). It's now the state most of its suburbs are in.
- **A council's second name** (pronunciation) was empty, in the pronunciation language. No factory council has an empty one: without a pronunciation, the factory repeats the name in the same language. Builds now do the same.

## How many streets a street meets (`intersectionCount` in `auz.rd`)

The factory stores the number of *other street records* that share a junction with this one. That fits exactly for 97.7% (MY13) to 99.7% (MY10, MY12) of streets. Builds wrote the number of junctions with three or more arms: right for 47%, too low for 28% (by at most 12) and too high for 25%.

The database library sets aside room for this number of crossings plus 64, so the low numbers never ran past it in the code that was read. Builds now store the factory's number.

## Alerts (`edb/POI/aunz_sql.db3`)

- **Names** are in capitals from MY13 on (`CAMERA`) and mixed case on MY10 and MY12 (`Camera`). Builds wrote mixed case everywhere; they now take the card's own spelling.
- **Direction 0** appears on no factory card, but 667 alerts in a build had it. An alert that faces due north now says 1 degree.

## Smaller differences in the road blocks

- **Second address lists** (MY12 and later; always empty): the factory places them where the first ones end, on every one of its road blocks. Builds wrote position 0. The database library has no code that was found to read them. They are now placed the same way.
- **Speed records on MY10** always carry a lane byte (0 = not known), except where there is no speed. Builds left it out. It's now written on MY10.

## Longest bend

Factory maxima, in shape points per road piece: MY10 449, MY12 478, MY13 484, MY15 472, MY17 446. Builds cut at 500; now at 440.

## Differences left as they are

No factory card has these, and nothing measured shows harm:

- Roads that end at a dead end on `mg1`–`mg4` (1,741 on the MY12 build).
- 4 junctions with 8 roads (factory maximum 7; the format and the library have room for 8).
- An empty suburb tree for a country left off the card.
- Up to 3,281 features in one background block (factory 444 to 1,519). Its size in bytes stays under the maximum the file declares.
- About 10,600 road pieces of 2 to 6 ft (MY13 has 241 of them; the other cards' shortest is 7 ft).
- Places without a state: 138 on an Australian card, 145 with New Zealand. They are offshore, mostly marine parks. Places without a suburb (about 1,450) are on a factory card too: 311 on MY15.
- House numbers of places given as a range (`12-14`, 1.6%), as OSM has them.
- The top three bits of a junction's info byte are 0. On factory cards they are leftovers: the same junction has equal bits in `mp0` and `mg1` 35% of the time, which is chance.

## What agrees

At the junctions matched with the MY12 card (67,055 roads): one-way direction 98.2%, side of the street for house numbers 99.2%, direction the numbers run 95.7%, road order clockwise from north on both. Speed limits agree at 60% with MY12 and 75% with MY17: most of the rest are 50 zones that are 40 today. Of 10,333 places matched by name and position, 89% have the same category; the rest are neighbours such as bank and cash machine.

## Final builds

All five cards were built in full with the finished code. `tests/card_check.py` found 0 problems on each, and each was compared with its own factory card:

| | MY10 | MY12 | MY13 | MY15 | MY17 |
|---|---|---|---|---|---|
| Built with | G-NAF | G-NAF, extra voice | New Zealand, G-NAF | defaults | New Zealand |
| Junctions matched | 20,880 | 21,143 | 21,592 | 22,088 | 23,251 |
| Turns banned on both | 422 | 464 | 540 | 586 | 659 |
| Turns banned by the factory only | 493 | 514 | 624 | 693 | 790 |
| Turns banned by the build only | 468 | 434 | 393 | 375 | 372 |
| U-turns banned on two-way roads | 0.03% | 0.03% | 0.04% | 0.03% | 0.04% |
| Suburbs matched, in the same state | 12,189 of 12,190 | 12,205 of 12,207 | 13,692 of 13,750 | 12,246 of 12,249 | 13,668 of 13,721 |
| Same time zone | all but 1 | all but 2 | all but 1 | all but 3 | all but 3 |
| Road pieces without length | 0 | 0 | 0 | 0 | 0 |
| Streets with a wrong crossing count | 0 | 0 | 0 | 0 | 0 |

The suburbs in another state are nearly all in New Zealand, where councils cross regional borders. Turns banned on one side only are differences between the two sources; whether a ban was missed by one or changed since wasn't checked.

No factory card from MY11, MY14 or MY16 was available, so those years are not compared. An MY12 card built by OpenLion 2.0.0 works in a car (28 December 2026). The other years' builds haven't been in one.
