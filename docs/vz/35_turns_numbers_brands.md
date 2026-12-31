# 35. Banned turns, house numbers, brands and the rest

What was still missing after [doc 34](34_review_from_first_principles.md), decoded from the
original disc and now written by `carin_build`. Every figure below is measured over the whole
original disc unless it says otherwise. `tools/carin_research/check_rules.py` holds each rule:
run it on the original next to a build.

## Banned turns (road tiles, section 10)

`(u32 tile, u16 road, u16 end)`, 8 bytes. A road's own records run from its +18 pointer to the
next road's (the closing record has the end of the last).

- The road that owns the record is the one the driver comes **from**. `end` is the end they
  leave it by: 0 for node A, 1 for node B. `road` is the road they may not go on to, `tile`
  the tile it is in (nearly always the same one: 81 are in another).
- On the street level 22,733 bans are between roads that meet, and 7,817 between roads that are
  1 to 6 short roads apart (median 15 m, 99% within 69 m): a U-turn through the gap in a divided
  road, for one. The record doesn't say which way round; the unit has to find it.
- Never from a road to itself. Three at most on one road.
- **Repeated on every zoomed-out level that has both roads** (99.6%), so a planner working on
  the main roads knows them too.
- Doc 32 had the record right but not the way it is read, the repeats or the gaps.

The app's own road read has OSM's turn restrictions (`turn_bans.py`), and `carin_turns` matches them to roads.
"Only straight on" becomes a ban on every other way. Two roads with a ban between them are kept
from being merged into one: on every level where they meet, and on the street level also where
they are apart.

Left out: bans at certain hours (the disc has no field for hours), bans for trucks or buses
only, and any that would leave a street with no way on or no way in. On the zoomed-out levels a
few roads do end that way, because the other ways are on a finer level: 16 to 52 a level, where
the original has 30 to 96 on level 1.

**Main roads stay reachable, both ways.** The legal way on is often a side street that isn't on
a zoomed-out level, so OSM's bans cut off 1,977 of our 43,247 level 1 roads. Lesser streets also
make the other half of a roundabout, or the only place to turn at the end of a road.
`carin_connect.join_turns` finds the legal way there and back and moves those streets up, starting
from the far end of a cut-off road. Where those streets are longer than the road they would save,
and the road is under a kilometre, the road moves down a level instead. How this compares with the
original is in [doc 36](36_the_units_own_code.md).

## House numbers (0x04, and street search)

A unit per street-level tile, `(0x10, count)`, `u32 tile`, then 10 bytes a road in tile order:
left and right at the A end, left and right at the B end, scheme. Left and right are as seen
going from A to B. Checked against G-NAF, Australia's address file, in Melbourne: the side is
right for 98% of 470,000 addresses.

| Scheme | Meaning |
|---|---|
| 2 | each side has its own numbers, odd or even |
| 1 | the numbers run on through odd and even; also on a road with none |

- 0x7FFF = no number. A side can be empty.
- A tile has a unit only if a road in it has a number (4,150 of 6,454). Header 0x54 then has
  its address and 0x70 is 0x01010000.
- Road attribute bit 0x01 = this road has a number: 1,161,715 of 1,161,715.
- **Street search** (0x0E section 2) holds the lowest and highest even and odd number over the
  run of roads: 949,349 of 949,349. In scheme 2 those are the numbers in the records. In scheme
  1 every number from the lowest to the highest of all four counts.

`carin_numbers` matches addresses to roads by street name and distance: OSM's first, G-NAF's
where OSM has none.

## Brands

Only petrol (0x0C), places to stay (0x15) and car dealers and repairs (0x3C) have them.

