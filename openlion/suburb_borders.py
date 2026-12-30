"""Streets along a suburb border (report 46). The factory cards list such a street, with its house
numbers, under the suburb on each side; the middle of the road is in only one of them."""
import math

CELL = 256              # deg * 1e5 (~280 m): the squares a border runs through
SIDE = 20               # deg * 1e5 (~22 m): from the middle of the road to the houses beside it
APART = 250             # deg * 1e5 (~280 m): how far apart to look along a road piece, at least LOOKS times
LOOKS = 3
MAX_BESIDE = 2          # a road piece can hold only so many links


class Borders:
    """areas: an osm_names.AreaIndex of the suburbs."""

    def __init__(self, areas):
        self.areas, self.cells = areas, set()
        for area in areas.areas:
            for outer, inners in area.rings:
                for ring in (outer, *inners):
                    self._mark(list(ring))

    def _mark(self, ring):
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            steps = 1 + max(abs(x2 - x1), abs(y2 - y1)) // (CELL // 2)
            for k in range(steps + 1):
                self.cells.add(((x1 + (x2 - x1) * k // steps) // CELL, (y1 + (y2 - y1) * k // steps) // CELL))

    def _near(self, points):
        """Whether a border may pass within SIDE of the line. Its square and the ones around it are enough."""
        for x, y in points:
            cx, cy = x // CELL, y // CELL
            if any((gx, gy) in self.cells for gx in (cx - 1, cx, cx + 1) for gy in (cy - 1, cy, cy + 1)):
                return True
        return False

    def beside(self, line, own):
        """[(suburb, a point in it)]: the suburbs other than `own` on either side of a road piece,
        the one with most of it first."""
        spots = _spots(line)
        if not self._near([(x, y) for x, y, _, _ in spots]):
            return []
        found = {}
        for x, y, across, up in spots:
            for sign in (1, -1):
                point = round(x + sign * across), round(y + sign * up)
                suburb = self.areas.find(*point)
                if suburb is not None and suburb != own:
                    found.setdefault(suburb, []).append(point)
        order = sorted(found, key=lambda suburb: (-len(found[suburb]), suburb))
        return [(suburb, found[suburb][0]) for suburb in order[:MAX_BESIDE]]


def _spots(line):
    """[(x, y, step x, step y)] evenly along the line; the step leads SIDE away from it, square to it."""
    kx = math.cos(math.radians(line[0][1] / 1e5))       # a degree of longitude is shorter
    lengths = [math.hypot((x2 - x1) * kx, y2 - y1) for (x1, y1), (x2, y2) in zip(line, line[1:])]
    total, out = sum(lengths), []
    looks = max(LOOKS, round(total / APART))
    for k in range(looks):
        left = (k + 0.5) * total / looks
        for ((x1, y1), (x2, y2)), length in zip(zip(line, line[1:]), lengths):
            if length and left <= length:
                part = left / length
                out.append((x1 + (x2 - x1) * part, y1 + (y2 - y1) * part,
                            -SIDE * (y2 - y1) / length / kx, SIDE * (x2 - x1) * kx / length))
                break
            left -= length
    return out
