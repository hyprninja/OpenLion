# 43. What the disc's signature covers

30 December 2026. **Every disc that was refused or broken in the car has a signature that no longer fits, and every disc that worked has
one that does.** No rebuilt disc before `victas25` had one that fits, so none of them has tested our streets in the car. Builds now keep
every signed byte as VDO made it.

**30 December 2026, in the car: the first of those discs works.** `victas25` (Fresh Start 10: the 2004 disc, every street of Victoria and Tasmania) loads
in the tester's PC5400, software 0910. The map draws, zooms normally and shows roads built since VDO's map. It planned two trips,
one of them 550 km, and draws at every scale up to 1,000 km. House numbers and driving a route with guidance haven't been reported yet.

## Measured

`DAYTON` holds an ECDSA signature over a SHA-1 hash, on the published curve secp160r2. The unit has the public key (`CAPUBKEY`), which can
only check. V9.80 checks it after the disc is opened, in `dbq`, `ca` and `tpd`. The hash runs over, in this order:

1. The start-up blocks: superblock (table 0x12), 0x13, the root (0x07), the country index (0x0B), the country record (0x0A), the
   licensing tables 0x24 and 0x27 and, on newer discs, 0x2A and 0x2C, then the edition block the first block's (table 0x12) word at 0x30 leads to (`dbq` 0x3E7F8).
   Each is unpacked by the unit's own unpacker, which clears the packing mark at bytes 6-7, and is then **cut to its packed page length**.
2. The bibliography file the volume label names at 0x308 (`BIBLIOGR`), which has the disc's number.
3. `TPD/TPD3.DIC`, then each product's `INFOnn.PSC` or, on newer discs, `TPD/META_DATA.CPR`. Every bit is flipped, and a byte
   that comes out as nought becomes 0x30 (`tpd` 0x5EEC). The other files under `TPD/` aren't signed.

Discs with a table 0x2C are checked against `DAYTON2` (`dbq` request 0x1EC, 0xBAC0). V19 has a `DAYTON` as well. It fits the same
recipe with 0x2C left out, which is what a unit that doesn't know that table would work out.

No street, place, search list or house number is signed.

### The check itself

Two ways, and they agree on every disc: the unit's own routine run in the emulator, and a separate ECDSA check. All four genuine
discs (2004, V12, V14, V19) come out valid.

| | Signature fits | In the car |
|---|---|---|
| 1, 2, 6, A, C | yes | worked |
| Fresh Start 10 | yes | worked: loads, draws, zooms and plans routes |
| 3, 4, 5, 7, 10, 11, 12, B, D, E, G, H, I, K, the first Fresh Start, 3, 4 and 9 | no | refused, or loaded and broken |

What each broken disc changed: the root (3, 10, 11, 12, B, D, E and others), the country record (every rebuild, for its place index and
nationwide lists), a licence file read as blank (4), the disc's number (Fresh Start 4).

## Inferred

- **That the tester's software 0910 makes this check.** We don't have it. For: the split above, with Fresh Start 10 as the first rebuild that
  fits and the first that works, and VDO still signing the 2012 disc the 2004 way. Fresh Start 10 had other changes too, so it isn't proof on its own. Against: 7, 10, 11 and 12 loaded without the message, reportedly after a power cut.
- **Why some of these discs loaded**: one way is found, but it doesn't explain them all. See "A bad disc can pass on the last disc's blocks" below.

## What the driver sees when it doesn't fit

Read in V9.80, and the steps marked * were run in the emulator with a good, a bad and an unfinished answer, each routine on its own with the
rest of the unit stood in for.

1. `ca` sets the state to "checking" when a map disc goes in (0x300A8), runs the check (0x3111C) and sets it to good or bad (0x31038)*. Anything
   that stops the check counts as bad if the disc is still in. So a disc whose signed blocks, `DAYTON` or `TPD` files can't be read gets the same message as
   one whose signature doesn't fit.
2. On bad, `device_dialog` opens one screen (0xC298)*: "Wrong or defect media! Please use only original C-IQ Media or contact C-IQ Service." If
   the menus aren't up yet it waits for them. No other routine opens that screen for a map disc, and other disc faults have their own wording ("This CD contains no map
   information!").
3. On bad, `device_dialog` 0xA000* switches off Navigation, Map, Info and Travel info in the main menu, and the C-IQ items. Trip computer, Settings and
   Emergency stay. "Checking" counts as fine, so the menus can be there first and go later.
4. Only on good does `bsi_com` (0xA3E0)* tell `hdlbsi` (0x4F28), which sends signal 0x24BE to `supervisor`. Its own name for it is "Correct CIQ map".
5. Until that signal comes, `supervisor` holds back four kinds of report to the menus: guidance ready, stopped, planning and route
   restored (names inferred from what triggers them). It keeps the last one and sends it when the signal arrives (0x16CC)*. Navigation itself isn't stopped.

