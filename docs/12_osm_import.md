# Phase 6c: OpenStreetMap import (roads)

Date: 2026-11-04. Code: `openlion/osm_import.py`. Test: `tests/osm_region.py`. Needs `pip install osmium` and an OSM extract (tested with Geofabrik `australia-latest.osm.pbf`, 973 MB, 2026-11-04). OSM data © OpenStreetMap contributors, ODbL.

## What it does

```
.osm.pbf --read()--> routable ways + turn-restriction relations
         --build_graph()--> openlion Graph + new seginfo table
         --main_roads.join()--> each wider level one network (report 45)
         --layers.derive()--> mg1..mg4 graphs
         --tiler.tile()--> auz.mp0, auz.mg1..mg4
```

1. **Read:** routable `highway=*` ways (excluding parking aisles, driveways without a public name, drive-throughs, areas, and roads closed or private to cars: the most specific of `motorcar`, `motor_vehicle`, `vehicle` and `access` decides), with node locations. Locations are cached in C++, and osmium filters stop untagged nodes reaching Python. A bounding box keeps ways with any node inside. Reading all of Australia takes about 3.5 minutes. `road_choice.finish()` then adds car ferries and the car park lanes a street depends on, and leaves out unnamed roads nothing leads to ([report 45](45_route_planning.md)).
2. **Split at junctions:** a node shared by two ways, or a way end, becomes a graph node. Points in between become shape points. Junctions that land on the same point of the card's grid (under a metre apart) are joined into one. Pieces are also cut every 440 shape points, and closed pieces are split in the middle (the format has no self-loops).
3. **Orient:** each segment runs from its smaller-(lon, lat) end. The one-way direction (`oneway`, `-1`, implied by motorway and roundabouts) is converted to `drivable_lower`/`drivable_upper` relative to that orientation.
4. **Attributes:** `seginfo` records are built from tags and de-duplicated into a fresh `.si` table (73 records for inner Melbourne):

   | OSM | rank | class |
   |---|---|---|
   | motorway | 4 | 0 freeway |
   | trunk | 3 | 1 |
   | primary | 2 | 1 |
   | secondary | 2 | 2 |
   | tertiary | 1 | 2 |
   | residential, unclassified, living_street, service, road | 0 | 3 |
   | track | 0 | 7 |
   | busway | 0 | 8 |
   | *_link | one below the road it serves | 6 ramp off a motorway, otherwise 2, or 3 for tertiary_link ([report 47](47_guidance_and_places.md)) |
   | car ferry | the lower of the roads it joins | 9 |

   Ranks are calibrated against the factory data over inner Melbourne. Factory km per rank 4/3/2/1 = 19/49/196/68; OSM motorway/trunk/primary+secondary/tertiary = 35/41/210/145. Also: `restclass = 3` for unsealed surfaces and tracks; `toll_road` from `toll=yes` on toll roads, not park roads ([report 45](45_route_planning.md)); `urban`/`detailedcity` by the number of junctions around, and marks for junctions, tunnels and long bridges ([report 47](47_guidance_and_places.md)); `dbldig` for one-way motorway/trunk/primary carriageways; `landmark = 2` for `junction=roundabout` (see below).

   **Roundabouts.** The factory data marks roundabout segments with `landmark = 2`. Checked over Canberra: of 1,780 factory segments lying along OSM `junction=roundabout` ways, 77% have `landmark = 2`, against 0% of the other 25,112 segments (the rest of the 1,780 are approach roads caught by the loose position match). Before this was set, OpenLion cards had no roundabouts as far as the unit could tell: going straight through one was announced as "turn left, then turn left".
5. **Length** in feet along the polyline (haversine).
6. **Arms** at each node: clockwise by the bearing of the first step away, starting nearest north.
7. **Masks** (`restr_left/right`): at every node with ≥ 2 arms, forbid any exit onto a one-way against its direction. That includes the U-turn on a one-way road; on a two-way road it's allowed, as on the factory cards ([report 30](30_card_years.md)).
8. **Speed limits** from `maxspeed` (km/h or mph) into the `adas` list. The list has one limit for both directions, so a road with a different one each way (`maxspeed:forward`, `maxspeed:backward`) gets the lower. Of 2,365,271 Australian roads (January 2027), 491 have two.
9. **Turn restrictions:** `type=restriction` relations that hold for cars at all hours. `no_*` bans the to-way's arm; `only_*` bans every other arm, the U-turn back included. Duplicates are merged. Bans at one junction go into the masks of step 7, bans over several roads into the turn list, as on the factory cards. A ban that leaves no way on is dropped ([report 45](45_route_planning.md)).

## Results: inner Melbourne (144.95–145.06°E, 37.86–37.79°S)

With calibrated ranks and driveways excluded:

| | |
|---|---|
| OSM ways kept | 16,661 |
| Graph | 20,818 nodes, 27,152 segments, 71 seginfo records |
| Speed limits | 15,228 segments (**56%**; factory data has 38% of segments overall) |
| Turn restrictions | 585 (33 relations skipped as ambiguous) |
| mp0 written | 479 KB; read back identical (segments, nodes, turns) |
| mg1 / mg2 / mg3 / mg4 | 13,838 / 8,882 / 1,891 / 183 segments, each read back identical |

The render (`openlion.render` on the new mp0 + .si) closely matches the factory render of the same area: freeways rank 4, Hoddle St / Punt Rd / Eastern Fwy rank 3, the arterial grid rank 2. Before calibration (trunk = 4, primary = 3), too many roads came out as high rank.

## Not yet done

- **Street names** and the address search (`.rd`, `.str`, cities, speller trees) for OSM data: needs suburb polygons and the city model (report 10).
- Signposts (`destination`, `junction:ref`), lanes (`lanes`, `turn:lanes`), POIs, `.fea` background (water, parks, rail).
- ~~Speed defaults where OSM has no `maxspeed`~~: decided 2026-11-05 not to add any. Limits come from OSM tags, plus (optionally) government speed zone registers where OSM has none: see [22](22_gov_speed_zones.md).
- Long ways crossing many parcels are fine. A node with more than 8 arms, the most the format holds, is split into several with connectors between them; turn bans are carried across. Australia has none (January 2027).
- A full-Australia run (done in report 15).
