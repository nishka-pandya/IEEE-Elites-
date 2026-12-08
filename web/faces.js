/* Cartoon face icons for players, drawn with canvas (no image files, crisp at any size).
   Keep the ids in sync with ICONS in server/roster.py. */
"use strict";

const FACES = [
  { id: "smiley", label: "Smiley" }, { id: "grin", label: "Grinner" }, { id: "shades", label: "Cool Shades" },
  { id: "sleepy", label: "Sleepy" }, { id: "grumpy", label: "Grumpy" }, { id: "wink", label: "Winker" },
  { id: "starry", label: "Starstruck" }, { id: "lovestruck", label: "Lovestruck" }, { id: "shocked", label: "Shocked" },
  { id: "silly", label: "Silly" }, { id: "mustache", label: "Mustache" }, { id: "pirate", label: "Pirate" },
  { id: "nerd", label: "Nerd" }, { id: "robot", label: "Robot" }, { id: "cat", label: "Cat" },
  { id: "alien", label: "Alien" }, { id: "cyclops", label: "Cyclops" }, { id: "masked", label: "Masked" },
];
const FACE_INK = "#141418", FACE_PINK = "#ff5c8a", FACE_GOLD = "#ffd54a", FACE_RED = "#e0245e";

/* Draws the face features centred on (cx, cy) inside a square of side s.
   Features are drawn in a -12..12 coordinate box, scaled to s. */
