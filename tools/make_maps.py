"""Turn extract_suburbs.py output into assets/maps.js: SVG paths, one unit = 2 metres.

usage: make_maps.py <out.js> <extract.json> [<extract.json> ...]
"""
import json, math, sys

W, H, SCALE = 3000, 2000, 500.0          # 6 km x 4 km
CLASS = {"motorway": "major", "trunk": "major", "motorway_link": "link", "trunk_link": "link",
         "primary": "main", "primary_link": "link", "secondary": "main", "secondary_link": "link",
         "tertiary": "mid", "tertiary_link": "mid", "residential": "street", "unclassified": "street",
         "living_street": "street"}
PARK = {"park", "recreation_ground", "nature_reserve", "golf_course", "pitch", "forest", "grass", "wood",
        "wetland", "scrub", "village_green", "garden"}

def simplify(p, tol=0.9):
    if len(p) < 3:
        return p
    (ax, ay), (bx, by) = p[0], p[-1]
    dx, dy = bx - ax, by - ay
    d = math.hypot(dx, dy)
    best, at = -1, 0
    for i, (x, y) in enumerate(p[1:-1], 1):
        e = abs(dx * (y - ay) - dy * (x - ax)) / d if d else math.hypot(x - ax, y - ay)
        if e > best:
            best, at = e, i
    if best <= tol:
        return [p[0], p[-1]]
    return simplify(p[:at + 1], tol)[:-1] + simplify(p[at:], tol)

def path(pts, close=False):
    p = [(W / 2 + x * SCALE, H / 2 + y * SCALE) for x, y in pts]
    if max(x for x, _ in p) < -40 or min(x for x, _ in p) > W + 40 or max(y for _, y in p) < -40 or min(y for _, y in p) > H + 40:
        return ""
    if close:                              # split the loop so simplify has two ends to hold
        m = len(p) // 2
        p = simplify(p[:m + 1])[:-1] + simplify(p[m:])
    else:
        p = simplify(p)
    q = [(round(x), round(y)) for x, y in p]
    s, last = f"M{q[0][0]} {q[0][1]}", q[0]
    for x, y in q[1:]:
        if (x, y) != last:
            s += f"l{x - last[0]} {y - last[1]}".replace(" -", "-")
            last = (x, y)
    return s + ("z" if close else "")

def length_inside(pts):
    t = 0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        if abs((x1 + x2) / 2) < 3 and abs((y1 + y2) / 2) < 2:
            t += math.hypot(x2 - x1, y2 - y1)
    return t

result = {}
for source in sys.argv[2:]:
    data = json.load(open(source))
    cutoff = data["cutoff_node"]
    for name, ways in data["places"].items():
        layers, km, names, labels = {}, {"old": 0, "new": 0}, {"old": set(), "new": set()}, {}
        drawn_later = lambda w: sum(r > cutoff for r in w["refs"]) > 0.8 * len(w["refs"])
        # A road that keeps its name on an older stretch was redrawn or widened, not added.
        existing = {w["tags"].get("name") for w in ways if w["tags"].get("highway") in CLASS and not drawn_later(w)} - {None}
        for w in ways:
            t, pts = w["tags"], w["pts"]
            if len(pts) < 2:
                continue
            road = CLASS.get(t.get("highway"))
            if road:
                name_known = t.get("name") in existing or (not t.get("name") and CLASS[t["highway"]] != "street")
                age = "new" if drawn_later(w) and not name_known else "old"
                d = path(pts)
                if not d:
                    continue
                layers.setdefault(f"{road}_{age}", []).append(d)
                inside = length_inside(pts)
                km[age] += inside
                if inside and t.get("name"):
                    names[age].add(t["name"])
                if road in ("major", "main", "mid") and t.get("name") and inside > 0.15:
                    a = labels.setdefault(t["name"], [0, None, road])
                    if inside > a[0]:
                        labels[t["name"]] = [inside, pts, road]
            elif t.get("railway") in ("rail", "light_rail") and not t.get("service"):
                layers.setdefault("rail", []).append(path(pts))
            elif t.get("waterway") in ("river", "stream", "creek", "canal"):
                layers.setdefault("creek", []).append(path(pts))
            elif w["refs"][0] == w["refs"][-1] and len(pts) > 3:
                kinds = {t.get("leisure"), t.get("landuse"), t.get("natural")}
                layer = "water" if kinds & {"water", "basin", "reservoir"} else "park" if kinds & PARK else \
                    "school" if t.get("amenity") in ("school", "college", "university") else None
                if layer:
                    layers.setdefault(layer, []).append(path(pts, True))
        put = []
        for label, (inside, pts, road) in sorted(labels.items(), key=lambda kv: -kv[1][0])[:22]:
            seg = max(zip(pts, pts[1:]), key=lambda s: math.dist(*s) if abs(s[0][0]) < 2.8 and abs(s[0][1]) < 1.8 else 0)
            (x1, y1), (x2, y2) = seg
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
            angle = angle - 180 if angle > 90 else angle + 180 if angle <= -90 else angle
            put.append([label, round(W / 2 + (x1 + x2) / 2 * SCALE), round(H / 2 + (y1 + y2) / 2 * SCALE), round(angle), road])
        only_new = names["new"] - names["old"]
        result[name] = {"layers": {k: "".join(v) for k, v in layers.items()}, "labels": put,
                        "kmNew": round(km["new"]), "kmOld": round(km["old"]), "streetsNew": len(only_new)}
        print(name, {k: result[name][k] for k in ("kmNew", "kmOld", "streetsNew")}, sum(map(len, result[name]["layers"].values())) // 1024, "KB")
open(sys.argv[1], "w").write("window.SUBURBS=" + json.dumps(result, separators=(",", ":"), ensure_ascii=False) + ";\n")
