# 39. The PC5400's own firmware, and four genuine discs

**Since then:** something at load can refuse a disc after all, a signature over the start-up blocks. It was missed here ([doc 43](43_what_the_discs_signature_covers.md)).

On 29 December 2026 three later Australian discs and a firmware disc for the PC5400 itself turned up. Until
then every check ran on BMW's build ([doc 36](36_the_units_own_code.md)). This one is for the right unit.

**It isn't the version in the car the discs are tried in.** The firmware is V9.80 (January 2006), for unit software 11.
Our original disc is made for software 10, and that car's unit reports 0910. A pass here is much better
evidence than a pass on BMW's code, and still not a pass in the car.

## The discs

| | Original | V12 | V14 | V19 |
|---|---|---|---|---|
| Year | 2004 | 2005 | 2007 | 2012 |
| `CD-ID` | 11175 | 15210 | 19408 | 21373 |
| Map release (`DB-CA-REL`) | 27 | 32 | 34 | 34 |
| For unit software (`BSW-CA-REL`) | 10 | 11 | 11 | 11 |
| `carindb` on the disc | plain | zlib chunks | zlib chunks | zlib chunks |
| `carindb` unpacked | 95.4 MB | 161.9 MB | 174.0 MB | 261.0 MB |
| Most street tiles in one grid cell | 267 | 173 | 276 | 256 |
| Units in the place index (0x0D) | 1 | 1 | 1 | 1 |

`carin.edition()` tells them apart, and `carin.read_db()` reads all four. The builder writes whichever
layout the disc it's given has ([doc 40](40_one_disc_for_each_year.md)).

The packed `carindb` starts with `FFFFFFFF`, 0, the plain chunk size (32,768), the header size (24), where the
first chunk starts and the number of index entries, then where each chunk starts. The last entry is the end of the file.

## What V9.80 does, read from its code

Programs are in `BSW2` and `NAVBOOT` of folder 0109, the tester's hardware.

- **Accepting a disc** (`dbd`): the volume names, `DB-CA-REL` from 14 to 32 or a matching `BSW-CA-REL`, the listed files, and
  whether the drive reported an error.
- **Opening the map** (`db_bh_read` 0x17CC) reads three units: the root, the one its first address points at, and the one
  at root + 0x30, which holds the C-IQ edition number. All three are the original's on our discs. So in this
  version nothing about our streets can refuse a disc at load. The signature check comes after this ([doc 43](43_what_the_discs_signature_covers.md)).
- **Addresses** (`dbq` 0x3F630): `(id & 0x7FFFFE00) >> 9`, times the sector size in the root (512). They reach 2 GB, and
  nothing in this step knows where the licensing block is.
- **No saved map pieces.** `nav_db.tio` has `smart_cache_available=0` for every hardware version. BMW's had it
  on, and [doc 37](37_a_disc_needs_its_own_id.md) is built on that. A 4 MB cache in ordinary memory remains; whether it is
  emptied at a disc change hasn't been traced. The last route is still saved (`rp_rout` and others).

## Our discs through V9.80

Blocks go in exactly as they are on the disc; BMW's code needed addresses and codes translated.

| Check | Unit's code | Four genuine discs | Fresh Start 5 | No streets in the car: 5, 7, 10, 12 |
|---|---|---|---|---|
| Unpack (sample of every packed kind) | `db_pub` 0x2A48 | all | all | - |
| A position to its tile, five grids | `rpmod` 0x63AC4 | 1,250 of 1,250 each | 1,250 of 1,250 | **0 street-level spots right** |
| Draw streets, zoomed-out roads, ground | `dbq` 0x9824, 0x5A18 | no errors | no errors | **no streets, addresses with nothing there** |
| Icons | `dbq` 0xEF44, 0x6BBC | no errors | no errors | - |
| Type names in | `dbq` 0x2ACDC | all right | all right | - |

It doesn't explain everything. Disc 11 (the original with its street grid moved past the licensing block), H and
Fresh Start 3 all pass, and all failed in the car. None of the three has a signature that fits ([doc 43](43_what_the_discs_signature_covers.md)).

## Planning a route

The unit's whole route planner (`rpmod`) runs on the Mac: it is given a position and a destination, and answers with the route
it would drive, road by road. All four genuine discs plan every trip tried, from Melbourne to Malvern (14 km) to Adelaide to
Melbourne (726 km), within a few percent of the real distance.

