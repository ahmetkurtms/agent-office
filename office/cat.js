// Agent Office · procedural 3D cat (no external models or textures)
// createCat({ pattern, tone, kitten, accessory }) → { group, setState, update, state, pattern }
// Frame: root = top of the chair seat, the cat faces +z.
import * as THREE from 'three';

export const PATTERNS = {
  'tabby':      { body:'#c98a4b', stripe:'#6a4326', belly:'#f2dfc4', muzzle:'#f5e7d2', cheek:'#d9a571', paw:'#f0dcc2', ear:'#b97a40', tail:'#c98a4b', eye:'#9cc24a', whisker:'#fffaf0', nose:'#d98583', inner:'#f0a8a6', striped:1 },
  'gray-tabby': { body:'#9b9893', stripe:'#4a4744', belly:'#ebe7df', muzzle:'#f0ece5', cheek:'#b5b2ad', paw:'#e6e2da', ear:'#8a8783', tail:'#9b9893', eye:'#d9b23e', whisker:'#fffaf0', nose:'#c98a8c', inner:'#eaa6a8', striped:1 },
  'ginger':     { body:'#e49a50', stripe:'#bf6c2c', belly:'#f7dfbb', muzzle:'#f9e9d2', cheek:'#efb072', paw:'#f6d9b0', ear:'#d98a42', tail:'#e49a50', eye:'#a8c84a', whisker:'#fffaf0', nose:'#e08c86', inner:'#f2aaa4', striped:.55 },
  'black':      { body:'#2b2828', belly:'#322e2e', muzzle:'#3a3434', cheek:'#302c2c', paw:'#2b2828', ear:'#2b2828', tail:'#2b2828', eye:'#dcc43a', whisker:'#f4f1ea', nose:'#b9767c', inner:'#8a5e62' },
  'tuxedo':     { body:'#272424', belly:'#f8f5ef', muzzle:'#f8f5ef', cheek:'#f8f5ef', paw:'#f8f5ef', ear:'#272424', tail:'#272424', eye:'#b9cd3e', whisker:'#fffdf8', nose:'#e8999f', inner:'#e3a2a6', mask:1 },
  'gray-white': { body:'#8d9196', belly:'#f7f5f1', muzzle:'#f7f5f1', cheek:'#f7f5f1', paw:'#f7f5f1', ear:'#8d9196', tail:'#8d9196', eye:'#e3b548', whisker:'#fffdf8', nose:'#eaa0a6', inner:'#eeaab0', mask:1 },
  'siamese':    { body:'#efe3cd', point:'#57402f', belly:'#f6eedf', muzzle:'#5f4635', cheek:'#a88a6e', paw:'#57402f', ear:'#57402f', tail:'#57402f', eye:'#5aa2e6', whisker:'#fffaf0', nose:'#5a3f36', inner:'#b08478', siamese:1 },
};

/* ---------- shared geometry ---------- */
const GEO = (() => {
  const sphere = new THREE.SphereGeometry(1, 30, 22);
  const leg = new THREE.CapsuleGeometry(.055, .34, 6, 14); leg.translate(0, -.22, 0);
  const tail = new THREE.CapsuleGeometry(.046, .1, 5, 12); tail.translate(0, .06, 0);
  const ear = new THREE.ConeGeometry(.1, .2, 18); ear.translate(0, .1, 0);
  const earInner = new THREE.ConeGeometry(.064, .14, 14); earInner.translate(0, .07, 0);
  const arc = new THREE.TorusGeometry(.05, .011, 6, 16, Math.PI);
  const whiskers = new THREE.BufferGeometry();
  const pts = [];
  [-1, 1].forEach(s => [[-.03, .04], [-.075, .0], [-.12, -.04]].forEach(([dy, dz]) => {
    pts.push(s * .085, -.08, .25, s * .34, -.08 + dy, .19 + dz);
  }));
  whiskers.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3));
  const bowtie = new THREE.ConeGeometry(.06, .11, 4); bowtie.rotateZ(Math.PI / 2); bowtie.translate(-.055, 0, 0);
  const collar = new THREE.TorusGeometry(.15, .022, 8, 28);
  const shieldShape = new THREE.Shape();
  shieldShape.moveTo(0, .09); shieldShape.lineTo(.075, .065); shieldShape.lineTo(.065, -.03); shieldShape.lineTo(0, -.09); shieldShape.lineTo(-.065, -.03); shieldShape.lineTo(-.075, .065); shieldShape.closePath();
  const shield = new THREE.ExtrudeGeometry(shieldShape, { depth:.02, bevelEnabled:true, bevelSize:.006, bevelThickness:.006, bevelSegments:2 });
  return { sphere, leg, tail, ear, earInner, arc, whiskers, bowtie, collar, shield };
})();

