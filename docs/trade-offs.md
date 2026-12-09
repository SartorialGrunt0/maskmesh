# Trade-offs and honest limits

The design law is *fail loud at every seam* — MaskMesh would rather refuse to
start than quietly mesh less of the bed. That protects against wrong
*machinery*; it does not remove the following limits, which are properties of
the idea, not bugs.

## Interpolated cells are reported as measured

This is the core bargain. A masked cell's Z value is reconstructed from the
probes around it and is then indistinguishable, downstream, from a measured one
— the profile, the Mainsail map and `Z_TILT` see a complete stock grid. The
margin dilation plus the fill anchors keep the error bounded for mid-print
re-levelling use, but **a masked cell sitting over a steep unmeasured gradient
is the residual risk class**, and it shows up as first-layer quality, not as an
error message.

## The mask follows the object's XY sweep, not its plastic

The slicer's `EXCLUDE_OBJECT_DEFINE` polygon is the object's **maximum XY
projection**, not its bed contact area. Real case from the corpus: a cone
standing on a Ø25 mm foot with a Ø150 mm top rim — the polygon is the Ø150 rim.
On tapered or tall parts no kept cell lands under the foot (closest probe was
35 mm outside it), while the minimum-coverage floor is satisfied by
inside-projection cells and never fires for the foot.

Stock adaptive has the identical blind spot (same polygon source, same lattice
idea), so this is **no regression**, and comparisons stay fair. But the promise
is: *"probe near the print's XY sweep"* — never *"probe under the plastic"*.
Candidates for v2: centroid-keep per object (one cell, cheap, harmless on rings)
or first-layer extrusion-envelope parsing for true contact area — the latter
shipped in this release as the opt-in `object_source` modes (default `polygon`;
`scripts/corpus_report.py --object-source` is the measurement instrument).
Limitation on record: prints sliced **by object** (sequential) are refused for
the derived modes — one layer-1 window only contains the first-printed object's
contact, so the witness refuses derived masking and the mode falls back to the
polygon source (which masks every defined object), and says so.

## Margin: derived, and what it costs

`margin = min(mask_margin_factor * d, mask_margin_cap)` with `d` the larger
adapted probe spacing of that calibrate. A fixed-mm margin is a fixed fraction
of one cell, and the adaptive lattice cell size changes every print, so capture
becomes luck of sub-cell placement — real-slice proof: a cone's ring points sat
4.1 mm outside the rim edge, missed by 2 mm and captured by 5 mm.

* Guarantee: every part edge has a probe within `factor * d` of it; the mask
  becomes placement- and scale-invariant.
* Cost: a perimeter tax of roughly `perimeter / d` ring cells. Long thin parts
  keep noticeably more (Spanner 4→16 of 36 cells) while compact parts barely
  move (ArmParts 3→6).
* Verified end-to-end on the virtual printer: `8/49 (margin 19.17 auto)`.
* Stock's `adaptive_margin` is a different knob (bbox dilation, default 0).

Curved footprints are the only honest discriminator when tuning the margin:
boxy parts give identical masks at 2 mm and 5 mm, so a sweep over rectangles
misreads "the bigger margin is free". Near-edge lattice points sit a few mm
outside a circle's edge, and the larger margin flips that whole ring from
interpolated to probed — the part's own outer band.

## Fill quality has two halves that pull apart

Masked Z values are convex combinations of real probes, so **no filled cell can
overshoot its anchors**. But anchor **spans are not bounded**: a diagonal
staircase layout can leave a masked cell anchored to cells several lattice steps
away, and with very few kept cells the fill degenerates to one-sided IDW over
as little as one probe. Rule of thumb: kept cells below about `sqrt(total)`
means the mesh is mostly interpolation, not measurement. `MASKMESH_STATUS`
reports `kept=<n>/<total>` for exactly this reason — a low-information run is
visible rather than silently trusted.

## Minimum-coverage floor

An object small enough to sit entirely between lattice points keeps its nearest
cell (found via the synthetic corner-circle corpus). Without the floor, a coarse
lattice would probe nothing under a tiny part at all.

## Whole cells, not areas

A cell is kept or dropped whole; partial coverage is handled by the margin rule,
not by area weighting. Area weighting is a v2 candidate.

## Round beds are out by design

With `mesh_radius`, stock's base points are a **disc**, not a rectangle. A
rectangular membership would plan probes outside the printable radius, so
masking disables itself loudly on round beds (reason in `MASKMESH_STATUS`).

## Method and mode exclusions

Masking steps aside — each with a recorded reason — for `METHOD=rapid_scan`,
`METHOD=manual`, `faulty_zones` (probe substitutions), lattices under 4 points,
non-adaptive calibrates, and when no polygons are available.
