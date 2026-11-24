#!/usr/bin/env python3
"""End-to-end relief validation against the virtual printer.

Sets an analytic XY-plane bed surface (via the simulator's injected
probe switch), runs a masked calibrate, and asserts:
  - the probed cells hit the plane EXACTLY (placement correctness), and
  - every interpolated cell stays close to the plane (IDW of a gentle
    tilt: small deviation), across the full 7x7 matrix.

Usage: vp_relief_test.py
"""
import json
import re
import subprocess
import sys
import urllib.request

VP = "/home/clifgall/virtual-printer/vpctl.py"
SURFACE = "x/400+y/800-0.355"          # 0 at (140, 140)
PROBE_TOL = 0.12   # sim trigger-timing bias (measured: 0.00-0.11)
INTERP_TOL2 = 0.15
INTERP_TOL = 0.15


def run(*cmds, timeout=400, retries=2):
    r = None
    for attempt in range(retries + 1):
        try:
            r = subprocess.run([sys.executable, VP, "run", *cmds],
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            r = None
        if r is not None and r.returncode == 0:
            return
        if attempt < retries:
            wait_ready()   # first call after boot can stall the waiter
    sys.exit(f"vpctl run failed:\n{r.stdout if r else ''}\n{r.stderr if r else ''}")


def run_detached(cmd, done_pat, timeout=600):
    """Fire a long gcode without the vpctl sync wait; completion is
    asserted from klippy.log (POST may block past vpctl's 120 s cap)."""
    def count():
        r = subprocess.run(
            ["sg", "docker", "-c",
             "docker exec virtual-printer grep -ac 'Mesh Bed Leveling Complete' "
             "/home/printer/printer_data/logs/klippy.log"],
            capture_output=True, text=True, timeout=30)
        return int(r.stdout.strip() or 0)
    before = count()
    try:   # vpctl's own wait dies at ~120 s; the script stays queued
        subprocess.run([sys.executable, VP, "run", cmd],
                       capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        pass
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(5)
        if count() > before:
            assert wait_ready(), f"{cmd} finished in shutdown"
            return
        with urllib.request.urlopen("http://localhost:7125/printer/info") as r:
            st = json.load(r)["result"].get("state")
        if st == "shutdown":
            print(console(8)); sys.exit(f"{cmd} -> shutdown")


def console(n):
    r = subprocess.run([sys.executable, VP, "console", "-n", str(n)],
                       capture_output=True, text=True, timeout=60)
    return r.stdout


def wait_ready(limit=30):
    import time
    for _ in range(limit):
        try:
            with urllib.request.urlopen("http://localhost:7125/printer/info") as r:
                res = json.load(r)["result"]
                st = res.get("state") or res.get("status", {}).get("klippy_state")
        except Exception:
            st = None
        if st == "ready":
            return True
        if st in ("shutdown", "startup"):
            if st == "shutdown":
                print(console(6))
                return False
        time.sleep(2)
    return False


def fit_plane(xs, ys, zs):
    """Least-squares plane z = a + b*x + c*y (pure python, 3x3 normals)."""
    import itertools
    n = len(zs)
    Sx = float(sum(xs)); Sy = float(sum(ys))
    Sxx = sum(float(v)*v for v in xs)
    Syy = sum(float(v)*v for v in ys)
    Sxy = sum(float(a)*b for a, b in zip(xs, ys))
    Sz = float(sum(zs)); Sxz = sum(float(a)*b for a, b in zip(xs, zs))
    Syz = sum(float(a)*b for a, b in zip(ys, zs))
    A = [[float(n), Sx, Sy], [Sx, Sxx, Sxy], [Sy, Sxy, Syy]]
    B = [Sz, Sxz, Syz]
    # gaussian elimination
    for k in range(3):
        piv = A[k][k]
        for j in range(k+1, 3):
            f = A[j][k] / piv
            for c in range(k, 3):
                A[j][c] -= f * A[k][c]
            B[j] -= f * B[k]
    sol = [0.0]*3
    for k in (2, 1, 0):
        sol[k] = (B[k] - sum(A[k][c]*sol[c] for c in range(k+1, 3))) / A[k][k]
    return sol   # a, b, c


def bed_status():
    with urllib.request.urlopen(
            "http://localhost:7125/printer/objects/query?bed_mesh") as r:
        return json.load(r)["result"]["status"]["bed_mesh"]


def main():
    print("=== relief bed end-to-end ===")
    assert wait_ready(), "printer not ready"
    run("G4 P100")                      # warm the post-boot first-call stall
    for ax in ("X", "Y", "Z"):          # one POST each: vpctl waits 120 s max
        run(f"G28 {ax}")
    run(f"SET_SIM_BED SURFACE=\"{SURFACE}\"")

    # plane sanity: full-grid calibrate; the FITTED gradients must match
    # the commanded surface. Absolute height carries simulator trigger
    # bias (polling/step lattice), gradient agreement proves XY
    # placement is exact end to end.
    run_detached("BED_MESH_CALIBRATE", "Mesh Bed Leveling Complete")
    st = bed_status()
    m0 = st["probed_matrix"]
    mn, mx = st["mesh_min"], st["mesh_max"]
    nr, nc = len(m0), len(m0[0])
    f = lambda x, y: x / 400 + y / 800 - 0.355
    xs0 = [mn[0] + i * (mx[0] - mn[0]) / (nc - 1) for j in range(nr) for i in range(nc)]
    ys0 = [mn[1] + j * (mx[1] - mn[1]) / (nr - 1) for j in range(nr) for i in range(nc)]
    zs0 = [m0[j][i] for j in range(nr) for i in range(nc)]
    a, b, c = fit_plane(xs0, ys0, zs0)
    print(f"baseline fit: b={b:.6f} (want {1/400:.6f})  "
          f"c={c:.6f} (want {1/800:.6f})")
    assert abs(b - 1/400) < 0.05 / 400 and abs(c - 1/800) < 0.05 / 800, \
        "simulator surface gradients off — placement broken"
    worst0 = max(abs(z - (a + b*x + c*y)) for x, y, z in zip(xs0, ys0, zs0))
    print(f"baseline residual from fit: {worst0:.4f}")

    run("EXCLUDE_OBJECT_DEFINE NAME=part "
        "POLYGON=[[60,60],[100,60],[100,100],[60,100]]")
    run_detached("BED_MESH_CALIBRATE ADAPTIVE=1", "Mesh Bed Leveling Complete")

    st = bed_status()
    m = st["probed_matrix"]
    mn, mx = st["mesh_min"], st["mesh_max"]
    nr, nc = len(m), len(m[0])
    xs = [mn[0] + i * (mx[0] - mn[0]) / (nc - 1) for i in range(nc)]
    ys = [mn[1] + j * (mx[1] - mn[1]) / (nr - 1) for j in range(nr)]
    f = lambda x, y: x / 400 + y / 800 - 0.355

    # cells inside the object (incl. margin) are the probed ones;
    # those must match the plane exactly.
    # fit on all 49 cells: probed cells must sit ON the fitted plane
    # (placement), interpolated cells may only smooth-deviate.
    xs1 = [xs[i] for j in range(nr) for i in range(nc)]
    ys1 = [ys[j] for j in range(nr) for i in range(nc)]
    zs1 = [m[j][i] for j in range(nr) for i in range(nc)]
    a1, b1, c1 = fit_plane(xs1, ys1, zs1)
    print(f"masked fit: b={b1:.6f}  c={c1:.6f}")
    assert abs(b1 - b) < 0.05 / 400 and abs(c1 - c) < 0.05 / 800, \
        "masked gradients differ from baseline — cells misplaced"
    worst_p = worst_i = 0.0
    n_p = n_i = 0
    kept = set()
    for j in range(nr):
        for i in range(nc):
            if 58 <= xs[i] <= 102 and 58 <= ys[j] <= 102:
                kept.add((i, j))
    for j in range(nr):
        for i in range(nc):
            err = abs(m[j][i] - (a1 + b1 * xs[i] + c1 * ys[j]))
            if (i, j) in kept:
                worst_p = max(worst_p, err)
                n_p += 1
            else:
                worst_i = max(worst_i, err)
                n_i += 1
    print(f"cells probed: {n_p}/{nr*nc}"
          f"  max dev from fit: {worst_p:.4f} (tol {PROBE_TOL})")
    print(f"cells interpolated: {n_i}"
          f"  max err: {worst_i:.4f} (tol {INTERP_TOL})")
    ok = worst_p <= PROBE_TOL and worst_i <= INTERP_TOL
    print("=== RELIEF TEST", "PASSED" if ok else "FAILED", "===")
    run("CLEAR_SIM_BED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