## A bad disc can pass on the last disc's blocks

The check fetches its blocks with the map's ordinary read (`dbq` 0x3E7F8 through 0x3F630), which asks `db_con`. `db_con` keeps the blocks it holds when the next disc has the same number and throws them
out when it doesn't (0x81D8)*. It gives a held block back when the address and size match (0x120A0). So a rebuild with the original's number can be checked against
the original's start-up blocks, pass, and then run on its own, different map.

Each disc's check, worked out both ways:

| | Read off the disc | With the original's start-up blocks still held |
|---|---|---|
| 3, 5, 7, 10, 11, 12, B, D, E, G, H, I, K, the first Fresh Start, 3 and 9 | doesn't fit | fits |
| 4 (a licence file read as blank), Fresh Start 4 (its own number in `BIBLIOGR`) | doesn't fit | doesn't fit |

**What fits.** In the car Fresh Start 3 loaded with a blank map and no message, on a test meant to follow the original with the power left on. Fresh Start 4 was refused, and
after it Fresh Start 3 was reported as no longer working. The order of numbers alone gives that: the original's blocks are kept for 3, thrown out
for 4, and thrown out again when 3 goes back in. The first Fresh Start, tried after a power cut, was refused, which fits too.

**What doesn't.** [Doc 30](30_protection_and_rebuild.md) has 7, 10, 11 and 12 going in after a power cut, and they loaded. Read off the disc, their signatures don't
fit. B, D, E and G went in straight after a working disc and were refused, though the original's blocks would have passed them. That is the wrong way round for all eight. It can be saved
only if the original went in between the power cut and 7, 10, 11 and 12, and if the start-up blocks had been pushed out of memory by the time B, D, E and G went in. Neither is recorded.

**Another way to load without the message** (a guess, not tried): "checking" counts as fine, and the check waits for the same map reader (`dbq`) as the map does. If the reader gets
stuck on a broken map first, the check never finishes and no message comes. 7, 10, 11 and 12 all locked up.

So this is a likely cause for Fresh Start 3, not a proven one, and the older discs that loaded are still unexplained. The whole chain hasn't been run in one go, and the
tester's software is 0910, which we don't have.

- A rebuild that loads without the message hasn't shown that its signature fits.
- Cut the power before trying a new disc, so it is checked and drawn from its own blocks.

## What this overturns

- Doc 30: "no checksum over the map data" and "still not a protection question". There is no checksum over the streets, but there is a signature over the start-up blocks.
- Docs 30 and 34: the theories about where the grids are, stored or zipped, and "nothing can be read past the licensing block". Disc 11, which was the case
  for that, had changed the root. Nothing now says that a map may not go on past that block. V9.41's own code reads past it ([doc 39](39_pc5400_firmware_and_four_discs.md)), and on 31 December 2026 an all-Australia disc showed it in a car, on software 0910.
- Doc 37: the own number. `BIBLIOGR` is signed, so another number breaks the signature. Tried on V19 with one digit changed: it no longer fits. Builds keep the number of the disc they are made from.
- Doc 39: "nothing about our streets can refuse a disc at load, so that leaves the drive".
- Doc 42: "the pattern in the car". It put the refusals down to street tiles. Every one of those discs had a broken signature as well.

## What a build does

`carin_country` lists the signed blocks, and all the other licensing blocks (0x1F to 0x28) with them. The build gets its disc image only from
`carin_build.finished_disc`, which stops it if one of them, or any file but the map, differs. The country record says where the
place index and the nationwide lists are and how many entries each has, so the new map puts them exactly there:

| | 2004 | V12 | V14 | V19 | V19's New Zealand |
|---|---|---|---|---|---|
| Place index: entries, room | 27, 2 pages | 26, 3 pages | 28, 6 pages | 27, 10 pages | 25, in the same block |
| Airports, first letters | 8 | 7 | 10 | 11 | 7 |
| Other nationwide lists | courts, sport and car dealers, one letter each | ferry terminals, 3 | ferry terminals 3, two more of 1 | eight more, of 1 to 9 | three more, of 1 to 5 |

- A place whose first letter would be one too many is left out of the list of places. It is still found by street and place.
- Where a list needs a letter we don't have, the place's other name serves ("1770" for Seventeen Seventy).
- V19's record speaks of lists of three kinds none of our places has: concert halls, cultural centres and natural attractions (0x21, 0x22, 0x27). They
  are filled from theatres and sights, with Sydney Opera House, cultural centres and zoos first (`carin_poi.CHOSEN_FROM`).
- The second place index block that a whole country can need goes elsewhere, and the first leads to it.

Every other file also stays at its place on the disc, unless the map no longer fits in its room. Where our map packs smaller than VDO's (V19: 194 MB against 223), the rest of its room is left
blank, so a unit that still has the last disc's directory in memory finds every file.

The licensing data isn't changed, decrypted or worked around, and the signature stays VDO's own.