- **0x0C section 3** (a place's categories): the last word is the offset of the category's first
  brand in section 5. Where the next entry's says something larger, the brands in between are its
  own. So the list needs **an end mark**: one more entry, not counted, of zeros and the end of
  section 5. All 27 units have it.
- **0x0C section 5**: `(u32 0x11 unit, u16 offset, u16 count, u16 brand name, u16 0)`.
- A brand's list has its own copies of the place records in 0x10, after all the category lists.
- **0x06 map place, +12** is the offset, in the tile, of the brand's name. The names follow the
  records, once each, in the order the records first use them. Doc 29 called it a code.
- 0x0A, the country record: the same, with no brands. Doc 29 called the last word the country's
  name, which happens to start at the same offset.

A brand is written if at least three places in OSM have it. A place with no brand tag whose name
is a known brand gets that brand.

### Two faults this turned up, in every disc before this

- No end mark in 0x0C section 3. The unit would read the last category of each unit as having
  brands made of whatever text came next.
- The same in the country record, whose list of airports ended with 0 instead of the end of its
  brands.

Whether either ever caused trouble isn't known. H has both and loaded.

## Side of the road

The last word of a place's road link: 0 left, 1 right (from A to B), 2 unsure. Right on 97% of the
original's 51,437 places that are over 2 m from the line. Ours was always 0, so about half of all
places were on the wrong side. Now worked out, 2 within 2 m of the line.

## Junction type 9

Road +0x11, low 4 bits: 9 marks a short road inside a junction, such as the gap between the two
halves of a divided road. 37,015 street-level roads in half the tiles, 95% of them under 53 m.
Of two-way or one-way roads under 50 m with two halves of a divided road at both ends, 98.6%
(26,893 of 27,276) have it, and those are the ones we mark. With a divided road at one end only
it is 68-88%, so those are left at 0.

Presumably the unit uses it to announce one turn rather than two. That is a guess.

## Streets only a car park leads to

`road_choice.py` finds the parking aisles and driveways that some streets depend on, among them the
drop-off roads of Melbourne Airport and freeway service centres such as Peninsula Link southbound
at Baxter. `join_streets` takes those it needs.

`extract_airports.py` now reads terminals mapped as several outlines (Brisbane, Sydney T1,
Cairns, Perth).

## Still different from the original

- **Bridge and tunnel marks** (shape point, third word). They change how a crossing is drawn. The
  original has them on few of its own crossings.
- **Whole cities in place search.** The original lists "melbourne" with every street of the city.
  Ours lists suburbs, and the all-Australia list.
- **Streets under a second word** ("collins street" also under "street collins") and **route
  numbers** in street search.
- Header words 0x60-0x68: within the original's range, exact formula not known.

## Three discs for the whole country

Every street of Australia doesn't fit before the licensing block, so each disc has every street
of some states and the main roads of all of them. Built from OSM of 26 December 2026.

| Disc | Every street of | Street-level road pieces | Places |
|---|---|---|---|
| `fresh_start_3_vic_tas` | VIC, TAS | 786,535 | 91,663 |
| `fresh_start_3_nsw_act_sa` | NSW, ACT, Jervis Bay, SA | 832,673 | 107,169 |
| `fresh_start_3_qld_nt_wa` | QLD, NT, WA | 862,939 | 99,373 |

On all three: `carin_check` finds no problems; every rule of `check_rules.py` holds, those with a
percentage to about that percentage, or as doc 36 says; the root, the background, the licensing and every other file
are the original's, byte for byte, except the disc's own ID, which builds no longer change ([doc 37](37_a_disc_needs_its_own_id.md)); no road attribute has a value the original never uses. None
has been in a car. (The `fresh_start_2` discs are earlier builds with the original's disc ID: not for burning.)

```
python -m openlion.carin_build ORIGINAL.iso OUT.iso --states VIC,TAS --roads roads6_AU.pickle \
  --boundaries boundaries4_AU.pickle --pois pois3_AU.pickle --addresses addr1_AU.pickle gnaf1_AU.pickle \
  --airports airports.pickle
```

All but the airports come from an OpenLion build; those come from `extract_airports.py`. Until 31 December 2026
ferries, turn restrictions and car park lanes had scripts of their own too ([doc 48](48_vz_app_build_plan.md), 1b).

**Streets left out.** Every tile of the original has a neighbour, so roads with nothing around
them are left off: Rottnest Island, Bulwer and Cowan Cowan on Moreton Island, Tjirrkarli, Watarru
and Thistle Island. In inner Melbourne 5,853 unnamed lanes are left off to keep that cell to the
original's 267 tiles.
