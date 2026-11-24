#!/usr/bin/env python3
"""Idempotently add a position-based ProbeSwitch to the virtual-printer
container's printer_simulator.py.

The switch reads HIGH(1)/LOW(0) from the Z axis position exactly like the
modeled axis endstops (get() -> 1 if z <= threshold), giving Klipper an
analytic probe trigger at mechanical z = 0 on chip7_gpio0. Run against a
running container; a subsequent container RESTART reloads it.
"""
import os
import subprocess
import sys
import tempfile

MARK = "# --- maskmesh: ProbeSwitch"
CLS = '''

class ProbeSwitch(PinHandler):
    """maskmesh: probe switch that triggers from the Z axis position,
    mirroring Axis endstop polarity (1 if position <= threshold)."""

    def __init__(self, name, pin, z_axis, threshold=0.0):
        self.name = name
        self.pin = pin
        self.z_axis = z_axis
        self.threshold = threshold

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

    def get(self, key):
        if key == self.pin:
            return 1 if self.z_axis.position <= self.threshold else 0
        print(f"[{self.name}] unknown pin: {key}")
        return 0

    def state(self):
        return {"type": "probe_switch",
                "position": self.z_axis.position,
                "threshold": self.threshold}
'''

INST = '''
io_pins.append(ProbeSwitch(name="probe_switch", pin="chip7_gpio0",
                           z_axis=axis[2]))
'''


def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"cmd failed: {cmd}\n{r.stderr}")
    return r.stdout


tmp = tempfile.mktemp(suffix=".py")
sh(f"sg docker -c 'docker cp virtual-printer:/home/printer/printer_simulator/printer_simulator.py {tmp}'")
src = open(tmp).read()
if MARK in src:
    print("probe_switch already installed")
else:
    src = src.replace("axis = [", MARK + CLS + "\naxis = [", 1)
    src = src.replace("if __name__ == \"__main__\":", INST + "\nif __name__ == \"__main__\":", 1)
    assert MARK in src and "probe_switch" in src
    open(tmp, "w").write(src)
    sh(f"sg docker -c 'docker cp {tmp} virtual-printer:/home/printer/printer_simulator/printer_simulator.py'")
    print("probe_switch installed")
os.unlink(tmp)
