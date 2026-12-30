"""The street a place is on, where OpenStreetMap doesn't say: the nearest named road, if the nearest address
is on it too.

Checked on the places whose street OpenStreetMap does have (docs/47_guidance_and_places.md): right for 9 in
10. The nearest road alone is right for only 5 to 7 in 10 where no address is near, and a wrong street is
worse than none.
"""
import collections
import math

from . import street_names

METRES = 1.112                      # one map unit (deg * 1e5) north to south; east to west times cos(latitude)
STREET_NEAR_M, ADDRESS_NEAR_M = 50, 100
CELL = 150                          # map units: 100 m or more either way, as far south as New Zealand


def find(places, streets, addresses):
    """places: {key: (x, y)}. streets: (name, its points) for every named road piece. addresses:
    osm_addr.Addresses. -> {key: street name} for the places where the two agree."""
    close_by = _streets_near(places, streets)
    next_door = _addresses_near({key: places[key] for key in close_by}, addresses)
    nearest = {key: min(distances, key=lambda street: (distances[street], street)) for key, distances in close_by.items()}
    return {key: nearest[key] for key, street in next_door.items() if street_names.same_street(street, nearest[key])}


def _around(places):
    """{grid cell: the places in it and in the cells beside it}"""
    cells = collections.defaultdict(list)
    for key, (x, y) in places.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                cells[x // CELL + dx, y // CELL + dy].append(key)
    return dict(cells)


def _streets_near(places, streets):
    """{place: {street: metres}} of the streets within reach."""
    around, close_by = _around(places), collections.defaultdict(dict)
    for name, points in streets:
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            steps = max(abs(bx - ax), abs(by - ay)) // CELL + 1
            cells = {((ax + (bx - ax) * k // steps) // CELL, (ay + (by - ay) * k // steps) // CELL) for k in range(steps + 1)}
            for key in {key for cell in cells for key in around.get(cell, ())}:
                metres = _distance(places[key], (ax, ay), (bx, by))
                if metres <= STREET_NEAR_M and metres < close_by[key].get(name, math.inf):
                    close_by[key][name] = metres
    return {key: distances for key, distances in close_by.items() if distances}


def _addresses_near(places, addresses):
    """{place: the street of the nearest address}, where there is one close by."""
    around, nearest = _around(places), {}
    for x, y, street in zip(addresses.x, addresses.y, addresses.street):
        for key in around.get((x // CELL, y // CELL), ()):
            metres = _distance(places[key], (x, y), (x, y))
            if metres <= ADDRESS_NEAR_M and metres < nearest.get(key, (math.inf,))[0]:
                nearest[key] = metres, street
    return {key: addresses.names[street] for key, (_, street) in nearest.items()}


def _distance(p, a, b):
    """Metres from p to the line from a to b."""
    east = math.cos(math.radians(p[1] / 1e5))
    dx, dy = (b[0] - a[0]) * east, b[1] - a[1]
    px, py = (p[0] - a[0]) * east, p[1] - a[1]
    along = max(0, min(1, (px * dx + py * dy) / (dx * dx + dy * dy))) if dx or dy else 0
    return math.hypot(px - along * dx, py - along * dy) * METRES