It works in two steps. A search over the zoomed-out road levels finds the way, and then each main-road stretch is
turned back into streets by a second search (0x31CE8). A genuine stretch takes that search 2 to 6 steps.

### The trip that never finished

Melbourne to Geelong never came back on our discs: the second search passed 4,800 steps on one stretch. The cause is a "no left turn" sign.

- Both searches ask 0x47910 whether a road is on the ban list of the road the driver comes from. They ask it
  for the next road **and for every road after it for as long as the roads are marked as inside a junction** (the low
  four bits of the road's byte at 0x11).
- A level can only show a ban if it has the banned road. Here the zoomed-out levels didn't, so the first search went straight
  on, round the median and back to the corner. On the street level that way is refused, so the second search kept
  looking for another.

In a car this would probably look like a unit that has frozen. That is inferred.

Before the fix the Victoria and Tasmania map had 1,088 such places. Three rules now remove them, all in `carin_turns.py`:

| Rule | What the genuine discs do |
|---|---|
| `mark_gaps`: the roads between the two of a ban are marked as inside a junction | 7,815 of the original's 7,817 are |
| `without_slip_lanes`: no left-turn ban at a crossroads of two divided roads where a slip lane takes the turn | 677 of the original's 703 such corners have none; ours had one on 38% |
| `show_on_levels`: a banned road is on every zoomed-out level that has a way round to it | the original has 15 places where a turn is hidden, and about 360 where a U-turn is |

Left to run on the old map, the unit was still searching after 25 minutes and 37,810 steps.

Two side effects, both measured on the whole-country map (30 December):

- `show_on_levels` leaves 103 short one-way roads on level 1, about 44 m each, that lead nowhere on that level. They do no harm: of 175
  trips from or to 89 of them, 163 were planned. The other 12 have their other end at a random point, mostly at sea, and all 11 of the roads
  concerned were reached from elsewhere. 10 of the 11 starting points fail on the original disc too, and the last only needs longer.
  Joining up the levels once more just moves the roads down again.
- `without_slip_lanes` also drops 12 right-turn bans of about 17,900, at crossings with an odd shape.

### Two roads that leave a junction alike

On some trips the planner found a way and then dropped it: no route at all. Perth to Fremantle was one, and 1 in 22 random trips across Perth.

To turn a main road back into streets it looks round the junction the main road starts at (0x6B1C4), for the street road whose
stored bearing equals the main road's. The bearing is one byte, 256 to the circle. If it finds none, or follows the wrong
one of two alike, it gets error 0x19B and abandons the whole route.

Both places where it happened had two alike: the ends of a freeway ramp and the road beside it, cut at a tile's edge into pieces of 1 to 3 m that
had been rounded to the same line. The original has 1 junction in 767,492 with two roads of the same bearing. Ours had 596 to 811 on a disc.

`tell_apart` in `carin_build.py` now gives every road at a junction a bearing of its own, a step (1.4 degrees) from its neighbour's
where they would be equal. 101 junctions on the original have roads that close. The main roads take their bearings from their streets, so they still match.

### How important a road is

Bits 8-10 of a road's flags are its group, 0 to 4. It decides two things for the planner:

- **Where the road is searched.** Level 1 holds groups 0-1, level 2 0-2 and level 3 0-3. The first search uses only those levels, so
  a main road that isn't on them is hardly ever chosen.
- **How fast it is driven.** The class says 61 km/h for a divided road in town, but the unit reckons with about 67 km/h in group 0 and
  38 in any other. For an ordinary main road in town (0x8B) it is 63 and 28. Measured on 174 stretches over 120 m from six Melbourne
  trips on the original: every one of the 107 in group 0 was fast, and every other slow.

Kilometres of each group on level 3 in greater Melbourne, and what the builder (`carin_net.road_group`) puts in each:

| Group | Original | V12 | V14 | V19 | Ours | OpenStreetMap road |
|---|---|---|---|---|---|---|
| 0 | 968 | 986 | 967 | 912 | 1,525 | motorway and trunk, and ramps from freeway to freeway |
| 1 | 1,359 | 1,425 | 1,544 | 1,825 | 1,140 | primary, and other freeway ramps |
| 2 | 1,561 | 1,585 | 1,600 | 1,741 | 2,001 | secondary, and primary in town at 60 km/h or less |
| 3 | 1,306 | 1,489 | 1,575 | 1,666 | 33 | ramps of secondary roads |

Up to 29 December the builder took its groups from the VE/VF map's road ranks, one or two lower for a city's highways: Burke Road is on
all three levels of the original and was on none of ours. The same random trips across Melbourne then took the unit 13% longer on our disc than on the original
in the middle case. Now they take 3.5% less (44 trips). V14's take the same as the original's, within 0.2%.

Two things that were tried and dropped:

- Tertiary roads in group 3, as on the genuine discs. Level 3 then had 44,093 roads in Melbourne, against 20,735 on the original and
  29,816 on V19, because OpenStreetMap has many more roundabouts and splitter islands on them, and some tiles came out larger than any genuine one.
- Every primary road in group 1. Level 1 tiles then had up to 667 roads, against 510 on the original.

## Driving a route

On the way the unit's other programs never read the disc themselves. They send numbered requests to `dbq`, which answers about 90
kinds (the switch is at 0x108C). These are the ones a drive needs:

| Request | Asked by | Answer | Routine |
|---|---|---|---|
| 0xD5 | Positioning (`dp`) | Every road in a square around the car, with shape and banned turns | 0xF340 |
| 0xC8 | Guidance (`gd_bjl`) | A road and the others at its far end: names, shape, signs | 0xFA34 |
| 0xC9 | Guidance | The place a road is in | 0xF130 |
| 0xDB | Guidance | A road's record and shape | 0xF9E4 |

So a trip can be followed as the car would: plan it, then send those requests for each road of the route in turn. Melbourne to
Malvern, by the names the unit answers:

- Original: Elizabeth Street, Collins Street, Exhibition Street, Batman Avenue, South Eastern Freeway, M1, Burke Road exit.
- Victoria and Tasmania, the build before the fix above: Bourke Street, Queen Street, Flinders Street, Kings Way, M1, Burke Road off ramp, Burke Road,
  Princes Highway, Dandenong Road.
- V19: Bourke Street, Collins Street, M1, Burke Road.

Every request was answered on each, and the car's road was among those near it at every point checked. Discs 10 and 12, which
drew no streets in the car, refuse 0xD5 everywhere. Disc 11 and Fresh Start 3 answer it properly, so this doesn't explain them.

What this leaves out: `gd_bjl` and `gd_man` themselves (when to speak and which arrow to show) and `dp`'s choice between the
roads it is given. Their code isn't changed by a map; only the answers they get are.

## The place index is one unit

It is one unit on all four genuine discs, and was on our discs 5, 7, 12, D, G, H, I and K. Fresh Start 1, 3, 4 and 5
have it in three. On 28 December a limit of 127 entries a unit was taken from the original's size, and a map with
more places was split to keep to it. V19's is 20 pages, so there is no such limit. Now the first unit is where the
signed country record says, with as many entries as it says. Where a whole country needs more room than that, a second unit follows ([doc 43](43_what_the_discs_signature_covers.md)).

## All of Australia on one disc

Three discs were made because a full map doesn't fit before the licensing block, and disc 11 was taken to show that
the unit can't read past it. Disc 11 had changed the root, which is signed, so it doesn't show that ([doc 43](43_what_the_discs_signature_covers.md)).
V12, V14 and V19 have larger maps, 132 to 223 MB as stored, though for software 11.

With `--allow-overflow` only street tiles and house numbers now go past the block. Every index, search list, place and
zoomed-out road stays in front of it, and every grid stays where the original has it.

`--first LON LAT` puts the streets nearest that point, with their house numbers, in front of the block first. Without it the room goes to the west
coast. On the 2004 disc with every street in Australia, from central Melbourne, it holds 2,808 of 15,335 street tiles: everything within 305 km.
So a unit that can't read past the block should still have one whole area. Whether the car's 0910 can is what that disc is for; it hasn't been tried yet.

On the four genuine discs the licensing block is at the end of the map: at most three small tables follow it, and no streets. So no factory disc shows a unit reading
streets past it.

**V9.41 can.** It is from November 2003, the oldest software we have and the nearest to 0910. Its block store (`db_con`), disc reader (`db_bh_read`) and unpacker
(`db_pub`) were run together on the Mac on that disc image, with a stand-in for the operating system and the drive. Asked for blocks by address, as another program in the unit
would ask, and compared with V9.80's unpacker (street tiles), zlib or the bytes on the disc:

| Disc | Blocks | Result |
|---|---|---|
| All of Australia, past the licensing block | all 21,267 | all the same, about 120 million bytes |
| The same disc, in front of the block | a spread of 1,312 | all the same but the root |
| The original | a spread of 351 | all the same but the root |
| Disc 11, its moved street grid | all 11 | all the same |
| All of Australia with one byte changed in 71 blocks | those 71 | 69 noticed; the other two changes were in padding and in a zlib checksum |

The root "differs" because V9.41 keeps the first 512 bytes from start-up and answers with those. It does the same on the original.

In the code, the reader goes to the position it is given and reads the length it is given. No step compares the position with a limit, and the
licensing block isn't mentioned.

**V9.41 reads only the 2004 layout** (measured 2 January 2027). It gives no block at all from VDO's own V12, V14 and V19, nor from ours. `BIBLIOGR` says which software
release a disc needs (`BSW-CA-REL`): 10 on the 2004 disc, 11 on the other three, and V9.41 stops there. With that number changed to 10 on a scratch copy it goes on, then
misreads the start of `carindb` and crashes, because those three keep the map packed and the 2004 disc doesn't. So it says nothing about blocks past the licence
on the newer layouts.

Not run in V9.41: the signature check, drawing, searching and route planning. In 0910, which we don't have, that the same holds is an inference.

## Names and numbers

The unit shows the first name a road lists. On the original, roads in town lead with the name ("king street", then
"a60") and country roads with the number: 22,920 of 23,394. The builder led with the number on every main road, because of a small
sample, so city streets showed only their number on every disc up to Fresh Start 5. Fixed, with a test and a rule in `check_rules.py`.

## House numbers

`dbq` 0x36BA8 takes a street from the search list and a number, and gives back the road and the side. Asked for numbers
that are on a road of that street:

| Disc | Right road |
|---|---|
| Original | 567 of 567 |
| V12 | 621 of 621 |
| V14 | 772 of 772 |
| V19 | 2,613 of 2,620 |
| Fresh Start 5 | 22,822 of 22,822 |

V19's seven are its own data: the road has an even number at one end of a side and an odd one at the other, the unit
chooses a side by odd or even, and offers the nearest number instead.

Release 34 (V14, V19) moved the number ranges out of the street lists into table 0x29. A street record's run header there is
`(u16 where the first 0x29 address is, u16 offset in that unit, u16 count)`. The ranges are 16 bytes: the four numbers,
`u32` tile, `u16` first road, `u16` count. They run on into the next unit, whose address is at +4 of the unit's own header at 8.
Releases 27 and 32 use 24 bytes, with the tile's centre first. The number records in 0x04 are the same on all four.

### The same address on our disc and theirs

Of addresses sampled across the original, our first whole-country build had 91% (5,299 of 5,827), 23 m apart in the middle case. Of V19's
Australian ones it had 77% (9,858 of 12,862), 31 m apart; the sample is by tile, so mostly country roads. V19 also covers New Zealand.

Some of the gap was ours. Names were compared with their spaces and punctuation, so "O'Brien Street" didn't match "OBRIEN STREET"
and "Frankston-Flinders Road" didn't match itself without the hyphen: 84,650 addresses under 3,404 names. Only letters and digits count now.

## Service roads with a name

In the few blocks around Bourke and Elizabeth Streets in Melbourne the original has 94 street names, V19 has 107 and
Fresh Start 5 has 21. Around random spots, 92% to 96% of the names on both the 2004 and 2012 discs were on ours. Of 48 missing ones
looked up, 23 are in OpenStreetMap as service roads and the rest aren't there by that name. They aren't only lanes: Baroda Street in
Sydney and a whole estate in Narellan are among them.

So a service road with a name now counts as a street (44,135 of them, on the street level only). Driveways, car-park aisles,
private roads and anything without a name still don't, unless a street can only be reached that way.

## Islands

All 6,454 street tiles of the original have a neighbour, so the build leaves out streets in a tile that has none. On the
whole-country build that is 281 roads, among them Rottnest Island's and Bulwer's. The original has Rottnest: its tile is
joined to the mainland by one edge node. V19 has a street tile with no neighbour at all (Palm Island), and V9.80 draws it.
So a lone tile is allowed on the newest disc; whether software 10 accepts one is not known.
