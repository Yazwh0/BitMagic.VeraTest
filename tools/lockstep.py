"""Lockstep check: run the old and new versions of one VERA module side by side, with the same random inputs, and
compare every output on every clock. For changes meant to leave a module's behaviour exactly as it was.

    python lockstep.py <module> <old fpga folder> <new fpga folder> [--cycles N] [--seed N] [--hold N]
                       [--fix input=value ...]

The module is found by name in each folder's sources. Inputs named clk are the clock; rst or reset are held high for
the first cycles and low after. Every other input gets a random value each cycle, or every --hold cycles, so slow
inputs (mode bits) stay put long enough to matter; --fix pins an input to a value. Needs Icarus Verilog (the OSS CAD
Suite).

The old module is renamed <module>_old, as are the modules it uses, so both copies can be built together.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

p = argparse.ArgumentParser()
p.add_argument("module")
p.add_argument("old")
p.add_argument("new")
p.add_argument("--cycles", type=int, default=200000)
p.add_argument("--seed", type=int, default=1)
p.add_argument("--hold", type=int, default=1)
p.add_argument("--fix", action="append", default=[])
a = p.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
models = os.path.join(here, "..", "sim", "models")
stubs = os.path.join(here, "..", "synth", "yosys", "stubs.v")
# Yosys's simulation models of the iCE40 primitives (SB_MAC16, for the DSP model)
cells = os.environ.get("YOSYS_CELLS", r"C:\oss-cad-suite\share\yosys\ice40\cells_sim.v")


def sources(fpga):
    rdf = open(os.path.join(fpga, "vera_module.rdf"), encoding="latin-1").read()
    return [os.path.join(fpga, s) for s in re.findall(r'Source name="([^"]+\.v)"', rdf)]


def modules_in(text):
    return re.findall(r"^\s*module\s+(\w+)", text, re.M)


work = tempfile.mkdtemp(prefix="lockstep-")
old_names = set()
old_text = ""
model_files = [os.path.join(models, m) for m in ("palette_ram.v", "sprite_ram.v", "pmi_dsp.v", "audio_attr_ram.v")]
for path in sources(a.old) + model_files:
    old_text += open(path, encoding="latin-1").read() + "\n"
old_names = set(modules_in(old_text))
# rename every module of the old design, and every use of one
renamed = re.sub(r"\b(" + "|".join(sorted(old_names, key=len, reverse=True)) + r")\b",
                 lambda m: m.group(1) + "_old", old_text)
open(os.path.join(work, "old.v"), "w", encoding="latin-1").write(renamed)

new_files = sources(a.new)
new_text = "".join(open(f, encoding="latin-1").read() + "\n" for f in new_files)
m = re.search(r"^\s*module\s+" + a.module + r"\b(.*?)\);", new_text, re.M | re.S)
if not m:
    sys.exit(f"No module {a.module} in {a.new}")
ports = re.findall(r"\b(input|output)\s+(?:wire|reg)?\s*(?:signed\s*)?(\[[^\]]+\])?\s*(\w+)", m.group(1))
if not ports:
    sys.exit(f"Couldn't read {a.module}'s ports (only ANSI style headers are understood)")

fixed = dict(f.split("=", 1) for f in a.fix)
lines = ["`timescale 1ns/1ps", "module lockstep_tb;", "    reg clk = 0;", "    integer cycle = 0, errors = 0, seed = %d;" % a.seed]
for direction, width, name in ports:
    w = width or ""
    if direction == "input" and name != "clk":
        lines.append(f"    reg {w} {name};")
    elif direction == "output":
        lines.append(f"    wire {w} {name}_old, {name}_new;")
for suffix in ("old", "new"):
    conns = ", ".join(f".{n}({n}{'_' + suffix if d == 'output' else ''})" for d, _, n in ports)
    lines.append(f"    {a.module}{'_old' if suffix == 'old' else ''} u_{suffix}({conns});")
lines.append("    always #20 clk = !clk;")
lines.append("    initial begin")
for direction, width, name in ports:
    if direction == "input" and name != "clk":
        lines.append(f"        {name} = {fixed.get(name, 0)};")
lines.append("    end")
lines.append("    always @(negedge clk) begin")
lines.append("        cycle = cycle + 1;")
for direction, width, name in ports:
    if direction != "input" or name == "clk":
        continue
    if name in ("rst", "reset"):
        lines.append(f"        {name} = cycle < 8;")
    elif name in fixed:
        lines.append(f"        {name} = {fixed[name]};")
    else:
        lines.append(f"        if (cycle % {a.hold} == 0) {name} = {{$random(seed), $random(seed), $random(seed)}};")
for direction, width, name in ports:
    if direction == "output":
        lines.append(f"        if (cycle > 8 && {name}_old !== {name}_new) begin errors = errors + 1;"
                     f" if (errors <= 10) $display(\"cycle %0d: {name} old %h new %h\", cycle, {name}_old, {name}_new); end")
lines.append(f"        if (cycle == {a.cycles}) begin")
lines.append(f"            if (errors) $display(\"DIFFERENT: %0d mismatches in {a.cycles} cycles\", errors);")
lines.append(f"            else $display(\"SAME: every output matched for {a.cycles} cycles\");")
lines.append("            $finish;")
lines.append("        end")
lines.append("    end")
lines.append("endmodule")
open(os.path.join(work, "tb.v"), "w").write("\n".join(lines) + "\n")

iverilog = shutil.which("iverilog") or r"C:\oss-cad-suite\bin\iverilog.exe"
vvp = shutil.which("vvp") or r"C:\oss-cad-suite\bin\vvp.exe"
env = dict(os.environ)
if os.path.exists(r"C:\oss-cad-suite\bin"):
    env["PATH"] = r"C:\oss-cad-suite\bin;C:\oss-cad-suite\lib;" + env["PATH"]
include = os.path.join(a.new, "source")
build = [iverilog, "-g2012", "-DSYNTHESIS", "-DLOCKSTEP", f"-I{include}", "-s", "lockstep_tb", "-o", os.path.join(work, "sim"),
         os.path.join(work, "tb.v"), os.path.join(work, "old.v")] + new_files + model_files + [stubs, cells]
r = subprocess.run(build, capture_output=True, text=True, env=env)
if r.returncode:
    sys.exit(r.stdout + r.stderr)
r = subprocess.run([vvp, "-n", os.path.join(work, "sim")], capture_output=True, text=True, env=env)
print(r.stdout.strip())
sys.exit(0 if "SAME:" in r.stdout else 1)
