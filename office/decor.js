// Agent Office · room decor: rug, posters, plants, desk lamp, cat items (procedural; posters can show images from settings.wall_images)
import * as THREE from 'three';

const M = new Map();
const mat = (color, extra = {}) => {
  const k = color + JSON.stringify(extra);
  if (!M.has(k)) M.set(k, new THREE.MeshStandardMaterial({ color, roughness:.85, ...extra }));
  return M.get(k);
};
function piece(g, geo, m, x, y, z, shadow = true) {
  const p = new THREE.Mesh(geo, m); p.position.set(x, y, z);
  p.castShadow = shadow; p.receiveShadow = true; g.add(p); return p;
}
function canvas(w, h) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return { x:c.getContext('2d'), t };
}
// small deterministic random: every room looks the same on every load
function seeded(s) { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0) / 4294967296); }

/* ---------- rug ---------- */
function rugTexture(colors, r) {
  const { x, t } = canvas(512, 256);
  x.fillStyle = colors[0]; x.fillRect(0, 0, 512, 256);
  x.fillStyle = colors[1]; x.fillRect(14, 14, 484, 228);
  x.fillStyle = colors[0]; x.fillRect(26, 26, 460, 204);
  const diamond = (cx, cy, w, h, c) => { x.fillStyle = c; x.beginPath(); x.moveTo(cx, cy - h); x.lineTo(cx + w, cy); x.lineTo(cx, cy + h); x.lineTo(cx - w, cy); x.fill(); };
  for (let i = 0; i < 5; i++) {
    const cx = 70 + i * 93;
    diamond(cx, 128, 38, 70, colors[2]); diamond(cx, 128, 24, 44, colors[3]); diamond(cx, 128, 10, 18, colors[1]);
  }
  x.fillStyle = colors[3];
  for (let i = 0; i < 24; i++) { x.fillRect(30 + i * 19.5, 34, 8, 8); x.fillRect(30 + i * 19.5, 214, 8, 8); }
  x.globalAlpha = .08; x.fillStyle = '#000';
  for (let i = 0; i < 1600; i++) x.fillRect(r() * 512, r() * 256, 2, 1);
  t.needsUpdate = true; return t;
}
function rug(g, room, r) {
  const colors = [room.rug1, '#fff5e6', room.wall || room.rug2, room.rug2];
  const edge = mat('#e9dccb');
  const m = new THREE.Mesh(new THREE.BoxGeometry(5.2, .025, 2.6), [edge, edge, new THREE.MeshStandardMaterial({ map:rugTexture(colors, r), roughness:.95 }), edge, edge, edge]);
  m.position.set(0, .125, .75); m.receiveShadow = true; g.add(m);
}

/* ---------- posters ---------- */
const POSTERS = [
  (x, a, b) => { x.fillStyle = a; x.fillRect(0, 0, 200, 260); x.fillStyle = '#fff5e6'; x.beginPath(); x.arc(100, 120, 62, 0, 7); x.fill(); x.fillStyle = b; [0, 1, 2].forEach(i => x.fillRect(30, 200 + i * 14, 140, 7)); },
  (x, a, b) => { x.fillStyle = '#fff5e6'; x.fillRect(0, 0, 200, 260); x.fillStyle = a; x.beginPath(); x.moveTo(40, 190); x.lineTo(55, 70); x.lineTo(85, 110); x.lineTo(115, 110); x.lineTo(145, 70); x.lineTo(160, 190); x.closePath(); x.fill();
    x.fillStyle = '#fff5e6'; [[80, 140], [120, 140]].forEach(([cx, cy]) => { x.beginPath(); x.arc(cx, cy, 9, 0, 7); x.fill(); }); x.fillStyle = b; x.font = '700 28px sans-serif'; x.textAlign = 'center'; x.fillText('MEOW', 100, 238); },
  (x, a, b) => { x.fillStyle = b; x.fillRect(0, 0, 200, 260); for (let i = 0; i < 6; i++) { x.fillStyle = i % 2 ? a : '#fff5e6'; x.beginPath(); x.arc(100, 260, 210 - i * 34, Math.PI, 0); x.fill(); } },
  (x, a, b) => { x.fillStyle = '#fff5e6'; x.fillRect(0, 0, 200, 260); x.fillStyle = a; x.fillRect(20, 20, 75, 105); x.fillStyle = b; x.fillRect(105, 20, 75, 105); x.fillStyle = b; x.fillRect(20, 135, 75, 105); x.fillStyle = a; x.beginPath(); x.arc(142, 187, 36, 0, 7); x.fill(); },
];
/* ---------- pictures (wall frames, desk screens) ----------
   item = "path" or { src, fit:'contain'|'cover', focus:[x, y], caption, label, sub }: contain (default) suits logos,
   cover suits photos (focus picks the part kept, caption is written along the bottom); label (and sub) is drawn as a
   text sign while the file is missing. Same-origin files (e.g. assets/...) work. */
