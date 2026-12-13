"""Summarise a Radiant build of VERA: timing, logic used, and (with the bus timing constraints) how the CPU bus is
captured.

    python summary.py <impl folder>
"""
import os
import re
import sys

impl = sys.argv[1]
text = open(os.path.join(impl, "full.twr"), encoding="latin-1").read()
mrp = open(os.path.join(impl, "vera_module_impl.mrp"), encoding="latin-1").read()


def section(start, end):
    return text[text.rindex(start):text.rindex(end)]


summary = section("1.3  Overall Summary", "1.4  Unconstrained Report")
errors = re.findall(r"(Setup|Hold) at .*?Timing Errors: (\d+) endpoints", summary)
print("Timing errors: " + ", ".join(f"{kind.lower()} {n}" for kind, n in errors))

clk = re.search(r"From clk25 .*?Actual \(all paths\) \|\s*([\d.]+) ns \|\s*([\d.]+) MHz", text[text.rindex("2.1.1 Clock"):], re.S)
if clk:
    print(f"clk25: worst path {clk.group(1)} ns, {clk.group(2)} MHz (needs 40 ns, 25 MHz)")

for name in ("slice registers", "LUT4s", "DSPs", "EBRs"):
    m = re.search(rf"Number of {name}:\s+(\d+) out of\s+(\d+)", mrp)
    if m:
        print(f"{name}: {m.group(1)} of {m.group(2)}")

# the capture of the CPU bus, as the build was placed: bus.twr times it with bus-timing.ldc (the W65C816S's timing at
# VERA's pins). VERA's own constraints leave it untimed, so the margin varies from build to build.
HOLD_LOW = 4.0      # ns: a 48.0.1 build with 1.9 ns write data hold corrupted writes on a 65C816; 4.3 and 4.7 were fine
bus_path = os.path.join(impl, "bus.twr")
if os.path.exists(bus_path):
    bus = open(bus_path, encoding="latin-1").read()
    worst = {}
    for kind, (start, end) in (("setup", ("2.2  Endpoint slacks", "2.3  Detailed Report")),
                               ("hold", ("3.1  Endpoint slacks", "3.2  Detailed Report"))):
        part = bus[bus.rindex(start):bus.rindex(end)]
        for m in re.finditer(r"^((?:wrdata|wraddr|rdaddr|bus_read|bus_write)\w*?_r)(?:_i\d+)?/\S+\s*\|\s*([-\d.]+) ns", part, re.M):
            key = (m.group(1), kind)
            worst[key] = min(worst.get(key, 1e9), float(m.group(2)))
    print("Bus capture as placed, worst slack against the W65C816S at 8MHz:")
    for (reg, kind), slack in sorted(worst.items()):
        print(f"  {reg:14} {kind:5} {slack:8.3f} ns")
    hold = worst.get(("wrdata_r", "hold"))
    if hold is not None and hold < HOLD_LOW:
        print(f"LOW write data hold ({hold:.2f} ns, under {HOLD_LOW} ns): a 65C816 may write the wrong data. "
              "Try another -Seed.")
