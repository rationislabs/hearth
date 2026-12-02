"""Checks for the built-in Pong (hearth/assets/play/pong.html): its script
parses, and a simulated game, one paddle tracking the ball perfectly, ends 7-0
with the win message. Runs the page's own script under Node with the canvas
stubbed out; skipped where there is no node.

    ./hearth/.venv/bin/python tests/test_pong.py
"""
import pathlib
import re
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
PAGE = ROOT / "hearth" / "assets" / "play" / "pong.html"
HARNESS = r"""const vm = require("vm"), fs = require("fs");
const ctx2d = new Proxy({}, { get: () => () => {}, set: () => true });
const el = { getContext: () => ctx2d, addEventListener() {}, getBoundingClientRect: () => ({ top: 0, left: 0, width: 800, height: 500 }), textContent: "" };
const sandbox = { document: { getElementById: id => id === "msg" ? el : el, documentElement: {} },
  getComputedStyle: () => ({ getPropertyValue: () => "#fff" }), addEventListener() {}, requestAnimationFrame() {},
  window: {}, Math, console };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + `
;globalThis.T = { left, right, get ball() { return ball; }, step, go, get running() { return running; }, msg };`, sandbox);
const T = sandbox.T;
let serves = 0, frames = 0;
while (T.left.score < 7 && T.right.score < 7 && frames < 200000) {
  if (!T.running) { T.go(); serves++; }
  T.left.y = T.ball.y;                      // left tracks the ball perfectly
  T.step(1 / 60); frames++;
}
console.log("left", T.left.score, "right", T.right.score, "serves", serves, "frames", frames, "|", T.msg.textContent);
if (T.left.score !== 7 || T.right.score !== 0) process.exit(1);
"""

if not shutil.which("node"):
    print("skipped: no node")
    raise SystemExit(0)
script = re.search(r"<script>(.*?)</script>", PAGE.read_text(), re.S)[1]
with tempfile.TemporaryDirectory() as d:
    js, sim = pathlib.Path(d) / "pong.js", pathlib.Path(d) / "sim.js"
    js.write_text(script)
    sim.write_text(HARNESS)
    subprocess.run(["node", "--check", str(js)], check=True)
    out = subprocess.run(["node", str(sim), str(js)], capture_output=True, text=True)
assert out.returncode == 0, out.stdout + out.stderr
assert "Left wins 7" in out.stdout, out.stdout
print("pong checks passed:", out.stdout.strip())