/* ---------- textures (once per pattern) ---------- */
function canvas(w, h) { const c = document.createElement('canvas'); c.width = w; c.height = h; return { c, x:c.getContext('2d') }; }
function toTexture(c) { const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t; }
function furNoise(x, w, h, color, count = 2600) {
  x.globalAlpha = .07; x.fillStyle = color;
  for (let i = 0; i < count; i++) { const px = Math.random() * w, py = Math.random() * h; x.fillRect(px, py, 1 + Math.random() * 2, 3 + Math.random() * 5); }
  x.globalAlpha = 1;
}
// SphereGeometry UV: u=.25 front (+z), u=.75 back; top of canvas = top of sphere
function bodyTexture(p) {
  const W = 512, H = 256, { c, x } = canvas(W, H);
  x.fillStyle = p.body; x.fillRect(0, 0, W, H);
  if (p.siamese) {
    const g = x.createLinearGradient(0, 0, W, 0);
    g.addColorStop(0, 'rgba(120,90,60,.10)'); g.addColorStop(.25, 'rgba(255,255,255,0)'); g.addColorStop(.75, 'rgba(110,80,55,.22)'); g.addColorStop(1, 'rgba(120,90,60,.10)');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
  }
  if (p.striped) {
    x.strokeStyle = p.stripe; x.lineCap = 'round'; x.globalAlpha = p.striped;
    for (let i = 0; i < 9; i++) {
      const y0 = 30 + i * 24; x.lineWidth = 7 + (i % 3) * 2;
      x.beginPath();
      for (let u = .42; u <= 1.08; u += .01) { const px = u * W, py = y0 + Math.sin(u * 22 + i) * 6; u === .42 ? x.moveTo(px, py) : x.lineTo(px, py); }
      x.stroke();
      x.beginPath();
      for (let u = -.08; u <= .1; u += .01) { const px = u * W + (u < 0 ? W : 0), py = y0 + Math.sin(u * 22 + i) * 6; x.lineTo(px, py); }
      x.stroke();
    }
    x.globalAlpha = 1;
  }
  if (p.belly && !p.mask) { // lighter belly at the front
    const g = x.createRadialGradient(.25 * W, .62 * H, 10, .25 * W, .62 * H, 110);
    g.addColorStop(0, p.belly); g.addColorStop(.6, p.belly); g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
  }
  furNoise(x, W, H, p.siamese || p.mask || !p.stripe ? '#ffffff' : p.stripe);
  return toTexture(c);
}
function headTexture(p) {
  const W = 512, H = 256, { c, x } = canvas(W, H);
  x.fillStyle = p.body; x.fillRect(0, 0, W, H);
  const cx = .25 * W;
  if (p.siamese) {
    const g = x.createRadialGradient(cx, .62 * H, 8, cx, .6 * H, 95);
    g.addColorStop(0, p.point); g.addColorStop(.55, p.point); g.addColorStop(1, 'rgba(87,64,47,0)');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
  }
  if (p.mask) { // white inverted V on the face (tuxedo / gray-white)
    x.fillStyle = p.muzzle; x.beginPath();
    x.moveTo(cx, .38 * H); x.quadraticCurveTo(cx + 22, .55 * H, cx + 62, H); x.lineTo(cx - 62, H); x.quadraticCurveTo(cx - 22, .55 * H, cx, .38 * H); x.fill();
  }
  if (p.striped) { // M marks on the forehead + cheek stripes
    x.strokeStyle = p.stripe; x.lineCap = 'round'; x.lineWidth = 6; x.globalAlpha = Math.min(1, p.striped + .2);
    [[-20, 24], [-7, 30], [7, 30], [20, 24]].forEach(([dx, len]) => { x.beginPath(); x.moveTo(cx + dx, .14 * H); x.lineTo(cx + dx * 1.15, .14 * H + len); x.stroke(); });
    [-1, 1].forEach(s => [0, 1].forEach(k => { x.beginPath(); x.moveTo(cx + s * (70 + k * 6), (.5 + k * .07) * H); x.lineTo(cx + s * (110 + k * 10), (.47 + k * .07) * H); x.stroke(); }));
    for (let i = 0; i < 6; i++) { x.beginPath(); x.moveTo(.45 * W + i * 40, 0); x.lineTo(.45 * W + i * 40 + 8, .4 * H); x.stroke(); }
    x.globalAlpha = 1;
  }
  furNoise(x, W, H, '#ffffff', 1200);
  return toTexture(c);
}
function ringTexture(p) {
  const { c, x } = canvas(64, 128);
  x.fillStyle = p.tail; x.fillRect(0, 0, 64, 128);
  if (p.striped) { x.fillStyle = p.stripe; x.globalAlpha = p.striped; [26, 80].forEach(y => x.fillRect(0, y, 64, 16)); x.globalAlpha = 1; }
  return toTexture(c);
}

