"""Read real streets for the demo suburbs out of an OpenStreetMap extract.

usage: extract_suburbs.py <extract.osm.pbf> <out.json> name:lon:lat [name:lon:lat ...]

Every way carries the share of its nodes created after CUTOFF. Node ids only ever go up, so
the id in use at the cutoff date splits old drawing from new. It is measured from the extract:
the highest node in any way first uploaded (version 1) in the last days before the cutoff.
"""
import datetime, json, math, sys
import osmium

CUTOFF = datetime.datetime(2017, 1, 1, tzinfo=datetime.timezone.utc)
HALF_WIDTH_KM, HALF_HEIGHT_KM = 3.0, 2.0
KEYS = ("highway", "railway", "waterway", "natural", "leisure", "landuse", "amenity")

source, out = sys.argv[1:3]
places = []
for item in sys.argv[3:]:
    name, lon, lat = item.split(":")
    places.append((name, float(lon), float(lat), []))

highest_node = 0
ways = osmium.FileProcessor(source).with_locations("flex_mem") \
    .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)) \
    .with_filter(osmium.filter.KeyFilter(*KEYS))
for way in ways:
    nodes = way.nodes
    if way.version == 1 and CUTOFF - datetime.timedelta(days=10) < way.timestamp < CUTOFF:
        highest_node = max(highest_node, max(n.ref for n in nodes))
    first = nodes[0]
    if not first.location.valid():
        continue
    for name, lon, lat, found in places:
        kx = 111.32 * math.cos(math.radians(lat))
        if abs(first.lon - lon) * kx > HALF_WIDTH_KM + 1.5 or abs(first.lat - lat) * 110.95 > HALF_HEIGHT_KM + 1.5:
            continue
        points = [(round((n.lon - lon) * kx, 4), round((lat - n.lat) * 110.95, 4)) for n in nodes if n.location.valid()]
        found.append({"tags": {k: v for k, v in way.tags if k in KEYS + ("name", "ref", "service", "tunnel")},
                      "refs": [n.ref for n in nodes], "pts": points})
json.dump({"cutoff_node": highest_node, "places": {n: f for n, _, _, f in places}}, open(out, "w"))
print("cutoff node", highest_node)
for name, _, _, found in places:
    roads = [w for w in found if "highway" in w["tags"]]
    new = [w for w in roads if sum(r > highest_node for r in w["refs"]) > 0.8 * len(w["refs"])]
    print(name, len(found), "ways", len(roads), "roads", len(new), "new")
