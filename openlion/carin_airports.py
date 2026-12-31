"""Major airports and airport terminals from an OSM extract.

Without them most airports are too far from a road to be kept: OSM marks the middle of the airfield.
"""
import collections

from . import carin_net


def read(extract):
    """(names, terminals): the names of the airports with an airport code, as carin_poi spells
    them, and each terminal building as (longitude, latitude, size), 1e-5 degrees."""
    import osmium
    import osmium.filter

    def tagged(kind):
        return osmium.FileProcessor(extract, kind).with_filter(osmium.filter.KeyFilter("aeroway"))

    def numbered(kind, ids):
        return osmium.FileProcessor(extract, kind).with_filter(osmium.filter.IdFilter(ids))

    names, part_of, ways = set(), {}, []
    for relation in tagged(osmium.osm.RELATION):
        _note_airport(relation.tags, names)
        if _is_terminal(relation.tags):             # mapped as several outlines
            part_of.update({m.ref: relation.id for m in relation.members if m.type == "w"})
    for way in tagged(osmium.osm.WAY):
        _note_airport(way.tags, names)
        if _is_terminal(way.tags):
            ways.append((way.id, [n.ref for n in way.nodes]))
    whole = {way for way, _nodes in ways}
    ways += [(w.id, [n.ref for n in w.nodes]) for w in numbered(osmium.osm.WAY, part_of) if w.id not in whole]
    ways.sort()                                     # as they are in the extract
    wanted = {node for _way, nodes in ways for node in nodes}
    places = {n.id: (round(n.location.x / 100), round(n.location.y / 100)) for n in numbered(osmium.osm.NODE, wanted)}
    corners = collections.defaultdict(list)
    for way, nodes in ways:
        corners[part_of.get(way, way)] += [places[n] for n in nodes if n in places]
    return names, [_middle_and_size(points) for points in corners.values() if points]


def _note_airport(tags, names):
    if tags.get("aeroway") == "aerodrome" and "iata" in tags and "name" in tags:
        names.add(carin_net.ascii_name(tags["name"]))


def _is_terminal(tags):
    return tags.get("aeroway") == "terminal"


def _middle_and_size(points):
    xs, ys = zip(*points)
    return (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2, (max(xs) - min(xs)) * (max(ys) - min(ys))
