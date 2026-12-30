# Phase 46: What an address search finds

Date: 2026-12-30. Modules: `openlion/street_names.py` (how names are written), `openlion/suburb_borders.py` (the suburbs beside a road), `openlion/osm_names.py`, `openlion/osm_addr.py`. Tests: `tests/test_street_names.py`, `tests/test_search_rules.py`, `tests/test_card_rules.py`.

The address search of a build was compared with the MY12 and MY17 factory cards. The numbers are for the 26 December 2026 Australian extract, the November 2026 G-NAF and the 3 November 2026 New Zealand extract. All were measured on the files. What the unit does with them hasn't been tried in a car.

## Several names on one piece of road

Until now each piece of road linked to one road record. On the factory cards it links to one for each of its names in each of its suburbs, up to 23 on MY12.

- **Order.** The links are numbered from 0 (`nameinfo`). Where a piece has a name and a route number, the name has the lower place on 93% of pieces on both cards. Builds always put the name first, then second names, then numbers. MY10 has no such field and stores links without house numbers first, so a route number can come before the name there, as it does on the factory's MY10 card.
- **House numbers** are stored with the name they are filed under. The factory also mostly leaves the others without (route numbers on 60% of numbered pieces on MY12, second names on 71%).

### Route numbers

A route number is an ordinary road record, one per suburb, in the suburb's street list. `roadInfo` differs from a street's 0x76, most likely to say which sign the number is on:

| | MY10 | MY12, MY13, MY15, MY17 |
|---|---|---|
| M1, A20 | 0x57 | 0x67 (0x57 second) |
| B100 | 0x27 | 0x67 |
| C777 | 0x37 | 0x67 |
| 40 | 0x27 | 0x27 |
| 1 | 0x17 | 0x17 |
| SH 1 (New Zealand) | 0x17 | 0x17 |

`osm_names.sign_codes()` takes the most common value of each kind from the user's own card.

From OSM's `ref` come numbers of up to three digits, alone or after A, B, C, D, M, R or `SH`. Left out are council codes (`UR15`, `MR 507`, `SR1029`), trail codes (`ACW`, `C&C`) and stray text. A road whose only name is such a code keeps it.

### Second names

OSM's `alt_name`, at most two. Left out are council codes and names that differ from the first only in spelling or word order. A road with only an `alt_name` goes by it.

### Streets on a suburb border

On the factory cards 9 to 11% of named pieces are in more than one suburb, with the same house numbers in each. Builds put a piece in the suburb its middle is in, so 1.5 to 1.9% of addresses around Melbourne, Sydney and Brisbane were filed under the suburb next door: 12 Victoria Street, Richmond was only in Abbotsford.

`Borders.beside()` looks at a piece about every 280 m, at least three times, 22 m to each side. Around Melbourne that leaves 0.03% of addresses out of their own suburb. Looking 17 to 55 m away finds nearly the same addresses; further away lists more streets that only come near a border. At most two other suburbs are added.

## House numbers

An address looks for its street in this order, always within 280 m:

1. a road spelled exactly as in the address;
2. a road whose name has the same `spelling_key`: without punctuation and spaces, with `MT`, `ST`, `RD` and a last `N` written out;
3. a roundabout, spelled exactly and then otherwise.

The second step finds the street of 100,738 of 10.3 million addresses on a card with G-NAF, and of 39,246 of 4.4 million on one without. The largest groups are double names with and without a dash (FRANKSTON - FLINDERS ROAD), then MT for MOUNT. The last step puts numbers on the street that leads to a roundabout. The MY12 factory card has numbers on 163 roundabout pieces, version 2.0.0 had them on 1,482, and now it's 27, of which 21 are streets that are only a roundabout.

A side of a road piece holds one run of numbers. Where addresses with another spelling, or from beside a roundabout, would push one of the street's own out of it, the run is made from its own alone (`_fit_side`).

No street of that name is nearby in OSM for 4.9% of the addresses on a card with G-NAF and 1.7% on one without. They stay out.

## Suburbs that share a name

Names used in two states get the state, as before. 138 names are used more than once within one: 290 suburbs, none of which could be told apart. The factory adds the council, as in `MELBOURNE (PORT PHILLIP)`. Builds now show `ASCOT (BALLARAT)`; a suburb without a council, or sharing it too, gets the suburb with the most roads within about 20 km, then the closest one; and if that fails, a number.

- The part in brackets stays at the end when a name is turned round: `CREEK;STONY (VICTORIA)`, as on the factory cards. It used to become `(VICTORIA);STONY CREEK`.
- A place OSM has as two points within 5 km is one place. The streets near either point stay in it.

## Ferries

The factory has them in the street list too, as `QUEENSCLIFF-SORRENTO FERRY` or `INTERISLANDER FERRY`. OSM's names are put that way. What OSM has in brackets becomes a second name. A name too long for the word FERRY (35 characters is the limit) goes without it.

## Nothing found before is lost

The MY12 (Australia) and MY17 (New Zealand) data were compared with builds from before these changes, by suburb name, street and house number. No numbered street is missing from its suburb. Of the house numbers that are real addresses, these are no longer found under the same suburb and street:

| | Addresses matched | Only under a suburb next door | Not found |
|---|---|---|---|
| Australia, with G-NAF | 10.3 million | 39 | 19 |
| New Zealand | 2.2 million | 15 | 3 |

About 5,800 more numbers went that aren't addresses, only filled in between two that are. MY12 has 24.4 million numbers in its search, up from 20.8 million.

Numbers joined in one entry (`11;57`) are now two entries, and ferries have the names above.

## The check on a finished card

`tests/card_check.py` refuses a card if two suburbs of a state are shown alike, if a street record promises house numbers that no piece of it has, or if a border street has house numbers under one suburb only. On the MY12 factory card these are 0, 299 and 487 (of 464,674 streets with numbers).
