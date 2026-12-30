# 42. Every difference from the original

30 December 2026. In the car the original's copy (disc 1) loaded every time and Fresh Start 9 was refused with "media error", although
Fresh Start 9 passed every test in the emulator on V9.80 ([doc 41](41_reading_the_firmware_for_what_is_left.md)). The tester's unit has software 0910, which
we don't have. So "V9.80 copes with it" no longer counts as an answer. Each difference between our disc and **his own 2004 original** is
listed here with the evidence for it, and is either gone or shown harmless by the original disc or by a disc that loaded in the car.

## The pattern in the car

**Wrong:** every one of these discs that failed had also changed a signed block ([doc 43](43_what_the_discs_signature_covers.md)). Nothing here points to the street tiles.

It had been put down to the street tiles, because every disc that made the unit read one of ours was refused. No disc whose signature fits has yet shown one
of our street tiles in the car.

## Changed to match

| Difference | Original | Ours up to Fresh Start 9 |
|---|---|---|
| **How street tiles are packed** | VDO's own packing on 5,950 of 5,952 packed ones, and nearly as many on the three later discs | zip on all |
| **Order of the junctions two tiles share** | the same in both, in all 9,598 tiles | in half |
| **Order of a tile's neighbours** | as its edge junctions name them, in all | in a quarter |
| **The point a tile gives for its neighbour** | where the line between the two middles leaves the tile: 22,722 of 22,722 on the street level | the middle of the shared side: right for 64% |
| **Order of the suburbs in a street tile** | alphabetical, in all 6,454 | in 38% |
| **Order of the streets in a street tile** | alphabetical by the name shown, nameless ones first, in all 6,454 | in 29% |
| Short roads inside a junction | never slip roads (3 of 135,558) | 26% were, as in OpenStreetMap |
| ... on the zoomed-out levels | part of the road they are on, which loses the mark (756 of 756 looked at) | roads of their own, which made a third of the junctions on the widest level needless |
| Turning lanes | ordinary one-way streets of the least group. 34 slip roads away from the motorways in greater Melbourne | 4,492, half of them on the zoomed-out levels |
| House numbers on small roundabouts | none of 30,470 | 245 |
| A place's town | always given; 140,224 of 140,224 | missing on 101 |
| A place's suburb in a list | only where it isn't the town; never the same name twice | nearly always the same name twice |
| The same street and suburb twice in the nationwide list | never in 526,724: the state or region is added | 61 |
| Characters in names | no `/`; no full stop in a place | some |
| **Where a divided road becomes a two-way one** | marked as no junction: 9,811 of 9,926 on the four genuine discs | an ordinary junction, about 16,000 places in Victoria and Tasmania |
| A slip road that splits into two | marked as a fork: 64 of 64 | an ordinary junction |
| **The ferry to Tasmania** | in the top group on all four, which makes the unit reckon with 15 km/h | one group down since 29 December, so 7 km/h: Melbourne to Hobart took 67 hours for the original's 33 |
| The unused end of a block at a fixed address | noughts | whatever the original had there |

The street tiles' order may matter more than it looks. A sorted list can be searched by halving, and a search that expects one goes wrong
quietly when the list isn't. V9.80 wasn't seen to do that with these lists. An older program could.

### The packing

`carin_codec_e.pack_street` writes it. Given the original's own widths and dictionaries it gives back all 5,950 of its tiles byte for byte. Left to
choose, it does slightly better. V9.80's unpacker (`db_pub` 0x2A48) gives back our tiles unchanged: 645 of 645 tried before the build and 175 of 175 on a
built disc. A tile is packed when that saves a page, as on the original, and is unpacked again to check before it is written.
What the unit's own unpacker settled about the format is in [doc 33](33_codec_0x0e.md). Street tiles take a sixth less room.

## Different, and harmless

| Difference | Why it is harmless |
|---|---|
| Up to 1,183 filler blocks of 255 pages; the original has 4 of up to 5 | discs 5, 6 and 7 had 428 to 642 like that and loaded |
| ~~The place index is 7 pages, 3 on the original~~ | now where and as big as the signed country record says |
| Zip on every street-search block; the original has VDO's packing on 742 of 2,555 | the other 1,812 are zipped on the original |
| Brand lists point at 2 or 3 blocks, always 1 on the original | the original has 1,793 brand lists, which fit in one. Its category lists, with the same kind of address, point at many |
| Tiles in one grid square | the first Fresh Start had no more than the original on any level (264, 34, 21 and 60 against 267, 34, 35 and 61) and was refused all the same |
| A big answer when zoomed out: 784 KB at the car, 284 KB on the original | the original gives up to 1,354 KB in the middle of Melbourne and 1,267 KB in Sydney |
| Never used by ours: street group 6, bridge and tunnel marks, second names, postcodes, two-way divided marks | each is left out in places on the original too. With its bridge and tunnel marks blanked, V9.80 guides the same |
| Forks other than slip roads aren't marked | the original marks about 1 in 50, by a rule not found. With them blanked, 3 of 237 instructions from Parramatta to Sydney become another kind |
| No single value of any field of a road, and no pair of them that matters, is on ours and not on the original | rare pairs are left, like a toll road out of town (1,054) |
| Road order inside a group, banned turns' order, spread of tiles over the disc | the original keeps no rule here either |
| Start-up blocks: root, superblock, index directory, country record, the other files | **not harmless**: they are signed. Now identical ([doc 43](43_what_the_discs_signature_covers.md)) |

## In the tools

`check_rules.py` has a rule for each. All pass on the original, and the ones above fail on Fresh Start 9.

## Not settled

- Which of these, if any, the unit would object to on a disc whose signature fits.
- What software 0910 does. Everything here compares discs, and V9.80 was only used to read them.
- The zoomed-out levels still hold more roads than in 2004, because more are mapped.
