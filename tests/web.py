#!/usr/bin/env python3
"""Checks of the browser build (port/web), with or without the disc.

    python3 tests/web.py [--ps-recomp DIR] [--work DIR] [--disc "game.cue"] [--browser] [--seconds N] [--opt minimal]

Without --disc, on discs made here that hold none of the game (so nothing
of how the game plays is checked):

  sources    git tracks no binary file but pictures, and every #load in the
             port's sources names a tracked file: a build has no game data
             it could carry
  wrong      a disc with another serial, and one with the US serial but
             another program, are refused with a message that says so
  hooks      on a made-up program at the game's addresses every feature
             installs its hooks, and each function of the program they are
             on is in tools/funcs.tsv, so that the page's conversion starts
             one there (an overlay's functions are compiled from where they
             are called); each patch point is inside the converted range
  autosave   the autosave's code and icons load from a made-up SAVE.EMI

With --disc, the US disc's .cue, --browser runs that disc in the page
instead of the made-up one, and searches the built play.wasm for any part
of its data track.

--browser builds the page and runs it in Chromium (node with playwright),
converted before the run, for --seconds. It needs both trees without
changes. The screenshots and the page's log are left in the work dir.
"""

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--ps-recomp", default=os.environ.get("PS_RECOMP", str(ROOT / "ps-recomp")))
p.add_argument("--work", default=str(ROOT / "tests/local/web"))
p.add_argument("--disc")
p.add_argument("--browser", action="store_true")
p.add_argument("--seconds", type=int, default=240)
p.add_argument("--opt", default="speed", help="the page's optimization level")
args = p.parse_args()
PS = Path(args.ps_recomp).resolve()
WORK = Path(args.work).resolve()
WORK.mkdir(parents=True, exist_ok=True)
CODE_LO, CODE_HI = 0x80139598, 0x80172BDC  # tools/recomp.tsv
failed = 0


def check(ok, what, more=""):
    global failed
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failed += 1
        if more:
            print(more[-3000:])
    return ok


def table(name):
    rows = [l.split("\t") for l in (ROOT / "tools" / name).read_text().splitlines() if l and l[0] != "#"]
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def sources():
    files = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, check=True).stdout.decode().split("\0")
    files = [f for f in files if f and (ROOT / f).is_file()]
    odd = [f for f in files if b"\0" in (ROOT / f).read_bytes() and Path(f).suffix not in (".png", ".jpg", ".gif", ".webp")]
    check(not odd, "sources: no binary file but pictures is tracked", "\n".join(odd))
    tracked = {(ROOT / f).resolve() for f in files}
    bad = []
    for f in files:
        if not f.startswith("port/") or not f.endswith(".odin"):
            continue
        for name in re.findall(r'#load(?:_directory|_hash|_or)?\(\s*"([^"]+)"', (ROOT / f).read_text()):
            if ((ROOT / f).parent / name).resolve() not in tracked:
                bad.append(f"{f}: {name}")
    check(not bad, "sources: every #load names a tracked file", "\n".join(bad))


def make_exe():
    """A program with `jr $ra; addiu $0, $0, 0` over the game's code range,
    and an entry that waits forever: none of the game's code."""
    base, end = 0x80110000, 0x80173000
    text = bytearray(end - base)
    for a in range(CODE_LO, CODE_HI, 8):
        struct.pack_into("<II", text, a - base, 0x03E00008, 0x24000000)
    entry = 0x80172C00
    struct.pack_into("<II", text, entry - base, 0x1000FFFF, 0)
    head = bytearray(2048)
    head[:8] = b"PS-X EXE"
    struct.pack_into("<IIII", head, 0x10, entry, 0, base, len(text))
    struct.pack_into("<I", head, 0x30, 0x801FFF00)
    return bytes(head + text)