const IMAGES = new Map();
const asItem = v => typeof v === 'string' ? { src:v } : v && typeof v === 'object' ? v : null;
export function loadPicture(v) {
  const src = asItem(v)?.src; if (typeof src !== 'string' || !src) return Promise.resolve(null);
  if (!IMAGES.has(src)) IMAGES.set(src, new Promise(ok => { const i = new Image(); i.crossOrigin = 'anonymous'; i.onload = () => ok(i); i.onerror = () => ok(null); i.src = src; }));
  return IMAGES.get(src);
}
// paints the picture (or its label) into the box on a white background; false = nothing to show
export function paintPicture(ctx, x, y, W, H, v, img) {
  const it = asItem(v) || {}, str = s => typeof s === 'string' ? s.slice(0, 30) : '', label = str(it.label), sub = str(it.sub);
  if (!img && !label) return false;
  ctx.save(); ctx.beginPath(); ctx.rect(x, y, W, H); ctx.clip();
  if (img) {
    ctx.fillStyle = '#ffffff'; ctx.fillRect(x, y, W, H);
    const cover = it.fit === 'cover', pad = cover ? 0 : Math.round(Math.min(W, H) * .1);
    const k = (cover ? Math.max : Math.min)((W - 2 * pad) / img.width, (H - 2 * pad) / img.height), w = img.width * k, h = img.height * k;
    // focus [x, y] in 0..1: which part of a photo stays in the frame when it is cropped (default: the middle)
    const [fx, fy] = Array.isArray(it.focus) ? it.focus.map(n => Math.min(1, Math.max(0, Number(n) || 0))) : [.5, .5];
    ctx.drawImage(img, x + (W - w) * fx, y + (H - h) * fy, w, h);
    const caption = str(it.caption);
    if (caption) { // a dark strip along the bottom with the caption, e.g. "Roche · Basel"
      const band = Math.round(H * .12);
      let size = Math.round(band * .42);
      do { ctx.font = '600 ' + size + 'px Inter, sans-serif'; size -= 1; } while (size > 9 && ctx.measureText(caption).width > W * .88);
      ctx.fillStyle = 'rgba(24,20,17,.74)'; ctx.fillRect(x, y + H - band, W, band);
      ctx.fillStyle = '#ffffff'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(caption, x + W * .06, y + H - band / 2);
    }
  } else { // a text sign: the label (and sub line) on a dark panel with an accent line
    ctx.fillStyle = '#2f2a25'; ctx.fillRect(x, y, W, H);
    let size = Math.round(H * .2);
    do { ctx.font = '700 ' + size + 'px "Space Grotesk", sans-serif'; size -= 2; } while (size > 10 && ctx.measureText(label).width > W * .8);
    const cy = y + H / 2 - (sub ? size * .35 : 0);
    ctx.fillStyle = '#ffffff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(label, x + W / 2, cy);
    ctx.fillStyle = '#ff7a59'; ctx.fillRect(x + W / 2 - W * .12, cy + size * .75, W * .24, Math.max(3, size * .08));
    if (sub) { ctx.fillStyle = '#c7b9a6'; ctx.font = '500 ' + Math.round(size * .42) + 'px Inter, sans-serif'; ctx.fillText(sub, x + W / 2, cy + size * 1.35); }
  }
  ctx.restore(); return true;
}
function poster(g, x, y, z, ry, kind, a, b, image) {
  const { x:ctx, t } = canvas(400, 520);
  ctx.scale(2, 2); POSTERS[kind % POSTERS.length](ctx, a, b); ctx.setTransform(1, 0, 0, 1, 0, 0); t.needsUpdate = true;
  if (image) loadPicture(image).then(img => { if (paintPicture(ctx, 0, 0, 400, 520, image, img)) t.needsUpdate = true; });
  const p = new THREE.Group(); p.position.set(x, y, z); p.rotation.y = ry; g.add(p);
  piece(p, new THREE.BoxGeometry(.86, 1.1, .04), mat('#4a3f35'), 0, 0, 0, false);
  // a little self-light so pictures read clearly on the shaded side wall
  piece(p, new THREE.PlaneGeometry(.74, .96), new THREE.MeshStandardMaterial({ map:t, roughness:.7, emissive:'#ffffff', emissiveMap:t, emissiveIntensity:.45 }), 0, 0, .025, false);
}

