"""Which places hang together. Places are numbers from 0; links are two arrays, from and to.
Plain arrays, because a country has millions of junctions and small PCs build it too."""
import array


def leading_on(count, starts, ends):
    """(first, to): the places n leads to are to[first[n]:first[n + 1]]."""
    first = array.array("i", bytes(4 * (count + 1)))
    for n in starts:
        first[n + 1] += 1
    for n in range(count):
        first[n + 1] += first[n]
    to, free = array.array("i", bytes(4 * len(starts))), first[:]
    for a, b in zip(starts, ends):
        to[free[a]] = b
        free[a] += 1
    return first, to


def round_trips(first, to):
    """(part of each place, places per part) of what leading_on() gives: in one part, every place can
    be driven to from every other (Tarjan's strongly connected components, without recursion)."""
    count = len(first) - 1
    order, low = array.array("i", bytes(4 * count)), array.array("i", bytes(4 * count))
    part, sizes = array.array("i", [-1]) * count, []
    following, waiting, seen = first[:], [], 0
    for root in range(count):
        if order[root]:
            continue
        path = [root]
        seen += 1
        order[root] = low[root] = seen
        waiting.append(root)
        while path:
            n = path[-1]
            k = following[n]
            if k < first[n + 1]:
                following[n] = k + 1
                m = to[k]
                if not order[m]:
                    seen += 1
                    order[m] = low[m] = seen
                    waiting.append(m)
                    path.append(m)
                elif part[m] < 0 and order[m] < low[n]:
                    low[n] = order[m]
                continue
            path.pop()
            if path and low[n] < low[path[-1]]:
                low[path[-1]] = low[n]
            if low[n] == order[n]:
                size, m = 0, None
                while m != n:
                    m = waiting.pop()
                    part[m] = len(sizes)
                    size += 1
                sizes.append(size)
    return part, sizes


def pieces(count, links):
    """The piece each place is in, named by one of its places. links: (from, to) pairs; direction
    doesn't matter."""
    parent = array.array("i", range(count))

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a, b in links:
        parent[find(a)] = find(b)
    for n in range(count):
        parent[n] = find(n)
    return parent