/* ---------- material cache ---------- */
const MAT = new Map();
function fur(key, opts, translucent) {
  const k = key + (translucent ? '|t' : '');
  if (!MAT.has(k)) {
    const m = new THREE.MeshPhysicalMaterial({ roughness:.9, metalness:0, sheen:.6, sheenRoughness:.55, sheenColor:new THREE.Color('#fff4e6'), ...opts });
    if (translucent) { m.transparent = true; m.opacity = .58; }
    MAT.set(k, m);
  }
  return MAT.get(k);
}
const TEX = new Map();
function texture(pattern, kind, make) { const k = pattern + kind; if (!TEX.has(k)) TEX.set(k, make()); return TEX.get(k); }
function patternMaterials(pattern, tone, translucent) {
  const p = PATTERNS[pattern] || PATTERNS.tabby;
  const tk = Math.round(tone * 4) / 4; // round the tone so materials can be shared
  const light = new THREE.Color(1, 1, 1).multiplyScalar(1 + tk * .08);
  const tint = (c) => new THREE.Color(c).offsetHSL(0, 0, tk * .035);
  const k = pattern + '|' + tk;
  const m = {
    body: fur(k + 'b', { map:texture(pattern, 'b', () => bodyTexture(p)), color:light }, translucent),
    head: fur(k + 'h', { map:texture(pattern, 'h', () => headTexture(p)), color:light }, translucent),
    ring: fur(k + 'r', { map:texture(pattern, 'r', () => ringTexture(p)), color:light }, translucent),
    belly: fur(k + 'y', { color:tint(p.belly) }, translucent),
    muzzle: fur(k + 'm', { color:tint(p.muzzle) }, translucent),
    cheek: fur(k + 'c', { color:tint(p.cheek) }, translucent),
    paw: fur(k + 'p', { color:tint(p.paw) }, translucent),
    ear: fur(k + 'e', { color:tint(p.ear) }, translucent),
    inner: fur(pattern + 'in', { color:p.inner, roughness:.7, sheen:0 }, translucent),
    nose: fur(pattern + 'n', { color:p.nose, roughness:.45, sheen:0 }, translucent),
    eye: fur(pattern + 'ey', { color:p.eye, roughness:.15, sheen:0, clearcoat:1, emissive:p.eye, emissiveIntensity:.12 }, translucent),
    whisker: new THREE.LineBasicMaterial({ color:p.whisker, transparent:true, opacity:.85 }),
    leg: p.siamese ? fur(k + 'sl', { color:tint(p.point) }, translucent) : fur(k + 'r', {}, translucent),
  };
  return { p, m };
}
const SHARED = {
  pupil: new THREE.MeshPhysicalMaterial({ color:'#0d0b0b', roughness:.1, clearcoat:1 }),
  glint: new THREE.MeshBasicMaterial({ color:'#ffffff' }),
  line: new THREE.MeshBasicMaterial({ color:'#2a2220' }),
  lightLine: new THREE.MeshBasicMaterial({ color:'#b9aea4' }),
  mouth: new THREE.MeshStandardMaterial({ color:'#5a2228', roughness:.6 }),
  red: new THREE.MeshStandardMaterial({ color:'#d8433a', roughness:.55 }),
  gold: new THREE.MeshStandardMaterial({ color:'#e2b54a', roughness:.25, metalness:.85 }),
  shield: new THREE.MeshStandardMaterial({ color:'#4f6b5a', roughness:.4, metalness:.3 }),
};

