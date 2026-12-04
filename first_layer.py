# MaskMesh first-layer derivation core (Phase 0).
#
# Extracts the bed-CONTACT footprint from a sliced gcode file's layer 1,
# as opposed to the slicer's MAX-XY-PROJECTION polygons
# (klippy/extras exclude_object). Importable without klippy; shared by
# scripts/corpus_report.py (offline gate) and, on gate PASS, the klippy
# extra — one parser, no dual path.
#
# Spike recipe provenance (references/first-layer-derivation.md):
#   * Layer-1 boundary: the first marker AFTER extrusion began (layer 1
#     itself STARTS with a marker, so "first marker" would yield zero).
#   * Extrusion = E increase (absolute) / E > 0 per move (relative M83).
#   * Extrusion before the first EXCLUDE_OBJECT_DEFINE is purge/prime,
#     never object contact: filtered.
#   * Arcs exist even in simple parts' layer 1: linearized from I/J
#     center params (they bound the footprint — chord-treating is banned);
#     ambiguous forms RAISE instead of guessing.
#   * Parsing stops at the end of layer 1: ~1-2k lines of a 32 MB file.
#
# Cell convention matches mask_geometry: row -> grid_ys, col -> grid_xs;
# a point maps to the nearest lattice point (Voronoi partition of the
# bed). Points outside the lattice CLAMP onto the edge — a contact patch
# beyond the mesh range must never be silently dropped.

import math

LAYER_MARKERS = (";LAYER_CHANGE",)        # Orca/Prusa family
FIRST_LAYER_END_EPS = 1e-9
ARC_STEP = math.radians(15.0)   # <=15 deg chords: circle-bound safe


class FirstLayerError(Exception):
    """Layer-1 geometry could not be established (fail loud, fall back)."""


def _fields(tokens):
    """Map gcode letter fields to floats; non-numeric tails tolerated."""
    out = {}
    for tok in tokens[1:]:
        if not tok or tok[0] not in "XYZIJEFRST":
            continue
        try:
            out[tok[0]] = float(tok[1:])
        except ValueError:
            continue
    return out


def parse_first_layer(path):
    """Extruding XY segments of layer 1 as (x0, y0, x1, y1) tuples.

    Raises FirstLayerError on unreadable files, files with no layer
    marker at all, and arcs whose geometry is ambiguous (R-without-IJ,
    full circles).
    """
    try:
        f = open(path, "r", errors="ignore")
    except OSError as exc:
        raise FirstLayerError(f"cannot read gcode file: {exc}")
    segs = []
    pre = []                 # extrusion before the first define (purge?)
    x = y = None
    e_abs = 0.0
    rel_e = False
    marker_seen = False
    started = False          # extrusion has begun (post-filter or not)
    define_seen = False      # first EXCLUDE_OBJECT_DEFINE gates purge
    try:
        with f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                if any(s.startswith(m) for m in LAYER_MARKERS):
                    # Layer 1 ENDS at the first marker that arrives
                    # after extrusion began; earlier markers (including
                    # layer 1's own opener) only arm tracking.
                    if started:
                        return _finish(segs, pre, define_seen)
                    marker_seen = True
                    continue
                if s.startswith("EXCLUDE_OBJECT_DEFINE"):
                    if not define_seen:
                        define_seen = True
                        pre.clear()          # purge before define: dropped
                    continue
                if s[0] in ";#":
                    continue
                parts = s.split()
                cmd = parts[0]
                if cmd == "M83":
                    rel_e = True
                    continue
                if cmd == "M82":
                    rel_e = False
                    continue
                if cmd == "G92":
                    if "E" in _fields(parts):
                        e_abs = _fields(parts)["E"]
                    continue
                if cmd not in ("G0", "G1", "G2", "G3"):
                    continue
                fl = _fields(parts)
                nx, ny = fl.get("X"), fl.get("Y")
                if nx is None or ny is None:
                    continue
                arc = cmd in ("G2", "G3")
                if arc:
                    arc_segs = _arc_segments(cmd, x, y, nx, ny, fl)
                    extruding = _arc_extrudes(fl, rel_e, e_abs)
                    if extruding:
                        started = True
                        (segs if define_seen else pre).extend(arc_segs)
                    if "E" in fl and not rel_e:
                        e_abs = fl["E"]
                    x, y = nx, ny
                    continue
                if rel_e:
                    extruding = fl.get("E", 0.0) > 0.0
                else:
                    ne = fl.get("E", e_abs)
                    extruding = ne > e_abs + FIRST_LAYER_END_EPS
                    e_abs = ne
                if x is not None and extruding \
                        and (nx != x or ny != y):
                    started = True
                    (segs if define_seen else pre).append((x, y, nx, ny))
                x, y = nx, ny
    except OSError as exc:
        raise FirstLayerError(f"gcode read failed mid-file: {exc}")
    if not marker_seen:
        raise FirstLayerError(
            "no layer marker found — cannot establish layer-1 boundary")
    return _finish(segs, pre, define_seen)


