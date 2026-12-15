"""Summarise a Radiant build of VERA: timing, logic used, and (with the bus timing constraints) how the CPU bus is
captured.

    python summary.py <impl folder> [baseline summary.json]

Writes summary.json in the impl folder's parent, so later builds can be compared against it.
"""
import json
import os
import re
import sys

impl = sys.argv[1]
# full.twr is missing after a quick build (synth.ps1 -Quick): logic only, no timing
quick = not os.path.exists(os.path.join(impl, "full.twr"))
text = "" if quick else open(os.path.join(impl, "full.twr"), encoding="latin-1").read()
mrp = open(os.path.join(impl, "vera_module_impl.mrp"), encoding="latin-1").read()


def section(start, end):
    return text[text.rindex(start):text.rindex(end)]


clk = None
if not quick:
    summary = section("1.3  Overall Summary", "1.4  Unconstrained Report")
    errors = re.findall(r"(Setup|Hold) at .*?Timing Errors: (\d+) endpoints", summary)
    print("Timing errors: " + ", ".join(f"{kind.lower()} {n}" for kind, n in errors))

    clk = re.search(r"From clk25 .*?Actual \(all paths\) \|\s*([\d.]+) ns \|\s*([\d.]+) MHz", text[text.rindex("2.1.1 Clock"):], re.S)
    if clk:
        print(f"clk25: worst path {clk.group(1)} ns, {clk.group(2)} MHz (needs 40 ns, 25 MHz)")

result = {"clk25_ns": float(clk.group(1)) if clk else None, "totals": {}, "modules": {}}
for name in ("slice registers", "LUT4s", "logic LUT4s", "inserted feedthru LUT4s", "ripple logic", "DSPs", "EBRs"):
    m = re.search(rf"Number of {name}:\s+(\d+)(?: out of\s+(\d+))?", mrp)
    if m:
        result["totals"][name] = int(m.group(1))

baseline = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else None


def change(now, before):
    return "" if before is None or now == before else f" ({now - before:+d})"


old = baseline["totals"] if baseline else {}
t = result["totals"]
print(f"LUT4s: {t['LUT4s']} of 5280{change(t['LUT4s'], old.get('LUT4s'))}: logic {t.get('logic LUT4s')}"
      f"{change(t.get('logic LUT4s'), old.get('logic LUT4s'))}, carry chains {2 * t.get('ripple logic', 0)}"
      f"{change(2 * t.get('ripple logic', 0), 2 * old['ripple logic'] if 'ripple logic' in old else None)}, "
      f"feedthroughs {t.get('inserted feedthru LUT4s')}{change(t.get('inserted feedthru LUT4s'), old.get('inserted feedthru LUT4s'))}")
for name in ("slice registers", "DSPs", "EBRs"):
    if name in t:
        print(f"{name}: {t[name]}{change(t[name], old.get(name))}")

# logic by module, from the area report. Instance names get numbers that change from build to build: drop them
area_path = os.path.join(impl, "vera_module_impl.arearep")
if os.path.exists(area_path):
    area = open(area_path, encoding="latin-1").read()
    for block in area.split("Report for cell ")[1:]:
        path = re.search(r"Instance Path : (\S+)", block)
        if not path:
            continue
        name = re.sub(r"_i\d+", "", path.group(1))

        def cells(cell):
            m = re.search(rf"^\s+{cell}\s+(\d+)", block, re.M)
            return int(m.group(1)) if m else 0
        result["modules"][name] = {"LUT4": cells("LUT4"), "registers": cells("FD1P3XZ"), "EBR": cells("EBR_B"),
                                   "DSP": cells("MAC16")}
    # what's left is top.v's own logic: the bus interface, the register read mux and the IRQs
    if "logic LUT4s" in t:
        result["modules"]["top (its own logic)"] = {
            "LUT4": t["logic LUT4s"] - sum(m["LUT4"] for n, m in result["modules"].items() if "." not in n),
            "registers": t["slice registers"] - sum(m["registers"] for n, m in result["modules"].items() if "." not in n),
            "EBR": 0, "DSP": 0}
    before = baseline["modules"] if baseline else {}
    print("Logic LUT4s by module (registers):")
    for name, m in sorted(result["modules"].items(), key=lambda kv: -kv[1]["LUT4"]):
        if m["LUT4"] < 20:
            continue
        b = before.get(name, {})
        print(f"  {name:40} {m['LUT4']:5}{change(m['LUT4'], b.get('LUT4')):8} ({m['registers']}{change(m['registers'], b.get('registers'))})")

json.dump(result, open(os.path.join(os.path.dirname(os.path.abspath(impl)), "summary.json"), "w"), indent=1)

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