/* ---------- plants (different heights) ---------- */
const LEAF = ['#6fae5c', '#82c06a', '#5d9a55', '#9ccc6b'];
function plant(g, x, z, size, r, pot) {
  const s = new THREE.Group(); s.position.set(x, .12, z); g.add(s);
  piece(s, new THREE.CylinderGeometry(.22 * size, .17 * size, .36 * size, 18), mat(pot), 0, .18 * size, 0);
  if (size > 1.2) { // tall: trunk + crown
    piece(s, new THREE.CylinderGeometry(.03, .04, 1.1 * size, 6), mat('#7a5a3a'), 0, .9 * size, 0);
    for (let i = 0; i < 7; i++) {
      const y = (1.1 + r() * .7) * size, a = r() * 6.28;
      const leaf = piece(s, new THREE.IcosahedronGeometry((.2 + r() * .14) * size, 0), mat(LEAF[i % 4], { flatShading:true }), Math.cos(a) * .22 * size, y, Math.sin(a) * .22 * size);
      leaf.scale.y = .8;
    }
  } else { // short: spreading leaves
    for (let i = 0; i < 9; i++) {
      const a = i / 9 * 6.28 + r() * .3;
      const y = piece(s, new THREE.SphereGeometry(.13 * size, 8, 6), mat(LEAF[i % 4], { flatShading:true }), Math.cos(a) * .2 * size, (.42 + r() * .3) * size, Math.sin(a) * .2 * size);
      y.scale.set(.6, 1.4, .6); y.rotation.set(Math.sin(a) * .6, 0, -Math.cos(a) * .6);
    }
  }
}