def make_emi():
    """An EMI container shaped as SAVE.EMI: entry 1 the overlay, 3 the icons."""
    code = struct.pack("<I", 23) + bytes(36104 - 4)
    entries = [(bytes(16), 0, 0), (code, 0x801AA000, 23), (bytes(16), 0, 0), (bytes(0x8000), 0, 0)]
    head = bytearray(0x800)
    struct.pack_into("<I", head, 0, len(entries))
    out = b""
    for k, (d, addr, id_) in enumerate(entries):
        struct.pack_into("<III", head, 0x10 + k * 16, len(d), addr, id_)
        out += d + bytes(-len(d) % 0x800)
    return bytes(head) + out


def make_disc(name, exe_name):
    d = WORK / name
    shutil.rmtree(d, ignore_errors=True)
    (d / "BIN/SYSTEM").mkdir(parents=True)
    (d / exe_name).write_bytes(make_exe())
    (d / "BIN/SYSTEM/SAVE.EMI").write_bytes(make_emi())
    (d / "SYSTEM.CNF").write_bytes(b"BOOT = cdrom:\\%s;1\r\nTCB = 4\r\nEVENT = 10\r\nSTACK = 801FFF00\r\n" % exe_name.encode())
    iso = WORK / f"{name}.iso"
    subprocess.run(["genisoimage", "-quiet", "-sysid", "PLAYSTATION", "-o", iso, d], check=True)
    return iso


def play(exe, disc, seconds=60, frames=120, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("PS_", "BOF4_"))}
    e |= {"PS_DATA": str(WORK / "data"), "PS_HEADLESS": "1", "PS_SW": "1", "PS_FRAMES": str(frames), "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"} | env
    log = WORK / "play.log"
    with open(log, "w") as f:
        try:
            code = subprocess.run([exe, disc], stdout=f, stderr=f, env=e, timeout=seconds, cwd=WORK).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    return code, log.read_text(errors="replace")


def native():
    exe = WORK / "web-native"
    # The page's build of the runtime (FLAT), run natively.
    r = subprocess.run(["odin", "build", ROOT / "port/web", f"-collection:ps={PS}", "-define:PS_FLAT=true", "-o:minimal", f"-out:{exe}"], capture_output=True, text=True)
    if not check(r.returncode == 0, "port/web builds", r.stderr):
        return
    shutil.rmtree(WORK / "data", ignore_errors=True)
    code, log = play(exe, make_disc("other", "SLUS_000.01"))
    check(code == 3 and "SLUS-01324" in log and "SLUS-00001" in log, "wrong: another serial is refused, naming both", log)
    us = make_disc("made-up", "SLUS_013.24")
    code, log = play(exe, us)
    check(code == 3 and "its program differs" in log, "wrong: another program with the US serial is refused", log)
    code, log = play(exe, us, PS_PORT_ANY_EXE="1", PS_HOOK_LIST="1", PS_PORT_SET="save.autosave=true")
    check("autosave:" not in log, "autosave: its code and icons load from the disc", log)
    hooks = [(int(a, 16), int(s, 16), int(i)) for a, s, i in re.findall(r"^hook (\w{8}) (\w{8}) (\d+)$", log, re.M)]
    if not check(len(hooks) > 50 and code == 0, f"hooks: every feature starts, {len(hooks)} functions hooked", log):
        return
    listed = {int(r["entry"], 16) for r in table("funcs.tsv") if r["space"] == "ram"}
    exe_hooks = [a for a, s, _ in hooks if s == 0]
    missing = [f"{a:08x}" for a in exe_hooks if a not in listed]
    check(not missing, f"hooks: the {len(exe_hooks)} of the program are functions of tools/funcs.tsv", "\n".join(missing))
    check(all(CODE_LO <= a < CODE_HI for a in exe_hooks), "hooks: they are in the converted range")
    points = [int(r[k], 16) for r in table("patches.tsv") for k in ("at", "target")]
    check(all(CODE_LO <= a < CODE_HI for a in points), "patches: each is in the converted range")


