# 40. One disc for each year

The builder can put its map on any of the four genuine discs in [doc 39](39_pc5400_firmware_and_four_discs.md): the original (2004),
V12 (2005), V14 (2007) and V19 (2012). It takes the layout from the disc it is given.

```sh
python -m openlion.make_disc australia.osm.pbf GENUINE.iso WORK_FOLDER OUT.iso --addresses G-NAF.zip [--states VIC,TAS]
```

## A disc describes itself

The first unit in `carindb` (table 0x12) lists the size of every record type and where each table is; the root (table 0x07)
lists the map layers. The unit reads everything by those two. `carin_layout.Layout.of()` does the same, so the builder
has no table of years, only of the releases it has been checked against: 27, 32 and 34.

| | Original | V12 | V14 | V19 |
|---|---|---|---|---|
| Map release | 27 | 32 | 34 | 34 |
| Street, zoomed-out, place and POI tiles | same | same | same | same |
| Header of a search unit (0x0A, 0x0C, 0x0E, 0x10) | 0x28 | 0x30 | 0x30 | 0x30 |
| Place record | 20 | 24 | 24 | 24 |
| Country record | 44 | 56 | 56 | 56 |
| Street record | 4 | 6 | 8 | 8 |
| House-number ranges | with the streets | with the streets | table 0x29 | table 0x29 |
| Map layer record | 24, from 0x10 | 24, from 0x10 | 28, from 0x14 | 28, from 0x14 |
| Side of the square the grids cover | 0x18000000 | 0x28000000 | 0x30000000 | 0x30000000 |
| Street cell | - | 0x140000 | 0x180000 | 0x180000 |
| Pages in a grid unit | 48 | 48 | 48 | 64 |
| Empty grid cell | an empty unit | 0 | 0 | 0 |
| Room before the background tables | 85.4 MB | 137.6 MB | 143.7 MB | 204.3 MB |
| `carindb` in the image | plain | packed | packed | packed |

Two fields are written as 0:

- The last two bytes of a release 34 street record: the number of the street's suburb within a city's list. It is 0 on the genuine discs wherever
  the street has no suburb beside it, and on ours that is every list for one place.
- The last four bytes of a place record on V14 and V19: the offset and length of a short run of bytes in the same block. It is the list of
  suburb numbers the place's streets can have: a count, that many single bytes, then two-byte numbers from 255 up. Without one, no street of that
  place can be chosen (found 1 January 2027 in a V19 unit). Every place on V12 has none, nor have 504 on V14 and 874 on V19, which have no
  streets. A switch in the root says whether the unit looks at it: on for V14 and V19, off for 2004 and V12.

The signed blocks at the front settle more: where the place index and the nationwide lists are, and how many entries they have
([doc 43](43_what_the_discs_signature_covers.md)). V19's New Zealand stays as it is ([doc 44](44_keeping_new_zealand.md)).

Two rules that hold on all four discs but only bite on one:

- **Every list in a search unit starts on a 4-byte boundary.** The unit's processor can't read a longword from anywhere else. Only
  V12 needs filling: its street records are 6 bytes, so after an odd number of them comes a gap of 2. Without it the unit's own
  code stopped on 1,770 of 3,710 house numbers looked up (30 December). `carin_check.py` now looks for it.
- **No side of a tile is shorter than 1/64 of a grid cell.** V19's level 1 cells are twice as big as the others', but its smallest tile is
  0x60000 as on the original. With 1/32 as the smallest width, which fits the other three, all of Perth's main roads were in one tile of about 42 KB.

## Compass corrections

Each street tile carries the magnetic declination of its place (0x6C). Two of the discs need care:

| | Genuine disc | What the builder writes |
|---|---|---|
| V14 | 340 in Brisbane and Cairns, 327 in Sydney, 337 inland: 20 to 33 degrees west. The truth, and the other discs, say 10 to 13 east | the nearest tile's that is possible for Australia: 12 in Sydney and Brisbane |
| V19 | 0, then 0xFFFF where the others have 10, in every tile: no correction given | the same |

## Kinds of place

The root unit lists the kinds of place its disc has: `(offset, count)` at 0x08, then 6 bytes each, the kind first. All four genuine
discs use only the kinds they list, and all of them. Asked for a kind that isn't listed, V9.80 stops with error 0x1A8 and shows
no places at all, of any kind it was asked for with it.

