// Connect with Words: the rules with no screen in them. words.html
// draws the board; this file decides what a move is worth and whether it is
// one. Kept apart so tests/test_words.py can run it under Node.
//
// Standard English rules: 15x15 board, 100 tiles with 2 blanks, 7-tile racks,
// +50 for using all seven, exchange only while 7+ tiles remain in the bag, and
// the game ends when someone goes out on an empty bag or after six scoreless
// turns in a row. Words are checked against ENABLE (public domain) plus the
// five two-letter words later official lists added.
(function (root) {
  "use strict";

  const N = 15, RACK = 7, BINGO = 50, SCORELESS_END = 6;
  // letter: [count, points]; "?" is the blank
  const TILES = {
    A: [9, 1], B: [2, 3], C: [2, 3], D: [4, 2], E: [12, 1], F: [2, 4], G: [3, 2],
    H: [2, 4], I: [9, 1], J: [1, 8], K: [1, 5], L: [4, 1], M: [2, 3], N: [6, 1],
    O: [8, 1], P: [2, 3], Q: [1, 10], R: [6, 1], S: [4, 1], T: [6, 1], U: [4, 1],
    V: [2, 4], W: [2, 4], X: [1, 8], Y: [2, 4], Z: [1, 10], "?": [2, 0],
  };
  const EXTRA_WORDS = ["FE", "KI", "OI", "QI", "ZA"];

  // Premium squares for one quadrant (rows/cols 0-7); the board mirrors it.
  const QUADRANT = {
    TW: [[0, 0], [0, 7], [7, 0]],
    DW: [[1, 1], [2, 2], [3, 3], [4, 4], [7, 7]],
    TL: [[1, 5], [5, 1], [5, 5]],
    DL: [[0, 3], [2, 6], [3, 0], [3, 7], [6, 2], [6, 6], [7, 3]],
  };
  const PREMIUM = {};
  for (const [kind, cells] of Object.entries(QUADRANT)) {
    for (const [r, c] of cells) {
      for (const [rr, cc] of [[r, c], [r, N - 1 - c], [N - 1 - r, c], [N - 1 - r, N - 1 - c]]) {
        PREMIUM[rr + "," + cc] = kind;
        PREMIUM[cc + "," + rr] = kind;      // the board is symmetric about its diagonal
      }
    }
  }
  const premium = (r, c) => PREMIUM[r + "," + c] || null;
  const points = t => (t.blank ? 0 : TILES[t.letter][1]);

  function shuffled(list, rng) {
    const a = list.slice();
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }

  function newGame(names, rng = Math.random) {
    const bag = [];
    for (const [letter, [count]] of Object.entries(TILES)) {
      for (let i = 0; i < count; i++) bag.push(letter);
    }
    const state = {
      board: Array.from({ length: N }, () => Array(N).fill(null)),
      bag: shuffled(bag, rng),
      players: names.map(name => ({ name, rack: [], score: 0 })),
      turn: 0, scoreless: 0, over: false, log: [],
    };
    for (const p of state.players) refill(state, p);
    return state;
  }

  function refill(state, player) {
    while (player.rack.length < RACK && state.bag.length) player.rack.push(state.bag.pop());
  }

  // `placed` is [{r, c, letter, blank}]: the tiles put down this turn, with a
  // blank's chosen letter in `letter`. Returns {ok, error} or {ok, words, score}
  // where words is [{word, cells}].
  function evaluate(board, placed) {
    if (!placed.length) return { ok: false, error: "Place some tiles first." };
    const at = new Map(placed.map(t => [t.r + "," + t.c, t]));
    if (at.size !== placed.length) return { ok: false, error: "Two tiles on one square." };
    for (const t of placed) {
      if (t.r < 0 || t.r >= N || t.c < 0 || t.c >= N) return { ok: false, error: "Off the board." };
      if (board[t.r][t.c]) return { ok: false, error: "That square is taken." };
    }
    const tile = (r, c) => (r < 0 || r >= N || c < 0 || c >= N ? null
      : at.get(r + "," + c) || board[r][c]);
    const sameRow = placed.every(t => t.r === placed[0].r);
    const sameCol = placed.every(t => t.c === placed[0].c);
    if (!sameRow && !sameCol) return { ok: false, error: "Tiles must be in one row or one column." };

    // contiguous along the line, existing tiles filling the gaps
    const [dr, dc] = sameRow ? [0, 1] : [1, 0];
    const along = placed.map(t => (sameRow ? t.c : t.r));
    const lo = Math.min(...along), hi = Math.max(...along);
    for (let i = lo; i <= hi; i++) {
      if (!(sameRow ? tile(placed[0].r, i) : tile(i, placed[0].c))) {
        return { ok: false, error: "Tiles must make one unbroken line." };
      }
    }

    const empty = board.every(row => row.every(x => !x));
    if (empty) {
      if (!at.has("7,7")) return { ok: false, error: "The first word must cover the centre star." };
      if (placed.length < 2) return { ok: false, error: "A word needs at least two letters." };
    } else {
      const touches = placed.some(t => [[1, 0], [-1, 0], [0, 1], [0, -1]]
        .some(([a, b]) => board[t.r + a] && board[t.r + a][t.c + b]));
      if (!touches) return { ok: false, error: "The word must join the tiles already down." };
    }

    // a word through (r, c) in direction (dr, dc), if it is 2+ letters long
    function wordAt(r, c, dr, dc) {
      while (tile(r - dr, c - dc)) { r -= dr; c -= dc; }
      const cells = [];
      while (tile(r, c)) { cells.push([r, c]); r += dr; c += dc; }
      return cells.length > 1 ? cells : null;
    }
    // The word along the line, then each tile's word across it. A single tile
    // has no line, so its two words are simply across and down.
    const words = (placed.length === 1
      ? [wordAt(placed[0].r, placed[0].c, 0, 1), wordAt(placed[0].r, placed[0].c, 1, 0)]
      : [wordAt(placed[0].r, placed[0].c, dr, dc),
         ...placed.map(t => wordAt(t.r, t.c, dc, dr))]).filter(Boolean);
    if (!words.length) return { ok: false, error: "A word needs at least two letters." };

    let score = 0;
    const out = words.map(cells => {
      let sum = 0, mult = 1;
      for (const [r, c] of cells) {
        const t = tile(r, c), fresh = at.has(r + "," + c), p = fresh ? premium(r, c) : null;
        sum += points(t) * (p === "DL" ? 2 : p === "TL" ? 3 : 1);
        mult *= p === "DW" ? 2 : p === "TW" ? 3 : 1;
      }
      score += sum * mult;
      return { word: cells.map(([r, c]) => tile(r, c).letter).join(""), cells };
    });
    if (placed.length === RACK) score += BINGO;
    return { ok: true, words: out, score };
  }

  function unknownWords(words, dictionary) {
    return words.map(w => w.word).filter(w => !dictionary.has(w) && !EXTRA_WORDS.includes(w));
  }

  // Take the placed tiles out of the current player's rack: a blank by "?",
  // anything else by its letter. Returns the rack without them, or null.
  function takeFromRack(rack, placed) {
    const left = rack.slice();
    for (const t of placed) {
      const i = left.indexOf(t.blank ? "?" : t.letter);
      if (i < 0) return null;
      left.splice(i, 1);
    }
    return left;
  }

  function play(state, placed) {
    if (state.over) return { ok: false, error: "The game is over." };
    const res = evaluate(state.board, placed);
    if (!res.ok) return res;
    const p = state.players[state.turn];
    const left = takeFromRack(p.rack, placed);
    if (!left) return { ok: false, error: "Those tiles are not on your rack." };
    for (const t of placed) state.board[t.r][t.c] = { letter: t.letter, blank: !!t.blank };
    p.rack = left;
    p.score += res.score;
    refill(state, p);
    state.scoreless = 0;
    state.log.push(`${p.name}: ${res.words.map(w => w.word).join(", ")} for ${res.score}`);
    if (!p.rack.length && !state.bag.length) finish(state, p);
    else next(state);
    return res;
  }

  function pass(state) {
    if (state.over) return;
    state.log.push(`${state.players[state.turn].name} passed`);
    scoreless(state);
  }

  function exchange(state, letters, rng = Math.random) {
    if (state.over) return { ok: false, error: "The game is over." };
    if (state.bag.length < RACK) return { ok: false, error: "Fewer than 7 tiles left: no exchanges." };
    const p = state.players[state.turn];
    const left = takeFromRack(p.rack, letters.map(l => ({ letter: l, blank: l === "?" })));
    if (!left || !letters.length) return { ok: false, error: "Pick tiles from your rack." };
    p.rack = left;
    refill(state, p);
    state.bag = shuffled(state.bag.concat(letters), rng);
    state.log.push(`${p.name} exchanged ${letters.length}`);
    scoreless(state);
    return { ok: true };
  }

  function scoreless(state) {
    state.scoreless++;
    if (state.scoreless >= SCORELESS_END) finish(state, null);
    else next(state);
  }

  function next(state) { state.turn = (state.turn + 1) % state.players.length; }

  // Everyone loses what is left on their rack; whoever went out gains the lot.
  function finish(state, out) {
    let left = 0;
    for (const p of state.players) {
      const v = p.rack.reduce((s, l) => s + TILES[l][1], 0);
      p.score -= v;
      left += v;
    }
    if (out) out.score += left;
    state.over = true;
    const top = Math.max(...state.players.map(p => p.score));
    const winners = state.players.filter(p => p.score === top).map(p => p.name);
    state.log.push(winners.length > 1 ? "A draw." : `${winners[0]} wins.`);
  }

  const api = { N, RACK, TILES, EXTRA_WORDS, premium, points, newGame, evaluate,
                unknownWords, play, pass, exchange, takeFromRack };
  root.WordsCore = api;
  if (typeof module !== "undefined") module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
