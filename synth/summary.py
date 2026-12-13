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

# the registers that capture the CPU bus: only timed with the bus timing constraints
setup, hold = section("2.2  Endpoint slacks", "2.3  Detailed Report"), section("3.1  Endpoint slacks", "3.2  Detailed Report")
worst = {}
for part, kind in ((setup, "setup"), (hold, "hold")):
    for m in re.finditer(r"^((?:wrdata|wraddr|rdaddr)\w*?_r)_i\S*\s*\|\s*([-\d.]+) ns", part, re.M):
        key = (m.group(1), kind)
        worst[key] = min(worst.get(key, 1e9), float(m.group(2)))
if worst and "buswr" in text:
    print("Bus capture, worst slack:")
    for (reg, kind), slack in sorted(worst.items()):
        print(f"  {reg:14} {kind:5} {slack:8.3f} ns")
elif "buswr" not in text:
    print("(build with -BusTiming to see how the CPU bus is captured)")