V19 no longer has five of the kinds our map uses, so on that disc the builder puts them where VDO did (`carin_poi.STAND_IN`):

| Kind on the other three | On V19 | Evidence on the genuine V19 |
|---|---|---|
| 0x17 bank | 0x1E, with cash machines | 2,264 names with "bank" there |
| 0x2D doctor, medical centre | 0x29, with hospitals | 240 medical centres, 105 clinics |
| 0x3C car dealer, repairs | 0x0B | Repco, Toyota, Holden, Ford |
| 0x24 place of worship | 0x18, community groups | few are left at all; 58 churches and the Salvation Army are there |
| 0x19 library | 0x2B, council offices | few are left at all; 10 of them are there |

Our first V19 build kept the old numbers for 27,287 places, and the symbols were refused at 1 spot in 4. `carin_check.py` now looks for it.

## Traffic messages

V14 and V19 list the places traffic messages speak of (table 0x17, 5,262 and 45,759 of them; 0x18 is its index), each with up to two
street tile addresses at +0x28 and +0x2C and the road in them at +0x30 and +0x32. Our tiles are elsewhere, so the builder clears
these (`carin_build.unlink_traffic`, [doc 41](41_reading_the_firmware_for_what_is_left.md)). The names and positions stay.

The other direction is section s12 of a street tile, 6 bytes each: `(u16 kind, u16 place code, u16 flags)`. The kind is 6, 7 or 8, flag bits
0 to 3 are the country and bits 4 to 9 the table, bit 11 the direction. A road's own start at its +0x14 and end where the next road's start.
All 96,329 read on V14 and V19 name a listed place. Ours have none, so a message shows its place and isn't tied to a road.

## Checking a disc

`openlion/carin_check.py` and `tools/carin_research/check_rules.py` read the layout from the disc too, so they check any year's. Two limits:

- The rules can't be measured on the genuine V14: 1 in 5 of its packed street tiles spells names with
  characters the original never uses, and the unpacker doesn't know their codes. The original stays the reference.
- `tools/carin_envelope.py` compares sizes with whichever genuine disc it is given.

## What was checked before building

- The layout read from the original equals the values that used to be fixed in the code.
- The country record and index, rebuilt from what the builder reads, are byte for byte those of the original, V12 and V14. V19's
  differ only in having no New Zealand: our map is Australia.
- Unpacking V12, V14 and V19 and packing them again gives the same `carindb` and the same disc image, byte for byte.

## The five discs, one by one

Each was built, checked, and put through the PC5400's V9.80 code (30 December 2026). This says that the maps are sound and that this
unit's code reads them. It doesn't say that a car with older software will: earlier discs passed here and failed in the car. So did Fresh Start 9, which was
made after these ([doc 42](42_every_difference_from_the_original.md)).

| | VIC and TAS, 2004 | Australia, 2004 | Australia, 2005 (V12) | Australia, 2007 (V14) | Australia, 2012 (V19) |
|---|---|---|---|---|---|
| Trips between towns and suburbs planned | 32 of 32 | 32 of 32 | 32 of 32 | 32 of 32 | 32 of 32 |
| Of those, followed road by road | 22, none wrong | 22, none wrong | 22, none wrong | 22, none wrong | 22, none wrong |
| Random city trips planned | 46 of 47 | 159 of 161 | 142 of 144 | 156 of 158 | 166 of 168 |
| House numbers found | 23,553 of 23,553 | 64,953 of 64,953 | 67,700 of 67,700 | 36,378 of 36,378 | 36,200 of 36,200 |
| Names typed letter by letter | 48,486, all right | 83,928, all right | 83,472, all right | 77,823, all right | 89,946, all right |
| Positions matched to a road | 7,500 of 7,500 | 7,500 of 7,500 | 7,500 of 7,500 | 7,500 of 7,500 | 7,500 of 7,500 |
| Structure problems | 0 | 0 | 0 | 0 | 0 |
| Licensing tables as on the genuine disc | yes | yes | yes | yes | yes |

The random trips that fail are the same two each time. One starts in the Derwent and one in Botany Bay, and both fail on the original disc.
