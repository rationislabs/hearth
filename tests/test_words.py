"""Checks for Connect with Words, the built-in word game (hearth/assets/play/words-core.js):
tile set and premium squares, every placement rule, scoring with premiums,
cross words, blanks and the 7-tile bonus, exchanges, and how a game ends; then
the page itself (words.html) under a fake DOM, through a turn each and a
reload. Runs under Node; skipped where there is no node.

    ./hearth/.venv/bin/python tests/test_words.py
"""
import pathlib
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CORE = ROOT / "hearth" / "assets" / "play" / "words-core.js"

JS = r"""
const S = require(process.argv[2]);
const assert = (ok, msg) => { if (!ok) { console.error("FAIL: " + msg); process.exit(1); } };
const eq = (a, b, msg) => assert(JSON.stringify(a) === JSON.stringify(b),
                                 msg + ": got " + JSON.stringify(a) + ", want " + JSON.stringify(b));
let seed = 7; const rng = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const empty = () => Array.from({ length: 15 }, () => Array(15).fill(null));
const word = (r, c, letters, down = false) => [...letters].map((l, i) =>
  ({ r: down ? r + i : r, c: down ? c : c + i, letter: l.toUpperCase(), blank: l !== l.toUpperCase() }));
const put = (board, placed) => { for (const t of placed) board[t.r][t.c] = { letter: t.letter, blank: t.blank }; };

// the set: 100 tiles worth 187, and the standard 8 / 17 / 12 / 24 premium squares
const tiles = Object.values(S.TILES);
eq(tiles.reduce((s, [n]) => s + n, 0), 100, "tile count");
eq(tiles.reduce((s, [n, p]) => s + n * p, 0), 187, "tile points");
const count = {};
for (let r = 0; r < 15; r++) for (let c = 0; c < 15; c++) {
  const p = S.premium(r, c); if (p) count[p] = (count[p] || 0) + 1;
}
eq(Object.entries(count).sort(), [["DL", 24], ["DW", 17], ["TL", 12], ["TW", 8]], "premium squares");
eq(S.premium(7, 7), "DW", "centre star");

// placement rules
const b = empty();
eq(S.evaluate(b, word(0, 0, "CAT")).error, "The first word must cover the centre star.", "centre");
eq(S.evaluate(b, word(7, 7, "A")).error, "A word needs at least two letters.", "one tile first");
eq(S.evaluate(b, [{ r: 7, c: 7, letter: "A" }, { r: 8, c: 8, letter: "B" }]).error,
   "Tiles must be in one row or one column.", "diagonal");
eq(S.evaluate(b, [{ r: 7, c: 6, letter: "A" }, { r: 7, c: 8, letter: "B" }]).error,
   "Tiles must make one unbroken line.", "gap");

// CAT across the star: (3+1+1) x2
let res = S.evaluate(b, word(7, 6, "CAT"));
eq([res.ok, res.score, res.words.map(w => w.word)], [true, 10, ["CAT"]], "first word");
put(b, word(7, 6, "CAT"));
eq(S.evaluate(b, word(0, 0, "DOG")).error, "The word must join the tiles already down.", "island");
eq(S.evaluate(b, word(7, 7, "X")).error, "That square is taken.", "taken");

// a gap filled by a tile already down; premiums count for new tiles only
res = S.evaluate(b, [{ r: 6, c: 7, letter: "O" }, { r: 8, c: 7, letter: "X" }]);
eq([res.ok, res.words.map(w => w.word), res.score], [true, ["OAX"], 1 + 1 + 8], "through a tile");

// TOE down from the T: O lands on a double letter
res = S.evaluate(b, word(8, 8, "OE", true));
eq([res.words.map(w => w.word), res.score], [["TOE"], 1 + 2 + 1], "down, double letter");

// one tile making two words: S after CAT, and below nothing; then a cross word
res = S.evaluate(b, word(7, 9, "S"));
eq([res.words.map(w => w.word), res.score], [["CATS"], 6], "hook");
put(b, word(8, 8, "OE", true));                // TOE down column 8
res = S.evaluate(b, word(9, 7, "H"));          // H left of E: HE across
eq([res.words.map(w => w.word), res.score], [["HE"], 4 + 1], "single tile across");
res = S.evaluate(b, word(9, 6, "SH"));         // SHE across, no cross words
eq([res.words.map(w => w.word), res.score], [["SHE"], 1 + 4 + 1], "extends to existing");
res = S.evaluate(b, word(8, 9, "AN", true));   // A beside O makes OA; N beside E makes EN
eq(res.words.map(w => w.word).sort(), ["AN", "EN", "OA"], "cross words");

// a blank is worth nothing; seven tiles earn 50 more
res = S.evaluate(empty(), word(7, 4, "ABCDEFG"));
eq(res.score, (1 + 3 + 3 + 2 + 1 + 4 + 2) * 2 + 50, "bingo");
res = S.evaluate(empty(), word(7, 6, "qAT"));
eq(res.score, (0 + 1 + 1) * 2, "blank scores 0");

// words
const dict = new Set(["CAT", "CATS"]);
eq(S.unknownWords([{ word: "CAT" }, { word: "QI" }, { word: "XYZ" }], dict), ["XYZ"], "dictionary + extras");

// a whole game: racks, refills, turns, exchanges and the end
const g = S.newGame(["Alex", "Sam"], rng);
eq([g.players[0].rack.length, g.players[1].rack.length, g.bag.length], [7, 7, 86], "deal");
g.players[0].rack = ["C", "A", "T", "?", "E", "E", "E"];
res = S.play(g, word(7, 6, "CAt"));
eq([res.ok, g.players[0].score, g.players[0].rack.length, g.turn], [true, (3 + 1 + 0) * 2, 7, 1], "play");
eq(S.play(g, word(7, 9, "Z")).error, "Those tiles are not on your rack.",
   "rack check")
   ;
const rack = g.players[1].rack.slice(0, 2);
eq(S.exchange(g, rack, rng).ok, true, "exchange");
eq([g.players[1].rack.length, g.turn, g.scoreless], [7, 0, 1], "after exchange");
g.bag = g.bag.slice(0, 3);
eq(S.exchange(g, g.players[0].rack.slice(0, 1), rng).error,
   "Fewer than 7 tiles left: no exchanges.", "late exchange");
for (let i = 0; i < 5; i++) S.pass(g);
assert(g.over, "six scoreless turns end the game");
const left = p => p.rack.reduce((s, l) => s + S.TILES[l][1], 0);
eq(g.log[g.log.length - 1].endsWith("wins.") || g.log[g.log.length - 1] === "A draw.", true, "result line");

// going out on an empty bag takes the other rack's points
const h = S.newGame(["Alex", "Sam"], rng);
h.bag = []; h.players[0].rack = ["A", "T"]; h.players[1].rack = ["Q"];
S.play(h, word(7, 7, "AT"));
eq([h.over, h.players[0].score, h.players[1].score], [true, 2 * 2 + 10, -10], "going out");
console.log("word game rules ok");
"""

