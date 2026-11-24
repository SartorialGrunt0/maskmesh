# MaskMesh pure-geometry core.
#
# Decides WHICH lattice cells get probed during adaptive bed meshing and HOW
# the surviving probe results are re-expanded into a full rectangular mesh.
# Importable without klippy; the klippy extra (mask_mesh.py) re-exports it.
#
# Coordinates: polygons are closed rings of (x, y) tuples (last point != first).
# Grids: grid_xs / grid_ys are the sorted unique lattice coordinates;
# membership rows follow grid_ys order, columns follow grid_xs order
# (matching stock bed_mesh row-major base_points).

import math


def point_in_polygon(x, y, poly, holes=()):
    """Ray-cast crossing-number point-in-polygon with hole support.

    Boundary semantics: a point exactly ON any edge (outer or hole) counts
    as INSIDE. This is an implementation detail made moot in practice by the
    dilation margin. Implemented as an explicit on-edge test followed by the
    parity cast, so winding order is irrelevant.
    """
    for ring in (poly, *holes):
        if _on_edge(x, y, ring):
            return True
    if _crossings(x, y, poly) % 2 == 0:
        return False
    for ring in holes:
        if _crossings(x, y, ring) % 2:
            return False
    return True


def _on_edge(x, y, ring, eps=1e-9):
    n = len(ring)
    for i in range(n):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % n]
        if _seg_dist(x, y, ax, ay, bx, by) <= eps:
            return True
    return False


def _crossings(x, y, ring):
    n = 0
    px, py = ring[-1]
    for qx, qy in ring:
        if (py > y) != (qy > y):
            # x coord of the edge at scanline y (edge strictly crosses)
            xint = px + (y - py) * (qx - px) / (qy - py)
            if x < xint:
                n += 1
        px, py = qx, qy
    return n


