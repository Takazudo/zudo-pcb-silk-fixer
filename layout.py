"""Deterministic label placement in KiCad board coordinates (millimetres)."""

from dataclasses import dataclass
from math import ceil, hypot

EPS = 1e-6


@dataclass(frozen=True)
class Placement:
    x: float
    y: float
    angle: float
    box: tuple


def distance(a, b):
    return hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3]))


def expand(rect, d):
    left, t, r, b = rect
    return left - d, t - d, r + d, b + d


def bounds(rects):
    return tuple(op(col) for op, col in zip((min, min, max, max), zip(*rects)))


def crosses(edge, rect):
    """Clip a segment against a closed box, including a tiny slot inside it."""
    (x, y), (u, v) = edge
    lo, hi = 0.0, 1.0
    for origin, delta, start, end in ((x, u - x, rect[0], rect[2]), (y, v - y, rect[1], rect[3])):
        if abs(delta) < EPS:
            if not start <= origin <= end:
                return False
        else:
            limits = ((start - origin) / delta, (end - origin) / delta)
            lo, hi = max(lo, min(limits)), min(hi, max(limits))
            if lo > hi:
                return False
    return True


class Outline:
    """Even-odd fill for KiCad's closed outline rings and holes."""

    def __init__(self, rings):
        if not rings or any(len(r) < 3 for r in rings):
            raise ValueError("Need a valid closed Edge.Cuts outline")
        self.edges = [(p, q) for ring in rings for p, q in zip(ring, ring[1:] + ring[:1])]
        self.extent = bounds([(x, y, x, y) for (x, y), _ in self.edges])

    def fits(self, box, margin):
        left, t, r, b = rect = expand(box, margin)
        min_x, top, right, bottom = self.extent
        if left <= min_x or t <= top or r >= right or b >= bottom:
            return False
        inside = False
        for edge in self.edges:
            (x, y), (u, v) = edge
            if max(y, v) < t or min(y, v) > b or max(x, u) < left:
                continue
            if min(x, u) <= r and crosses(edge, rect):
                return False
            if (y > t) != (v > t) and x + (t - y) * (u - x) / (v - y) > left:
                inside = not inside
        return inside


def reasons(rect, outline, obstacles, placed, gap, edge, body_gap):
    problems = set()
    if not outline.fits(rect, edge):
        problems.add("outline")
    for kind, other in obstacles:
        if distance(rect, other) < (body_gap if kind == "body" else gap) - EPS:
            problems.add(kind)
    if any(distance(rect, other) < gap - EPS for other in placed):
        problems.add("reference")
    return sorted(problems)


def point(entry, x, y, angle):
    left, t, r, b = entry["local"][angle]
    return Placement(x, y, angle, (x + left, y + t, x + r, y + b))


def candidates(entry, gap, reach, step):
    """Enumerate centred and offset candidates outside all four sides."""
    left, t, r, b = entry["owner"]
    cx, cy = (left + r) / 2, (t + b) / 2
    for angle, (x0, y0, x1, y1) in entry["local"].items():
        for vertical in (False, True):
            across = (b - t if vertical else r - left) / 2
            # Oversized parts need positions along the whole edge.
            for n in range(ceil((across + 1) / step) + 1):
                for shift in [0] if n == 0 else [n * step, -n * step]:
                    for i in range(1 + int((reach - gap) / step)):
                        space = gap + i * step + 0.002
                        if vertical:
                            points = [(left - space - x1, cy + shift), (r + space - x0, cy + shift)]
                        else:
                            points = [(cx + shift, t - space - y1), (cx + shift, b + space - y0)]
                        score = 2 * space + abs(shift) * 0.48 + (angle == 90) * 0.18
                        score += 0.16 * (vertical != (angle == 90))
                        for x, y in points:
                            yield score, point(entry, round(x, 5), round(y, 5), angle)


def plan(entries, outline, obstacles, opts, policy):
    # Kept overflow labels must not collide with newly moved labels. Reserve
    # their original boxes and retry. Each retry freezes at least one label.
    frozen = set()
    while True:
        request = dict(policy, keep=sorted(set(policy.get("keep", [])) | frozen))
        result = _plan(entries, outline, obstacles, opts, request)
        more = {r for r, (action, _) in result.items() if action == "unresolved"}
        if not more:
            for ref in frozen:
                result[ref] = ("unresolved", entries[ref]["original"])
            return result
        frozen.update(more)


def _plan(entries, outline, obstacles, opts, policy):
    """Preserve legal positions first, then place the most constrained labels."""
    gap, edge, body_gap = opts.gap, opts.edge, opts.body_gap
    placed, result, queue = [], {}, []
    forced = policy.get("positions", {})
    fab = set(policy.get("fab", []))
    priority = set(policy.get("priority", []))
    keep = set(policy.get("keep", []))
    for name, entry in sorted(entries.items()):
        cur = entry["original"]
        if name in keep or entry["locked"]:
            if name in fab or name in forced:
                raise ValueError("Locked or protected reference: " + name)
            result[name] = ("fixed", cur)
            placed.append(cur.box)
        elif name in fab:
            result[name] = ("fab", None)
    for name in sorted(entries.keys() & forced.keys()):
        dest = point(entries[name], *forced[name])
        issues = reasons(dest.box, outline, obstacles, placed, gap, edge, body_gap)
        if issues:
            raise ValueError(f"Invalid requested position for {name}: {issues}")
        result[name] = ("pinned", dest)
        placed.append(dest.box)
    for name in sorted(entries, key=lambda r: (r not in priority, r)):
        if name in result:
            continue
        entry = entries[name]
        cur = entry["original"]
        if not opts.reflow and not reasons(cur.box, outline, obstacles, placed, gap, edge, body_gap):
            result[name] = ("unchanged", cur)
            placed.append(cur.box)
        else:
            queue.append(name)

    # Index counts by independent legal choices, then avoid crowding neighbours.
    choices = {}
    for name in queue:
        e = entries[name]
        reach = opts.reach + max(max(map(abs, local)) for local in e["local"].values()) * 2 + 3
        near = [(k, b) for k, b in obstacles if distance(e["owner"], b) < reach]
        fixed = [b for b in placed if distance(e["owner"], b) < reach]
        slots = {}
        for cost, proposal in candidates(e, body_gap, opts.reach, opts.step):
            key = (round(proposal.x * 2), round(proposal.y * 2), proposal.angle)
            if key in slots and slots[key][0] <= cost:
                continue
            if (
                any(
                    distance(proposal.box, b) < (body_gap if k == "body" else gap) - EPS for k, b in near
                )
                or any(distance(proposal.box, b) < gap - EPS for b in fixed)
                or not outline.fits(proposal.box, edge)
            ):
                continue
            slots[key] = (cost, proposal)
        choices[name] = sorted(slots.values(), key=lambda v: (v[0], v[1].x, v[1].y, v[1].angle))

    for name in sorted(queue, key=lambda r: (r not in priority, len(choices[r]), r)):
        for _, p in choices[name]:
            if not reasons(p.box, outline, obstacles, placed, gap, edge, body_gap):
                result[name] = ("moved", p)
                placed.append(p.box)
                break
        else:
            if opts.overflow == "fab":
                result[name] = ("overflow-fab", None)
            else:
                result[name] = ("unresolved", entries[name]["original"])
                placed.append(entries[name]["original"].box)
    return result