/* ---------- poses: [px,py,pz, rx,ry,rz, sx,sy,sz] ---------- */
const P = (p = [0, 0, 0], r = [0, 0, 0], s = [1, 1, 1]) => [...p, ...r, ...s];
const mirror = (a) => [-a[0], a[1], a[2], a[3], -a[4], -a[5], a[6], a[7], a[8]];
function completePose(p) {
  const o = { ...p };
  ['hip', 'foot', 'ear', 'front'].forEach(n => { if (o[n + 'L'] && !o[n + 'R']) o[n + 'R'] = mirror(o[n + 'L']); });
  return o;
}
const TAIL_SIT = [P([0, .05, -.27], [-1.57, 0, 1.2]), P([0, .12, 0], [0, 0, .42]), P([0, .12, 0], [0, 0, .42]), P([0, .12, 0], [0, 0, .4]), P([0, .12, 0], [.35, 0, .3]), P([0, .12, 0], [.45, 0, .2])];
const TAIL_CURL = [P([0, .07, -.29], [-1.57, 0, 1.4]), P([0, .12, 0], [0, 0, .5]), P([0, .12, 0], [0, 0, .5]), P([0, .12, 0], [0, 0, .5]), P([0, .12, 0], [0, 0, .45]), P([0, .12, 0], [0, 0, .4])];
const POSE = {
  sit: completePose({
    root: P(), body: P([0, .36, -.02], [.1, 0, 0], [.3, .38, .29]), chest: P([0, .47, .17], [.15, 0, 0], [.19, .25, .13]),
    hipL: P([-.16, .17, -.04], [0, 0, 0], [.15, .16, .21]), footL: P([-.15, .04, .16], [0, 0, 0], [.075, .05, .11]),
    head: P([0, .86, .08]), earL: P([-.15, .16, -.01], [-.1, 0, .32]), frontL: P([-.11, .52, .17], [-1.2, 0, .04]),
    neck: P([0, .64, .17], [.25, 0, 0]),
    ...Object.fromEntries(TAIL_SIT.map((v, i) => ['t' + i, v])),
  }),
  // asleep: curled up in the empty left corner of the desk, next to the laptop
  curl: completePose({
    root: P([-.62, .3, .84], [0, -.2, 0]), body: P([0, .19, -.03], [0, 0, 0], [.34, .21, .3]), chest: P([0, .17, .15], [0, 0, 0], [.17, .12, .1]),
    hipL: P([-.14, .13, -.1], [0, 0, 0], [.15, .12, .19]), footL: P([-.13, .05, .1], [0, 0, 0], [.06, .04, .08]),
    head: P([.03, .25, .13], [.3, -.1, .22], [.95, .95, .95]), earL: P([-.15, .15, -.02], [-.35, 0, .6]), frontL: P([-.09, .16, .06], [-1.5, 0, 0], [1, .5, 1]),
    neck: P([.04, .25, .16], [.6, 0, 0], [.8, .8, .8]),
    ...Object.fromEntries(TAIL_CURL.map((v, i) => ['t' + i, v])),
  }),
};