def _seg_dist(x, y, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == 0.0 and dy == 0.0:
        return math.hypot(x - ax, y - ay)
    t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(x - (ax + t * dx), y - (ay + t * dy))


def dist_to_polygons(x, y, polygons):
    """Distance from (x, y) to the nearest edge of any polygon; 0.0 if
    inside or on any polygon."""
    best = math.inf
    inside = False
    for poly in polygons:
        if point_in_polygon(x, y, poly):
            return 0.0
        n = len(poly)
        for i in range(n):
            ax, ay = poly[i]
            bx, by = poly[(i + 1) % n]
            d = _seg_dist(x, y, ax, ay, bx, by)
            if d < best:
                best = d
    return best


def build_membership(grid_xs, grid_ys, polygons, margin=0.0):
    """Boolean lattice: cell kept = inside ANY polygon OR within `margin`
    of any polygon edge (inclusive of the boundary)."""
    if not polygons:
        return [[False] * len(grid_xs) for _ in grid_ys]
    rows = []
    for y in grid_ys:
        row = []
        for x in grid_xs:
            kept = any(point_in_polygon(x, y, poly) for poly in polygons)
            if not kept and margin > 0.0:
                kept = dist_to_polygons(x, y, polygons) <= margin + 1e-9
            row.append(kept)
        rows.append(row)
    return rows


def build_membership_multi(grid_xs, grid_ys, objects, margin=0.0):
    """Same, over a list of (polygon, holes) object rings. Evaluated
    per-object and unioned: a hole inside one object may be filled by
    another object's polygon. Dilation uses the outer rings' edges."""
    if not objects:
        return [[False] * len(grid_xs) for _ in grid_ys]
    rows = []
    for y in grid_ys:
        row = []
        for x in grid_xs:
            kept = False
            for poly, holes in objects:
                if point_in_polygon(x, y, poly, holes):
                    kept = True
                    break
                if (margin > 0.0
                        and dist_to_polygons(x, y, [poly]) <= margin + 1e-9):
                    kept = True
                    break
            row.append(kept)
        rows.append(row)
    return rows


def _row_runs(membership):
    """Maximal kept-cell runs: list of (row, col_start, col_end) inclusive."""
    runs = []
    for r, row in enumerate(membership):
        c = 0
        while c < len(row):
            if row[c]:
                c0 = c
                while c < len(row) and row[c]:
                    c += 1
                runs.append((r, c0, c - 1))
            else:
                c += 1
    return runs


def plan_probe_path(membership):
    """Order kept cells as run-contiguous travel: each row-run is walked in
    one direction exactly once; runs are visited nearest-neighbor to the
    previous run's exit point, entering from the nearer end. Returns a list
    of (row, col) in path order."""
    runs = _row_runs(membership)
    if not runs:
        return []
    # start at the first kept cell in row-major (stock) order
    start_row = next(r for (r, c0, c1) in runs)
    runs.sort(key=lambda rc: (rc[0] != start_row, rc))
    remaining = list(runs)
    first = remaining.pop(0)
    r, c0, c1 = first
    path = [(r, c) for c in range(c0, c1 + 1)]
    cur = (r, c1)
    while remaining:
        # nearest end of each remaining run to current position
        best = None
        for run in remaining:
            rr, rc0, rc1 = run
            for entry, exit_ in (((rr, rc0), (rr, rc1)),
                                 ((rr, rc1), (rr, rc0))):
                d = math.dist(cur, entry)
                if best is None or d < best[0]:
                    best = (d, run, entry, exit_)
        _, run, entry, exit_ = best
        remaining.remove(run)
        rr, ca, cb = run
        cols = (range(ca, cb + 1) if entry[1] == ca
                else range(cb, ca - 1, -1))
        path.extend((rr, c) for c in cols)
        cur = exit_
    return path


def build_fill_plan(base_points, membership, path):
    """Pre-compute, for every masked cell, the anchors used to extrapolate
    its z at finalize time.

    Anchor precedence (documented load-bearing rule):
      1. same-row nearest kept cells left and right (overhang rule:
         bounds every span to 1 cell + margin);
      2. same-column nearest kept cells above and below (mirrors rule 1
         for a fully-masked row);
      3. 2-D IDW over the 4 nearest kept cells (corner cases).

    Returns {'path': path, 'fill': {(r, c): [(r, c), ...]}}; expansion uses
    inverse-distance weights between the listed anchors."""
    nrows = len(membership)
    ncols = len(membership[0]) if nrows else 0
    xs = [p[0] for p in base_points[:ncols]]
    ys = [base_points[r * ncols][1] for r in range(nrows)]
    fill = {}
    for r in range(nrows):
        for c in range(ncols):
            if membership[r][c]:
                continue
            left = next((cc for cc in range(c - 1, -1, -1)
                         if membership[r][cc]), None)
            right = next((cc for cc in range(c + 1, ncols)
                          if membership[r][cc]), None)
            if left is not None and right is not None:
                fill[(r, c)] = [(r, left), (r, right)]
                continue
            above = next((rr for rr in range(r - 1, -1, -1)
                          if membership[rr][c]), None)
            below = next((rr for rr in range(r + 1, nrows)
                          if membership[rr][c]), None)
            if above is not None and below is not None:
                fill[(r, c)] = [(above, c), (below, c)]
                continue
            # 2-D IDW over the 4 nearest kept cells
            kept_rc = [(rr, cc) for rr in range(nrows)
                       for cc in range(ncols) if membership[rr][cc]]
            d0, d1 = xs[c] if xs else c, ys[r] if ys else r
            kept_rc.sort(key=lambda rc:
                         (d0 - xs[rc[1]]) ** 2 + (d1 - ys[rc[0]]) ** 2
                         if xs and ys else
                         (c - rc[1]) ** 2 + (r - rc[0]) ** 2)
            fill[(r, c)] = kept_rc[:4]
    return {'path': path, 'fill': fill, 'ncols': ncols}


def expand_positions(base_points, plan, positions):
    """Expand probed results back to full-grid length, aligned to
    base_points' row-major order (this is what lets stock
    bed_mesh.probe_finalize run unmodified on the zip/length checks).

    positions: probe z values in `plan['path']` order (len == kept count).
    Returns list of [x, y, z] — kept cells carry their probed z at
    coord-identical [x, y] (so stock's isclose(0.5) coord check passes
    exactly); masked cells carry the inverse-distance-weighted mean of
    their plan anchors."""
    ncols = plan['ncols']
    zmap = {rc: z for rc, z in zip(plan['path'], positions)}
    out = []
    for idx, (x, y) in enumerate(((p[0], p[1]) for p in base_points)):
        r, c = divmod(idx, ncols)
        if (r, c) in zmap:
            out.append([x, y, zmap[(r, c)]])
            continue
        anchors = plan['fill'][(r, c)]
        num = den = 0.0
        for (ar, ac) in anchors:
            ax = base_points[ar * ncols + ac][0]
            ay = base_points[ar * ncols + ac][1]
            d = math.hypot(x - ax, y - ay)
            w = 1.0 / d if d > 1e-9 else 1e9
            num += w * zmap[(ar, ac)]
            den += w
        out.append([x, y, num / den])
    return out