# The page's own script under a small fake DOM: a game starts, a word goes
# down by tapping, an unknown word waits for "Accept anyway", turns hand over
# behind the cover, and the game survives a reload from localStorage.
UI = r"""
const fs = require("fs"), vm = require("vm");
const [core, page] = process.argv.slice(2);
const store = {};                                  // localStorage outlives a reload
function boot() {
  const els = {};
  const el = id => {
    const e = { id, children: [], hidden: false, textContent: "", className: "", _h: "",
      value: id === "p1" ? "Alex" : id === "p2" ? "Sam" : "", attrs: {},
      appendChild(c) { this.children.push(c); }, setAttribute(k, v) { this.attrs[k] = v; } };
    Object.defineProperty(e, "innerHTML", { get() { return this._h; },
      set(v) { this._h = v; if (v === "") this.children = []; } });
    return e;
  };
  const sb = {
    document: { getElementById: id => els[id] || (els[id] = el(id)), createElement: () => el("") },
    localStorage: { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } },
    fetch: () => Promise.resolve({ ok: true, text: () => Promise.resolve("cat\ncats\nat\n") }),
    prompt: () => "S", confirm: () => true, Math, JSON, String, Set, Promise, console,
  };
  sb.window = sb;
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(core, "utf8"), sb);
  vm.runInContext(fs.readFileSync(page, "utf8").match(/<script>([\s\S]*?)<\/script>/)[1], sb);
  return { els, game: () => vm.runInContext("game", sb) };
}
const assert = (ok, msg) => { if (!ok) { console.error("FAIL: " + msg); process.exit(1); } };

const A = boot(), els = A.els;
const squares = () => els.board.children, rack = () => els.rack.children;
const tapRackLetter = l => rack().find(t => t.attrs["aria-label"] === l).onclick();
const tapSq = (r, c) => squares()[r * 15 + c].onclick();
setTimeout(() => {
  assert(!els.setup.hidden, "no saved game: setup shows");
  els.start.onclick();
  assert(!els.cover.hidden && els["cover-msg"].textContent.startsWith("Alex"), "cover for Alex");
  els.reveal.onclick();
  assert(squares().length === 225 && rack().length === 7, "board and rack drawn");
  const g = A.game();
  g.players[0].rack = ["C", "A", "T", "X", "Y", "Z", "?"];
  els.reveal.onclick();
  tapRackLetter("C"); tapSq(7, 6); tapRackLetter("A"); tapSq(7, 7); tapRackLetter("T"); tapSq(7, 8);
  assert(els.status.textContent === "CAT: 10 points", "preview: " + els.status.textContent);
  tapSq(7, 8); assert(rack().length === 5, "tapping a placed tile takes it back");
  tapRackLetter("T"); tapSq(7, 8);
  els.play.onclick();
  assert(g.players[0].score === 10 && g.turn === 1, "played CAT");
  assert(els["cover-msg"].textContent.startsWith("Sam"), "cover hands over");
  g.players[1].rack = ["Q", "Z", "S", "E", "E", "E", "E"];
  els.reveal.onclick();
  tapRackLetter("Q"); tapSq(8, 6);                 // CQ down: not a word
  els.play.onclick();
  assert(!els.accept.hidden && els.status.className === "bad", "unknown word waits");
  els.accept.onclick();
  assert(g.turn === 0 && g.players[1].score > 0, "accepted anyway");
  const B = boot();                                // a reload
  setTimeout(() => {
    const again = B.game();
    assert(again.board[7][6].letter === "C" && again.turn === 0 && again.players[1].score === g.players[1].score,
           "resumed after reload");
    assert(!B.els.cover.hidden, "a resumed game opens behind the cover");
    console.log("word game page ok");
  }, 0);
}, 0);
"""

if not shutil.which("node"):
    print("skipped: no node")
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as d:
    t, u = pathlib.Path(d) / "t.js", pathlib.Path(d) / "u.js"
    t.write_text(JS)
    u.write_text(UI)
    out = subprocess.run(["node", str(t), str(CORE)], capture_output=True, text=True)
    ui = subprocess.run(["node", str(u), str(CORE), str(CORE.with_name("words.html"))],
                        capture_output=True, text=True)
assert out.returncode == 0, out.stdout + out.stderr
assert ui.returncode == 0, ui.stdout + ui.stderr
print("word game checks passed:", out.stdout.strip(), "/", ui.stdout.strip())