/* ---------- cat ---------- */
const FACE0 = { open:1, lookX:0, lookY:0, happy:0 };
export function createCat({ pattern = 'tabby', tone = 0, kitten = false, accessory = {} } = {}) {
  const { p, m } = patternMaterials(pattern, tone, kitten);
  const group = new THREE.Group();
  const dark = new THREE.Color(p.body).getHSL({}).l < .25 && !p.mask || pattern === 'tuxedo';
  const root = new THREE.Group(); group.add(root);
  const node = { root };
  const mesh = (parent, geo, mat, pos = [0, 0, 0], s = [1, 1, 1], shadow = true) => {
    const x = new THREE.Mesh(geo, mat); x.position.set(...pos); x.scale.set(...s);
    if (shadow) { x.castShadow = true; x.receiveShadow = true; }
    parent.add(x); return x;
  };
  const part = (name, parent = root) => { const g = new THREE.Group(); parent.add(g); node[name] = g; return g; };

  // body parts: node = group, scale on the group (unit sphere)
  mesh(part('body'), GEO.sphere, m.body);
  mesh(part('chest'), GEO.sphere, m.belly);
  ['L', 'R'].forEach(s => { mesh(part('hip' + s), GEO.sphere, m.body); mesh(part('foot' + s), GEO.sphere, m.paw); });

  // head
  const headNode = part('head');
  const skull = new THREE.Group(); skull.scale.setScalar(kitten ? 1.18 : 1); headNode.add(skull);
  mesh(skull, GEO.sphere, m.head, [0, 0, 0], [.3, .26, .27]);
  [-1, 1].forEach(s => mesh(skull, GEO.sphere, m.cheek, [s * .12, -.08, .12], [.14, .11, .13]));
  [-1, 1].forEach(s => mesh(skull, GEO.sphere, m.muzzle, [s * .044, -.088, .222], [.068, .054, .06]));
  mesh(skull, GEO.sphere, m.muzzle, [0, -.135, .2], [.05, .035, .05]);
  mesh(skull, GEO.sphere, m.nose, [0, -.045, .272], [.033, .022, .02], false);
  skull.add(new THREE.LineSegments(GEO.whiskers, m.whisker));
  const eyes = [-1, 1].map(s => {
    const g = new THREE.Group(); g.position.set(s * .105, .03, .232); g.rotation.y = s * .36; skull.add(g);
    const openG = new THREE.Group(); g.add(openG);
    mesh(openG, GEO.sphere, m.eye, [0, 0, 0], [.062, .07, .03], false);
    const pupil = mesh(openG, GEO.sphere, SHARED.pupil, [0, 0, .02], [.024, .056, .016], false);
    mesh(openG, GEO.sphere, SHARED.glint, [.018, .026, .034], [.014, .014, .008], false);
    const arc = new THREE.Mesh(GEO.arc, dark ? SHARED.lightLine : SHARED.line); arc.position.z = .02; arc.visible = false; g.add(arc);
    return { openG, pupil, arc };
  });
  ['L', 'R'].forEach(s => {
    const k = part('ear' + s, skull);
    mesh(k, GEO.ear, m.ear, [0, 0, 0], [1, 1, .55]);
    mesh(k, GEO.earInner, m.inner, [0, .005, .028], [1, 1, .4], false);
  });

  // front legs (shoulder down), paw tip
  ['L', 'R'].forEach(s => {
    const o = part('front' + s);
    mesh(o, GEO.leg, m.leg);
    mesh(o, GEO.sphere, m.paw, [0, -.44, .015], [.072, .052, .088]);
  });

  // tail chain
  let parent = root;
  for (let i = 0; i < 6; i++) {
    const g = part('t' + i, parent);
    const r = 1 - i * .07;
    mesh(g, GEO.tail, p.siamese && i < 2 ? m.body : m.ring, [0, 0, 0], [r, 1, r]);
    parent = g;
  }

  // neck + accessories
  const neck = part('neck');
  if (accessory.bowtie) {
    [-1, 1].forEach(s => { const x = mesh(neck, GEO.bowtie, SHARED.red, [0, 0, .02]); x.scale.x = s; });
    mesh(neck, GEO.sphere, SHARED.red, [0, 0, .03], [.03, .03, .03]);
  }
  if (accessory.collar) {
    const t = mesh(neck, GEO.collar, SHARED.gold, [0, 0, -.08]); t.rotation.x = Math.PI / 2;
    mesh(neck, GEO.sphere, SHARED.gold, [0, -.04, .07], [.035, .035, .035]);
  }
  if (accessory.shield) { const k = mesh(neck, GEO.shield, SHARED.shield, [0, -.17, .02]); k.rotation.x = -.25; }

  // state machine: sleeping | working | thinking | done
  const NODES = Object.keys(POSE.sit);
  const current = {};
  NODES.forEach(n => { current[n] = POSE.curl[n].slice(); });
  const face = { ...FACE0, open:0 };
  let state = 'sleeping', last = 'sleeping', t = Math.random() * 10, doneT = -1, blinkT = 2 + Math.random() * 3, blink = 0;

  function setState(next) {
    if (next === 'queued') next = 'sleeping';
    if (next === last) return; // 'done' arrives every frame; the stretch only plays once
    last = state = next;
    if (next === 'done') doneT = t;
  }
  const targetPose = () => state === 'sleeping' ? POSE.curl : POSE.sit;
  function targetFace() {
    if (state === 'sleeping') return { ...FACE0, open:0 };
    if (state === 'done') return { ...FACE0, open:0, happy:1 };
    if (state === 'thinking') return { ...FACE0, lookY:.6, lookX:.3 };
    return FACE0;
  }
  function apply(n, arr, ex) {
    const g = node[n];
    g.position.set(arr[0], arr[1] + (ex?.py || 0), arr[2]);
    g.rotation.set(arr[3] + (ex?.rx || 0), arr[4] + (ex?.ry || 0), arr[5] + (ex?.rz || 0));
    g.scale.set(arr[6] * (ex?.s || 1), arr[7] * (ex?.sy || ex?.s || 1), arr[8] * (ex?.s || 1));
  }

  function update(dt) {
    t += dt;
    if (state === 'done' && doneT >= 0 && t - doneT > 1.7) { state = 'sleeping'; doneT = -1; }
    const k = 1 - Math.exp(-dt * 8);
    const tp = targetPose();
    NODES.forEach(n => { const a = current[n], b = tp[n]; for (let i = 0; i < 9; i++) a[i] += (b[i] - a[i]) * k; });
    const tf = targetFace();
    Object.keys(face).forEach(n => { face[n] += (tf[n] - face[n]) * Math.min(1, k * 1.6); });

    const asleep = state === 'sleeping';
    const ex = {};
    if (asleep) {
      const b = Math.sin(t * 1.7);
      ex.body = { s:1 + b * .03 }; ex.head = { py:b * .006 }; ex.chest = { s:1 + b * .03 };
    }
    if (state === 'working') { // typing
      ex.frontL = { rx:Math.sin(t * 11) * .16 }; ex.frontR = { rx:Math.sin(t * 11 + Math.PI) * .16 };
      ex.head = { rx:Math.sin(t * 2.3) * .03 };
    }
    if (!asleep) { ex.t4 = { rz:Math.sin(t * 3.1) * .3 }; ex.t5 = { rz:Math.sin(t * 3.1 - .6) * .45 }; }
    if (state === 'done' && doneT >= 0) { // happy stretch
      const tb = t - doneT, dur = 1.6;
      const e = Math.sin(Math.min(1, tb / dur) * Math.PI);
      ex.frontL = { rx:-1.4 * e, rz:.5 * e }; ex.frontR = { rx:-1.4 * e, rz:-.5 * e };
      ex.root = { py:Math.abs(Math.sin(tb * 6)) * .1 * (1 - tb / dur) };
      ex.body = { sy:1 + .12 * e }; ex.head = { rx:-.25 * e };
    }
    NODES.forEach(n => apply(n, current[n], ex[n]));

    // blinking
    if (!asleep && face.open > .8) {
      blinkT -= dt;
      if (blinkT < 0) { blink = .14; blinkT = 2 + Math.random() * 4; }
    }
    blink = Math.max(0, blink - dt);
    const open = face.open * (blink > 0 ? .08 : 1);
    eyes.forEach(o => {
      o.openG.visible = open > .22;
      o.openG.scale.set(1, Math.max(.05, open), 1);
      o.arc.visible = open <= .22;
      o.arc.rotation.z = face.happy > .5 ? 0 : Math.PI;
      o.arc.position.y = face.happy > .5 ? -.02 : .01;
      o.pupil.position.x = face.lookX * .022;
      o.pupil.position.y = face.lookY * .02;
    });
  }

  update(0);
  return { group, setState, update, get state() { return state; }, pattern };
}

/* ---------- room → pattern mapping ---------- */
const ROOM_PATTERN = {
  'ceo':'tuxedo', 'design':'ginger', 'writing':'tabby', 'code':'siamese', 'workshop':'black',
  'mail':'gray-white', 'social':'gray-tabby', 'data':'black', 'research':'siamese', 'daily-wrap':'gray-white',
  'dev':'siamese', 'build':'black', 'qa':'ginger', 'test-lab':'gray-tabby',
  'retina':'ginger', 'azure-devops':'siamese', 'codebase':'black', 'dashboard':'gray-tabby', 'new-feature':'tabby', 'code-coverage':'gray-white',
};
const AGENT_PATTERN = { 'guard':'tuxedo', 'cleaner':'ginger' };
export function agentPattern(agentId, roomId) { return AGENT_PATTERN[agentId] || ROOM_PATTERN[roomId] || 'tabby'; }
export function agentAccessory(agentId, roomId) {
  if (agentId === 'ceo') return { bowtie:true };
  if (agentId === 'guard') return { shield:true };
  if (roomId === 'workshop') return { collar:true };
  return {};
}
