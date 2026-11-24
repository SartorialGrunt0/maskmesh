#!/usr/bin/env python3
"""Idempotently add a position-based ProbeSwitch to the virtual-printer
container's printer_simulator.py.

The switch reads HIGH(1)/LOW(0) from the Z axis position exactly like the
modeled axis endstops (get() -> 1 if z <= threshold), giving Klipper an
analytic probe trigger at mechanical z = 0 on chip7_gpio0. Run against a
running container; a subsequent container RESTART reloads it.

Relief bed: the trigger height additionally picks up an XY-dependent
offset, letting tests exercise probe-placement end to end. The surface
expression comes from printer_data/variables.cfg (bind-mounted), which
klipper itself writes via SAVE_VARIABLE VARIABLE=simbed — so a gcode
macro like SET_SIM_BED SURFACE="x/400+y/800-0.355" reconfigures the bed
without touching the simulator process.
"""
import os
import subprocess
import sys
import tempfile

MARK = "# --- maskmesh: ProbeSwitch"
CLS = '''
import math as _mm_math
import os as _mm_os

SIMBED_FILE = "/home/printer/printer_data/variables.cfg"

class _SimBed:
    """XY-dependent bed surface from klipper's SAVE_VARIABLE file."""

    def __init__(self):
        self._mtime = None
        self._expr = None

    def offset(self, x, y):
        try:
            m = _mm_os.stat(SIMBED_FILE).st_mtime
        except Exception:
            return 0.0
        if m != self._mtime:
            self._mtime = m
            self._expr = None
            try:
                with open(SIMBED_FILE) as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("simbed"):
                            val = line.split("=", 1)[1].strip()
                            self._expr = val.strip().strip('"').strip("'")
            except OSError:
                pass
        if not self._expr:
            return 0.0
        try:
            env = dict(_mm_math.__dict__)
            env.update({"x": x, "y": y})
            return float(eval(self._expr, env))
        except Exception:
            return 0.0


class ProbeSwitch(PinHandler):
    """maskmesh: probe switch that triggers from the axis positions
    (1 if z <= surface offset), mirroring Axis endstop polarity."""

    def __init__(self, name, pin, xy_axes, z_axis, threshold=0.0):
        self.name = name
        self.pin = pin
        self.xy_axes = xy_axes
        self.z_axis = z_axis
        self.threshold = threshold
        self.simbed = _SimBed()

    def get_name(self):
        return self.name

    @property
    def read_pins(self):
        return [self.pin]

    @property
    def write_pins(self):
        return []

    def set(self, key, value):
        pass

    def surface(self, x, y):
        return self.simbed.offset(x, y)

    def get(self, key):
        if key == self.pin:
            x, y = (a.position for a in self.xy_axes)
            trig = self.threshold + self.surface(x, y)
            return 1 if self.z_axis.position <= trig else 0
        print(f"[{self.name}] unknown pin: {key}")
        return 0

    def state(self):
        x, y = (a.position for a in self.xy_axes)
        return {"type": "probe_switch",
                "position": self.z_axis.position,
                "surface": self.surface(x, y),
                "threshold": self.threshold}
'''

INST = '''
io_pins.append(ProbeSwitch(name="probe_switch", pin="chip7_gpio0",
                           xy_axes=axis[:2], z_axis=axis[2]))
'''


def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"cmd failed: {cmd}\n{r.stderr}")
    return r.stdout


tmp = tempfile.mktemp(suffix=".py")
sh(f"sg docker -c 'docker cp virtual-printer:/home/printer/printer_simulator/printer_simulator.py {tmp}'")
src = open(tmp).read()
if "class _SimBed" in src:
    print("probe_switch+relief already installed")
elif MARK in src:
    sys.exit("probe_switch installed WITHOUT relief — delete the block "
             "between the MARK and re-run")
else:
    src = src.replace("axis = [", MARK + CLS + "\naxis = [", 1)
    src = src.replace("if __name__ == \"__main__\":", INST + "\nif __name__ == \"__main__\":", 1)
    assert MARK in src and "probe_switch" in src
    open(tmp, "w").write(src)
    sh(f"sg docker -c 'docker cp {tmp} virtual-printer:/home/printer/printer_simulator/printer_simulator.py'")
    print("probe_switch+relief installed")
os.unlink(tmp)