def browser():
    site = WORK / "site"
    env = dict(os.environ, WEB_OPT=args.opt)
    r = subprocess.run(["sh", PS / "web/build.sh", site, ROOT / "port/web"], capture_output=True, text=True, env=env)
    if not check(r.returncode == 0, "the page builds", r.stderr):
        return
    files, extra = [WORK / "made-up.iso"], ["--env", "PS_PORT_ANY_EXE=1"]
    if args.disc:
        cue = Path(args.disc).resolve()
        files, extra = [cue] + [cue.parent / f for f in re.findall(r'FILE "([^"]+)"', cue.read_text(errors="replace"))], []
        search(site / "play.wasm", files)
        # From the title into a new game (qol/autoplay.odin).
        extra = ["--env", "BOF4_AUTO=/disc/web_new.txt", "--env", "BOF4_CHEAT=1"]
        files.append(ROOT / "tests/routes/web_new.txt")
    result = WORK / "page.json"
    result.unlink(missing_ok=True)
    srv = subprocess.Popen([sys.executable, PS / "tests/wasi/serve.py", site, result, *files, "--play", "play.wasm", "--convert", "--no-input", "--port", "8791", "--seconds", str(args.seconds), *extra], stdout=subprocess.PIPE, text=True)
    url = next((m[0] for l in srv.stdout if (m := re.search(r"http://\S+", l))), None)
    js = """
const { createRequire } = require("module"); const path = require("path");
let pw; try { pw = require("playwright"); } catch { pw = createRequire(path.join(path.dirname(process.execPath), "../lib/node_modules/"))("playwright"); }
(async () => {
	const [url, out, secs] = process.argv.slice(1);
	const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1000, height: 1100 } });
	p.on("pageerror", (e) => console.log("page error:", e.message));
	await p.goto(url);
	for (let t = 0, n = 0; t < +secs + 240; t += 10) {
		await p.waitForTimeout(10000);
		await p.screenshot({ path: `${out}/page-${String(n++).padStart(2, "0")}.png` }).catch(() => {});
	}
})();"""
    node = subprocess.Popen(["node", "-e", js, url, str(WORK), str(args.seconds)])
    try:
        srv.wait(args.seconds + 600)
        time.sleep(1)
    except subprocess.TimeoutExpired:
        pass
    finally:
        node.kill()
        srv.kill()
    if not check(result.exists(), "the page reports"):
        return
    r = json.loads(result.read_text())
    log = r.get("log", "")
    log = log if isinstance(log, str) else "".join(log)
    (WORK / "page.log").write_text(log)
    m = re.search(r"native: (\d+) functions", log)
    check(m is not None and int(m[1]) > 0, f"the page runs {m[1] if m else 0} converted functions", log)
    check(r.get("frames", 0) > 0, f"the page showed {r.get('frames')} pictures", log)
    check(not r.get("errors"), "the page has no error", json.dumps(r.get("errors")))
    check("port:" not in log and "fatal" not in log.lower(), "the page's log has no refusal and no fatal error", log)
    if args.disc:
        print("note the route " + ("reached the field" if "on the field" in log else "did not reach the field: look at the pictures, or give more --seconds"))
    print(f"see {WORK}/page-*.png and page.log")


def search(wasm, files):
    """Whether wasm holds any part of the disc's data track: 32 bytes of it
    from every 256 are looked for, so any run of 287 bytes would be found."""
    have = wasm.read_bytes()
    for path in files[1:2]:  # the first track
        raw = path.read_bytes()
        # Raw sectors (2352) hold 2048 bytes from 24; others are plain.
        user = b"".join(raw[a + 24 : a + 2072] for a in range(0, len(raw), 2352)) if len(raw) % 2352 == 0 else raw
        blocks = {user[a : a + 32] for a in range(0, len(user) - 31, 256)}
        blocks = {b for b in blocks if len(set(b)) > 8}  # no fill or padding
        found = [a for a in range(len(have) - 31) if have[a : a + 32] in blocks]
        check(not found, f"play.wasm holds none of {path.name} ({len(blocks)} blocks of 32 bytes looked for)", str(found[:20]))


sources()
native()
if args.browser:
    browser()
print(f"web: {failed} failed" if failed else "web: all ok")
sys.exit(failed != 0)