function drawFace(g, cx, cy, s, id) {
  const u = s / 24;
  g.save();
  g.translate(cx, cy); g.scale(u, u);
  g.lineCap = "round"; g.lineJoin = "round";
  const ink = FACE_INK;
  const dot = (x, y, r = 1.7, c = ink) => { g.fillStyle = c; g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fill(); };
  const stroke = (w = 1.8, c = ink) => { g.lineWidth = w; g.strokeStyle = c; g.stroke(); };
  const arc = (x, y, r, a0, a1, w = 1.8) => { g.beginPath(); g.arc(x, y, r, a0 * Math.PI, a1 * Math.PI); stroke(w); };
  const line = (pts, w = 1.8, c = ink) => { g.beginPath(); pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); stroke(w, c); };
  const eyes = (r = 1.7, y = -3) => { dot(-4.2, y, r); dot(4.2, y, r); };
  const smile = (r = 5, y = 1) => arc(0, y, r, 0.15, 0.85);
  const star = (x, y, r, c) => {
    g.beginPath();
    for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * 0.45 : r; g.lineTo(x + rr * Math.cos(a), y + rr * Math.sin(a)); }
    g.closePath(); g.fillStyle = c; g.fill(); stroke(0.8);
  };
  const heart = (x, y, r, c) => {
    g.beginPath(); g.moveTo(x, y + r * 0.9);
    g.bezierCurveTo(x - r * 1.6, y - r * 0.2, x - r * 0.6, y - r * 1.4, x, y - r * 0.4);
    g.bezierCurveTo(x + r * 0.6, y - r * 1.4, x + r * 1.6, y - r * 0.2, x, y + r * 0.9);
    g.fillStyle = c; g.fill();
  };
  switch (id) {
    case "grin":
      eyes();
      g.beginPath(); g.arc(0, 1.5, 6, 0, Math.PI); g.closePath(); g.fillStyle = "#fff"; g.fill(); stroke(1.6);
      line([[0, 1.5], [0, 4.2]], 1); line([[-3, 1.5], [-3, 3.6]], 1); line([[3, 1.5], [3, 3.6]], 1);
      break;
    case "shades":
      g.fillStyle = ink;
      [[-9, -6.5], [1.5, -6.5]].forEach(([x, y]) => { g.beginPath(); g.roundRect ? g.roundRect(x, y, 7.5, 5, 2) : g.rect(x, y, 7.5, 5); g.fill(); });
      line([[-1.5, -5], [1.5, -5]], 1.4); line([[-7.5, -5.5], [-5.5, -5.5]], 0.9, "#ffffffaa"); line([[3, -5.5], [5, -5.5]], 0.9, "#ffffffaa");
      g.beginPath(); g.moveTo(-3.5, 5); g.quadraticCurveTo(1, 7, 5, 3.5); stroke(1.8);
      break;
    case "sleepy":
      arc(-4.2, -4, 2.4, 0.1, 0.9, 1.6); arc(4.2, -4, 2.4, 0.1, 0.9, 1.6);
      g.beginPath(); g.ellipse(0.5, 5, 1.6, 2, 0, 0, Math.PI * 2); stroke(1.5);
      g.font = "bold 6px sans-serif"; g.fillStyle = ink; g.fillText("z", 6, -6.5); g.font = "bold 4px sans-serif"; g.fillText("z", 9, -9.5);
      break;
    case "grumpy":
      line([[-7.5, -7], [-2, -5]], 1.8); line([[7.5, -7], [2, -5]], 1.8); eyes(1.6, -2.5);
      arc(0, 9, 5, 1.2, 1.8);
      break;
    case "wink":
      dot(-4.2, -3); line([[2, -2.6], [4.2, -4.8], [6.4, -2.6]], 1.6);
      smile();
      g.beginPath(); g.arc(1.8, 5.2, 1.8, 0, Math.PI); g.fillStyle = FACE_PINK; g.fill();
      break;
    case "starry":
      star(-4.4, -3.2, 3.4, FACE_GOLD); star(4.4, -3.2, 3.4, FACE_GOLD);
      g.beginPath(); g.arc(0, 2, 5, 0, Math.PI); g.closePath(); g.fillStyle = ink; g.fill();
      g.beginPath(); g.arc(0, 5.5, 2.2, Math.PI, 0); g.fillStyle = FACE_PINK; g.fill();
      break;
    case "lovestruck":
      heart(-4.4, -3, 2.6, FACE_RED); heart(4.4, -3, 2.6, FACE_RED); smile(5, 1);
      break;
    case "shocked":
      [[-4.4], [4.4]].forEach(([x]) => { g.beginPath(); g.arc(x, -3, 3.2, 0, Math.PI * 2); g.fillStyle = "#fff"; g.fill(); stroke(1.2); dot(x, -3, 1.4); });
      g.beginPath(); g.ellipse(0, 5.5, 2.2, 3, 0, 0, Math.PI * 2); g.fillStyle = ink; g.fill();
      break;
    case "silly":
      g.beginPath(); g.arc(-4.4, -3, 3.2, 0, Math.PI * 2); g.fillStyle = "#fff"; g.fill(); stroke(1.2); dot(-3.4, -2, 1.4);
      dot(4.6, -3.5, 1.5);
      arc(0, 1.5, 5, 0.1, 0.9);
      g.fillStyle = FACE_PINK; g.beginPath(); g.roundRect ? g.roundRect(-1.2, 5.6, 4, 4.5, 2) : g.rect(-1.2, 5.6, 4, 4.5); g.fill();
      line([[0.8, 6.2], [0.8, 8.6]], 0.7, "#c03060");
      break;
    case "mustache":
      eyes(1.7, -4);
      g.fillStyle = ink;
      g.beginPath(); g.ellipse(-3.2, 3, 3.8, 1.7, -0.35, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.ellipse(3.2, 3, 3.8, 1.7, 0.35, 0, Math.PI * 2); g.fill();
      arc(0, 4, 2.4, 0.2, 0.8, 1.2);
      break;
    case "pirate":
      line([[-10, -9], [10, 0]], 1.2);
      dot(4.4, -3, 3.2); dot(-4.4, -3, 1.7);
      arc(0, 1, 5, 0.15, 0.85);
      g.fillStyle = "#fff"; g.fillRect(-2.6, 5.3, 2.4, 1.8);
      break;
    case "nerd":
      [[-4.6], [4.6]].forEach(([x]) => { g.beginPath(); g.arc(x, -3, 3.5, 0, Math.PI * 2); g.fillStyle = "#ffffffcc"; g.fill(); stroke(1.4); dot(x, -3, 1.3); });
      line([[-1.1, -3.4], [1.1, -3.4]], 1.2);
      arc(0, 0.5, 5, 0.18, 0.82);
      g.fillStyle = "#fff"; g.fillRect(-2, 5.2, 1.9, 2.4); g.fillRect(0.1, 5.2, 1.9, 2.4); g.strokeStyle = ink; g.lineWidth = 0.6;
      g.strokeRect(-2, 5.2, 1.9, 2.4); g.strokeRect(0.1, 5.2, 1.9, 2.4);
      break;
    case "robot":
      line([[0, -11.5], [0, -8.5]], 1.2); dot(0, -11.5, 1.2);
      g.fillStyle = "#fff"; g.fillRect(-8, -6.5, 5.6, 4.6); g.fillRect(2.4, -6.5, 5.6, 4.6);
      g.strokeStyle = ink; g.lineWidth = 1.2; g.strokeRect(-8, -6.5, 5.6, 4.6); g.strokeRect(2.4, -6.5, 5.6, 4.6);
      g.fillStyle = ink; g.fillRect(-6, -5, 2, 2); g.fillRect(4.4, -5, 2, 2);
      g.lineWidth = 1.4; g.strokeRect(-6, 2.5, 12, 4.5);
      [-3, 0, 3].forEach(x => line([[x, 2.5], [x, 7]], 1));
      break;
    case "cat":
      g.fillStyle = ink;
      g.beginPath(); g.moveTo(-10, -10); g.lineTo(-4.5, -10); g.lineTo(-10, -4.5); g.closePath(); g.fill();
      g.beginPath(); g.moveTo(10, -10); g.lineTo(4.5, -10); g.lineTo(10, -4.5); g.closePath(); g.fill();
      g.beginPath(); g.ellipse(-4.2, -2.5, 1.4, 2.2, 0, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.ellipse(4.2, -2.5, 1.4, 2.2, 0, 0, Math.PI * 2); g.fill();
      g.fillStyle = FACE_PINK; g.beginPath(); g.moveTo(-1.3, 1.5); g.lineTo(1.3, 1.5); g.lineTo(0, 2.8); g.closePath(); g.fill();
      arc(-1.4, 3, 1.4, 0.05, 0.95, 1.2); arc(1.4, 3, 1.4, 0.05, 0.95, 1.2);
      line([[-10, 1.5], [-4.5, 2.5]], 0.8); line([[-10, 4], [-4.5, 3.5]], 0.8); line([[10, 1.5], [4.5, 2.5]], 0.8); line([[10, 4], [4.5, 3.5]], 0.8);
      break;
    case "alien":
      dot(-6, -10, 1.3); dot(6, -10, 1.3);
      g.fillStyle = ink;
      g.beginPath(); g.ellipse(-4.6, -2, 3.6, 2.1, 0.55, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.ellipse(4.6, -2, 3.6, 2.1, -0.55, 0, Math.PI * 2); g.fill();
      dot(-5.4, -2.8, 0.8, "#fff"); dot(3.8, -2.8, 0.8, "#fff");
      line([[-1.5, 6], [1.5, 6]], 1.4);
      break;
    case "cyclops":
      g.beginPath(); g.arc(0, -2.5, 5.4, 0, Math.PI * 2); g.fillStyle = "#fff"; g.fill(); stroke(1.4);
      dot(0.6, -2, 2.4); dot(1.4, -3, 0.8, "#fff");
      arc(0, 4.5, 3, 0.2, 0.8, 1.6);
      break;
    case "masked":
      g.fillStyle = ink; g.beginPath(); g.roundRect ? g.roundRect(-9.5, -9.5, 19, 19, 4) : g.rect(-9.5, -9.5, 19, 19); g.fill();
      g.beginPath(); g.arc(0, -0.5, 4.6, 0, Math.PI * 2); stroke(1.8, "#fff");
      break;
    default:            // smiley
      eyes(); smile();
  }
  g.restore();
}

/* A face on its coloured tile, as an image URL (for <img> in HTML panels). Cached. */
const _faceCache = {};
function faceURL(id, color, size = 48, dead = false) {
  const key = `${id}|${color}|${size}|${dead}`;
  if (_faceCache[key]) return _faceCache[key];
  const c = document.createElement("canvas");
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  c.width = c.height = Math.round(size * dpr);
  const g = c.getContext("2d");
  g.scale(dpr, dpr);
  const r = size * 0.18, pad = Math.max(1, size * 0.04);
  g.fillStyle = dead ? "#2a2a34" : (color || "#555566");
  g.beginPath(); g.roundRect ? g.roundRect(pad, pad, size - 2 * pad, size - 2 * pad, r) : g.rect(pad, pad, size - 2 * pad, size - 2 * pad); g.fill();
  g.lineWidth = Math.max(1, size * 0.05); g.strokeStyle = "#000"; g.stroke();
  if (dead) g.globalAlpha = 0.45;
  drawFace(g, size / 2, size / 2, size * 0.86, id);
  return (_faceCache[key] = c.toDataURL());
}
