"""Quick count of VERA's logic per module with Yosys: seconds rather than Radiant's minutes, for trying out changes.
Radiant's numbers are the ones that count; these move the same way, roughly.

    python count.py [vera fpga folder] [--save before.json] [--compare before.json]

Needs Yosys (the OSS CAD Suite). The folder defaults to the vera submodule's fpga folder.
"""
import json
import os
import re
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
save = compare = None
if "--save" in args:
    save = args[args.index("--save") + 1]
    del args[args.index("--save"):args.index("--save") + 2]
if "--compare" in args:
    compare = args[args.index("--compare") + 1]
    del args[args.index("--compare"):args.index("--compare") + 2]
fpga = os.path.abspath(args[0] if args else os.path.join(here, "..", "..", "vera", "fpga"))
models = os.path.join(here, "..", "..", "sim", "models")

# the sources Radiant builds, with our models in place of Lattice's generated RAMs and DSPs
rdf = open(os.path.join(fpga, "vera_module.rdf"), encoding="latin-1").read()
sources = [os.path.join(fpga, s) for s in re.findall(r'Source name="([^"]+\.v)"', rdf)]
sources += [os.path.join(models, m) for m in ("palette_ram.v", "sprite_ram.v", "pmi_dsp.v")]
sources.append(os.path.join(here, "stubs.v"))

# Yosys refuses a wire assigned twice, even the same way; Radiant allows it, and sprite_line_buffer.v has two. Read
# copies with exact repeats of an assign left out
import tempfile
work = tempfile.mkdtemp(prefix="vera-count-")
copies = []
for i, path in enumerate(sources):
    seen, lines = set(), []
    for line in open(path, encoding="latin-1").read().split("\n"):
        key = line.strip()
        if key.startswith("assign ") and key in seen:
            continue
        seen.add(key)
        lines.append(line)
    copy = os.path.join(work, f"{i:02}_{os.path.basename(path)}")
    open(copy, "w", encoding="latin-1").write("\n".join(lines))
    copies.append(copy)
sources = copies

yosys = "yosys"
if os.path.exists(r"C:\oss-cad-suite\bin\yosys.exe"):
    yosys = r"C:\oss-cad-suite\bin\yosys.exe"
    os.environ["PATH"] = r"C:\oss-cad-suite\bin;C:\oss-cad-suite\lib;" + os.environ["PATH"]

script = (f"read_verilog -DSYNTHESIS -I{os.path.join(fpga, 'source')} " + " ".join(f'"{s}"' for s in sources) + "; "
          f"synth_ice40 -top top -noflatten -dsp; tee -q -o {os.path.join(work, 'stat.txt')} stat")
out = subprocess.run([yosys, "-q", "-p", script.replace("\\", "/")], capture_output=True, text=True, cwd=fpga)
if out.returncode:
    sys.exit(out.stdout[-3000:] + out.stderr[-3000:])
stat = open(os.path.join(work, "stat.txt")).read()

# stat prints each module's cells; LUTs and carries are what we're after
result = {}
for block in re.split(r"\n=== ", stat)[1:]:
    name = block.split(" ===")[0].strip()
    cells = dict((c, int(n)) for n, c in re.findall(r"^\s+(\d+)\s+(SB_\w+)", block, re.M))
    lut = cells.get("SB_LUT4", 0)
    carry = cells.get("SB_CARRY", 0)
    ff = sum(n for c, n in cells.items() if c.startswith("SB_DFF"))
    result[name] = {"LUT4": lut, "carry": carry, "registers": ff}

before = json.load(open(compare)) if compare else {}


def change(now, was):
    return "" if was is None or now == was else f" ({now - was:+d})"


# "design hierarchy" is the whole design, each module counted as often as it's used (the layer renderer twice)
total = result.pop("design hierarchy", {"LUT4": 0, "carry": 0, "registers": 0})
btotal = before.pop("design hierarchy", {})
print(f"{'module':40} {'LUT4':>12} {'carry':>10} {'registers':>12}")
for name, r in sorted(result.items(), key=lambda kv: -kv[1]["LUT4"]):
    b = before.get(name, {})
    if r["LUT4"] or r["registers"]:
        print(f"{name[:40]:40} {r['LUT4']:5}{change(r['LUT4'], b.get('LUT4')):>7} {r['carry']:4}{change(r['carry'], b.get('carry')):>6}"
              f" {r['registers']:5}{change(r['registers'], b.get('registers')):>7}")
bt = btotal
print(f"{'whole design':40} {total['LUT4']:5}{change(total['LUT4'], bt.get('LUT4')):>7} {total['carry']:4}"
      f"{change(total['carry'], bt.get('carry')):>6} {total['registers']:5}{change(total['registers'], bt.get('registers')):>7}")
if save:
    json.dump(dict(result, **{"design hierarchy": total}), open(save, "w"), indent=1)