/* ---------- cat items ---------- */
function catBed(g, x, z, color) {
  const y = new THREE.Group(); y.position.set(x, .13, z); g.add(y);
  piece(y, new THREE.TorusGeometry(.36, .13, 12, 28), mat(color, { roughness:.95 }), 0, .1, 0).rotation.x = Math.PI / 2;
  piece(y, new THREE.CylinderGeometry(.34, .34, .08, 24), mat('#fff3e2', { roughness:.95 }), 0, .05, 0);
}
function foodBowl(g, x, z, color) {
  const k = new THREE.Group(); k.position.set(x, .13, z); g.add(k);
  piece(k, new THREE.CylinderGeometry(.2, .15, .1, 20), mat(color, { roughness:.4 }), 0, .05, 0);
  for (let i = 0; i < 10; i++) piece(k, new THREE.SphereGeometry(.035, 6, 4), mat('#b9824a'), (Math.random() - .5) * .2, .11, (Math.random() - .5) * .2, false);
}
function scratcher(g, x, z, color) {
  const t = new THREE.Group(); t.position.set(x, .12, z); g.add(t);
  piece(t, new THREE.BoxGeometry(.7, .08, .7), mat(color), 0, .04, 0);
  piece(t, new THREE.CylinderGeometry(.1, .1, 1.1, 14), mat('#d8bf8f', { roughness:1 }), 0, .63, 0);
  piece(t, new THREE.BoxGeometry(.55, .07, .55), mat(color), 0, 1.2, 0);
  piece(t, new THREE.SphereGeometry(.07, 12, 8), mat('#ff7a59'), .18, .95, .18);
  piece(t, new THREE.CylinderGeometry(.006, .006, .26, 4), mat('#6d5a48'), .18, 1.09, .18, false);
}
function yarnBall(g, x, z, color) {
  const { x:ctx, t } = canvas(128, 64);
  ctx.fillStyle = color; ctx.fillRect(0, 0, 128, 64); ctx.strokeStyle = 'rgba(255,255,255,.35)'; ctx.lineWidth = 2;
  for (let i = 0; i < 18; i++) { ctx.beginPath(); ctx.moveTo(i * 9, 0); ctx.lineTo(i * 9 + 30, 64); ctx.stroke(); }
  t.needsUpdate = true;
  const y = new THREE.Group(); y.position.set(x, 0, z); g.add(y);
  piece(y, new THREE.SphereGeometry(.14, 16, 12), new THREE.MeshStandardMaterial({ map:t, roughness:1 }), 0, .26, 0);
  y.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3([new THREE.Vector3(.1, .14, 0), new THREE.Vector3(.4, .13, .2), new THREE.Vector3(.7, .13, -.1)]), 20, .01, 4), mat(color)));
}

/* ---------- setup ---------- */
const ITEMS = [catBed, foodBowl, scratcher, yarnBall];
export function buildDecor(rooms, images = []) {
  let n = 0; const nextImage = () => images.length ? images[n++ % images.length] : null;
  rooms.forEach((room, i) => {
    const g = room.group; if (!g) return;
    const r = seeded(room.id);
    const wall = room.wall || room.rug1; // the glass CEO room has no wall
    if (!room.gold) rug(g, room, r);
    const W = (room.w0 ?? room.w) / 2, D = (room.d0 ?? room.d) / 2; // base size; index.html pushes items outward in wide rooms
    if (!room.glass) {
      poster(g, -W + .27, 1.65, -.9, Math.PI / 2, i, room.wall, room.rug2, nextImage());
      poster(g, -W + .27, 1.5, .5, Math.PI / 2, i + 1, room.rug2, room.wall, nextImage());
    }
    const pot = ['#e9805f', '#f2c14e', '#7fb5dc', '#b39ae6', '#fff5e6'][i % 5];
    plant(g, W - .7, D - 1.0, 1.5, r, pot);
    plant(g, -W + .8, D - 1.4, .9, r, '#fff5e6');
    ITEMS[i % 4](g, 2.3, 1.75, room.rug2); ITEMS[(i + 2) % 4](g, -2.4, 1.6, wall);
  });
}
// desk lamp: lit, warm shade
const SHADE = new THREE.MeshStandardMaterial({ color:'#fff1cf', emissive:'#ffc46b', emissiveIntensity:1.4, roughness:.6, side:THREE.DoubleSide });
export function deskLamp(g, x = .8, z = .55) {
  const l = new THREE.Group(); l.position.set(x, .86, z); g.add(l);
  piece(l, new THREE.CylinderGeometry(.09, .1, .03, 16), mat('#3d352e'), 0, .015, 0);
  piece(l, new THREE.CylinderGeometry(.012, .012, .42, 6), mat('#3d352e'), 0, .23, 0);
  piece(l, new THREE.ConeGeometry(.16, .18, 18, 1, true), SHADE, 0, .46, 0);
  const glow = new THREE.Mesh(new THREE.CircleGeometry(.3, 20), new THREE.MeshBasicMaterial({ color:'#ffd27f', transparent:true, opacity:.35, depthWrite:false }));
  glow.rotation.x = -Math.PI / 2; glow.position.y = .006; l.add(glow);
}