def _finish(segs, pre, define_seen):
    """A file that never emits EXCLUDE_OBJECT_DEFINE has no purge
    boundary to draw — its whole layer-1 extrusion stands as contact
    candidates (nothing to filter against)."""
    return segs if define_seen else pre


def _arc_extrudes(fl, rel_e, e_abs):
    """Arcs extrude unless an explicit E field says otherwise: a silent
    G2 continues the live extrusion; only an explicit no-increase E (or
    E == 0 in relative mode) marks it as a travel."""
    if "E" not in fl:
        return True
    if rel_e:
        return fl["E"] > 0.0
    return fl["E"] > e_abs + FIRST_LAYER_END_EPS


def _arc_segments(cmd, x, y, nx, ny, fl):
    """Linearize G2/G3 from I/J center offsets into <=15-deg chords.

    Raises FirstLayerError for R-without-IJ (four arcs fit — guessing is
    banned) and closed full circles (center ambiguous, warrants a look).
    """
    if x is None or y is None:
        raise FirstLayerError("arc before first XY position")
    if "I" not in fl or "J" not in fl:
        raise FirstLayerError(
            "arc without I/J center params (R-form is ambiguous)")
    cx, cy = x + fl["I"], y + fl["J"]
    r = math.hypot(x - cx, y - cy)
    if r <= FIRST_LAYER_END_EPS:
        raise FirstLayerError("arc with degenerate radius")
    if abs(nx - x) <= FIRST_LAYER_END_EPS and abs(ny - y) <= FIRST_LAYER_END_EPS:
        raise FirstLayerError("closed full-circle arc in layer 1")
    a0 = math.atan2(y - cy, x - cx)
    a1 = math.atan2(ny - cy, nx - cx)
    cw = cmd == "G2"                     # G2 clockwise, G3 counter-cw
    sweep = (a0 - a1) % (2.0 * math.pi) if cw \
        else (a1 - a0) % (2.0 * math.pi)
    n = max(2, math.ceil(sweep / ARC_STEP))
    sign = -1.0 if cw else 1.0
    pts = [(cx + r * math.cos(a0 + sign * sweep * k / n),
            cy + r * math.sin(a0 + sign * sweep * k / n))
           for k in range(n + 1)]
    pts[0] = (x, y)                      # pin endpoints exactly
    pts[-1] = (nx, ny)
    return [(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1])
            for k in range(n)]


def rasterize(segments, grid_xs, grid_ys, step_frac=0.25):
    """Lattice cells the segments pass under, as a set of (row, col).

    Sampling at step_frac of the finer lattice spacing guarantees every
    cell whose territory a segment crosses is marked (nearest-index
    mapping is a Voronoi partition). Rows follow grid_ys, cols follow
    grid_xs (mask_geometry convention)."""
    spacings = [b - a for a, b in zip(sorted(grid_xs)[:-1],
                                      sorted(grid_xs)[1:])] + \
               [b - a for a, b in zip(sorted(grid_ys)[:-1],
                                      sorted(grid_ys)[1:])]
    step = min(spacings) if spacings else 0.0
    sample = step_frac * step if step > 0 else 0.0
    xs, ys = sorted(grid_xs), sorted(grid_ys)
    cells = set()
    for x0, y0, x1, y1 in segments:
        length = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(length / sample)) if sample > 0 else 1
        for t in range(n + 1):
            px = x0 + (x1 - x0) * t / n
            py = y0 + (y1 - y0) * t / n
            cells.add((_nearest(ys, py), _nearest(xs, px)))
    return cells


def _nearest(coords, v):
    lo, hi = 0, len(coords) - 1
    if hi < 0:
        raise FirstLayerError("empty lattice")
    while lo < hi:
        mid = (lo + hi) // 2
        if abs(coords[mid] - v) >= abs(coords[mid + 1] - v):
            lo = mid + 1
        else:
            hi = mid
    return lo


def islands(cells, conn=8):
    """Connected components of a cell set (conn=8 includes diagonals)."""
    remaining = set(cells)
    nbrs = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    if conn == 8:
        nbrs += [(-1, -1), (-1, 1), (1, -1), (1, 1)]
    out = []
    while remaining:
        seed = remaining.pop()
        comp = [seed]
        stack = [seed]
        while stack:
            r, c = stack.pop()
            for dr, dc in nbrs:
                nb = (r + dr, c + dc)
                if nb in remaining:
                    remaining.discard(nb)
                    comp.append(nb)
                    stack.append(nb)
        out.append(sorted(comp))
    return out


def island_bboxes(island_list, grid_xs, grid_ys):
    """(x0, y0, x1, y1) per island over its lattice POINTS; out-of-lattice
    indices clamp onto the edge, matching rasterize's clamp policy."""
    xs, ys = sorted(grid_xs), sorted(grid_ys)

    def clamp(i, n):
        return min(max(i, 0), n - 1)

    boxes = []
    for comp in island_list:
        cols = [xs[clamp(c, len(xs))] for _, c in comp]
        rows = [ys[clamp(r, len(ys))] for r, _ in comp]
        boxes.append((min(cols), min(rows), max(cols), max(rows)))
    return boxes
