// The viewer's Sun mode: the mesh lit as the sun would light it at a date and time, from the server's bake of which
// parts of the sky each point of its surface sees (backend/sunbake.py has the file's layout and what it leaves out),
// where the mesh is, and which way it faces (heading.py). index.html loads this when the mode is first chosen and
// gives it what it needs of the page (init()); everything else about the mode is here.
//
// The bake's points go into a grid of cells over the mesh (GRID along its longest side: each cell the point nearest
// it, a few cells out from the surface), which the mesh's own surface looks itself up in, whichever copy or tiles of
// it are drawn, as Coverage does. A cell names a point; a small texture has each point's light now (how much of the
// sun's disc gets to it, and how much of the open sky), written again whenever the time moves. The surface looks a
// cell's width off itself, on the side it faces, so that the two sides of a flake find their own points.
// The rock is drawn plain by default, lit only by this: its photos' own sun and shadows are in its texture, and
// would be lit twice. "Photo" shows the texture under the same light anyway.

export const VERSION = 1;
const GRID = 128, GROW = 3, VALUE_W = 512;
const RAD = Math.PI / 180;

// Where the sun is from a place at a time (ms): its compass bearing and height above the horizon, in degrees.
// The same short formulas as sunbake.sun_at(), good to about a tenth of a degree.
export function sunAt(lat, lng, ms) {
  const day = ms / 86400000 + 2440587.5 - 2451545;
  const mean = ((357.5291 + 0.98560028 * day) % 360) * RAD;
  const centre = 1.9148 * Math.sin(mean) + 0.02 * Math.sin(2 * mean) + 0.0003 * Math.sin(3 * mean);
  const along = ((mean / RAD + centre + 180 + 102.9372) % 360) * RAD, tilt = 23.4397 * RAD;
  const dec = Math.asin(Math.sin(along) * Math.sin(tilt));
  const ra = Math.atan2(Math.sin(along) * Math.cos(tilt), Math.cos(along));
  const hour = (((280.16 + 360.9856235 * day) % 360) + lng) * RAD - ra, la = lat * RAD;
  const up = Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(hour));
  const bearing = Math.atan2(Math.sin(hour), Math.cos(hour) * Math.sin(la) - Math.tan(dec) * Math.cos(la)) + Math.PI;
  return { bearing: ((bearing / RAD) % 360 + 360) % 360, height: up / RAD };
}

// sun.bin, unzipped: its header and arrays (sunbake.py)
export function parseBake(buf) {
  const bytes = new Uint8Array(buf), magic = 'BMSUN1\n';
  if (new TextDecoder().decode(bytes.subarray(0, magic.length)) !== magic) throw new Error('not a sun bake');
  let end = magic.length;
  while (end < bytes.length && bytes[end] !== 10) end++;
  const head = JSON.parse(new TextDecoder().decode(bytes.subarray(magic.length, end)));
  const out = { head, count: head.count }, width = { u2: 2, i1: 1, u1: 1 };
  let at = end + 1;
  for (const [name, type, length] of head.arrays) {
    const size = length * width[type];
    const part = buf.slice(at, at + size);          // a copy: a u2 array has to start on an even byte
    out[name] = type === 'u2' ? new Uint16Array(part) : type === 'i1' ? new Int8Array(part) : new Uint8Array(part);
    at += size;
  }
  out.rowBytes = Math.ceil(head.count / 8);
  if (out.lit.length !== head.az.length * head.alt.length * out.rowBytes) throw new Error('a sun bake cut short');
  return out;
}

// The grid of cells naming points: {data (RGBA: a point's number in three bytes, and 255 for a cell that names one), dims, lo, span, cell}
export function indexGrid(bake) {
  const { lo, size } = bake.head, n = bake.count, P = bake.positions;
  const cell = Math.max(...size) / (GRID - 2 * GROW - 1);
  const dims = size.map(s => Math.min(GRID, Math.ceil(s / cell) + 2 * GROW + 1));
  const [nx, ny, nz] = dims, cells = nx * ny * nz;
  const at = new Int32Array(cells).fill(-1);
  for (let i = 0; i < n; i++) {
    const x = Math.floor(P[3 * i] / 65535 * size[0] / cell) + GROW, y = Math.floor(P[3 * i + 1] / 65535 * size[1] / cell) + GROW,
      z = Math.floor(P[3 * i + 2] / 65535 * size[2] / cell) + GROW;
    at[x + nx * (y + ny * z)] = i;
  }
  // outwards from the surface: an empty cell takes a neighbour's point, the six beside it first
  let edge = [];
  for (let c = 0; c < cells; c++) if (at[c] >= 0) edge.push(c);
  const steps = [1, -1, nx, -nx, nx * ny, -nx * ny];
  for (let g = 0; g < GROW; g++) {
    const next = [];
    for (const c of edge) {
      const x = c % nx, y = Math.floor(c / nx) % ny, z = Math.floor(c / (nx * ny));
      const ok = [x + 1 < nx, x > 0, y + 1 < ny, y > 0, z + 1 < nz, z > 0];
      for (let s = 0; s < 6; s++) {
        const d = c + steps[s];
        if (ok[s] && at[d] < 0) { at[d] = at[c]; next.push(d); }
      }
    }
    edge = next;
  }
  const data = new Uint8Array(4 * cells);
  for (let c = 0; c < cells; c++) {
    const i = at[c];
    if (i >= 0) { data[4 * c] = i & 255; data[4 * c + 1] = (i >> 8) & 255; data[4 * c + 2] = (i >> 16) & 255; data[4 * c + 3] = 255; }
  }
  return { data, dims, cell, lo: lo.map(v => v - GROW * cell), span: dims.map(d => d * cell) };
}

// How much of the sun gets to each point with it at a bearing (in the mesh's own frame) and height, 0-255 into
// out[2 * i]: between the four directions of the grid around it, and over the bearings the mesh's facing may be off
// by (sd, degrees: a bell of bearings out to two of them either way, no further apart than the grid's own). Nothing with the sun down.
export function sunlight(bake, bearing, height, sd, out) {
  const { az, alt } = bake.head, AZ = az.length, ALT = alt.length, n = bake.count, lit = bake.lit, rb = bake.rowBytes;
  const sum = new Float32Array(n);
  if (height > 0) {
    const h = Math.min(Math.max(height / (90 / ALT) - 0.5, 0), ALT - 1), j0 = Math.min(Math.floor(h), ALT - 2), fh = h - j0;
    const rows = new Map();       // a direction's row of bits, and how much it counts
    const each = sd > 0.5 ? Math.min(Math.max(Math.ceil(2 * sd / (360 / AZ)), 2), 20) : 0;        // bearings either side
    const turns = each ? Array.from({ length: 2 * each + 1 }, (_, i) => { const t = 2 * (i - each) / each; return [t * sd, Math.exp(-t * t / 2)]; }) : [[0, 1]];
    const all = turns.reduce((s, t) => s + t[1], 0);
    for (const [turn, w] of turns) {
      const a = (((bearing + turn) % 360 + 360) % 360) / (360 / AZ), k0 = Math.floor(a) % AZ, fa = a - Math.floor(a);
      for (const [j, wj] of [[j0, 1 - fh], [j0 + 1, fh]]) for (const [k, wk] of [[k0, 1 - fa], [(k0 + 1) % AZ, fa]])
        if (wj * wk > 0) rows.set(j * AZ + k, (rows.get(j * AZ + k) || 0) + w / all * wj * wk);
    }
    for (const [row, w] of rows) {
      const base = row * rb;
      for (let i = 0; i < n; i++) if (lit[base + (i >> 3)] & (1 << (i & 7))) sum[i] += w;
    }
  }
  for (let i = 0; i < n; i++) out[2 * i] = Math.round(255 * Math.min(sum[i], 1));
  return out;
}

// A time zone for a place when only its longitude is known: the visitor's own if the place's clock would be within an
// hour and a half of theirs, else a plain offset from UTC by its longitude, said to be so.
export function zoneFor(lng, ms) {
  const mine = -new Date(ms).getTimezoneOffset() / 60, there = Math.round(lng / 15);
  if (Math.abs(mine - lng / 15) <= 1.5) {
    const name = new Intl.DateTimeFormat(undefined, { timeZoneName: 'short' }).formatToParts(new Date(ms)).find(p => p.type === 'timeZoneName')?.value || '';
    return { hours: mine, name, own: true };
  }
  return { hours: there, name: `UTC${there < 0 ? '−' : '+'}${Math.abs(there)}, by its longitude`, own: false };
}

const pad = v => String(v).padStart(2, '0');
const clock = minutes => { const h = Math.floor(minutes / 60) % 24, m = Math.round(minutes) % 60; return `${(h + 11) % 12 + 1}:${pad(m)} ${h < 12 ? 'AM' : 'PM'}`; };

// The page's side of it. page: {THREE, scene, el (the row to fill), token(), woke(), seeThrough(material, plain, also, key), plainBacks(o),
// meshNode(), current(), mesh() (the record of the mesh in view, or null), refresh() (applyWire), esc()}.
export function init(page) {
  const { THREE } = page;
  let sun = null;       // {id, state: 'loading' | 'baking' | 'ready' | 'none' | 'error', why, bake, grid, index, value, values, info}
  let photo = false, playing = null, said = '';
  const now = new Date();
  const set = { date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`, minutes: now.getHours() * 60 + now.getMinutes(), facing: null };
  const uniforms = { sunIndex: { value: null }, sunValue: { value: null }, sunLo: { value: new THREE.Vector3() }, sunSpan: { value: new THREE.Vector3(1, 1, 1) },
    sunDims: { value: new THREE.Vector3(1, 1, 1) }, sunCell: { value: 1 }, sunFromWorld: { value: new THREE.Matrix4() }, sunDir: { value: new THREE.Vector3(0, 1, 0) },
    sunPower: { value: 1 }, sunSky: { value: 1 }, sunPhoto: { value: 0 } };

  const patch = plain => sh => {
    Object.assign(sh.uniforms, uniforms);
    sh.vertexShader = 'varying vec3 vSunAt; uniform mat4 sunFromWorld;\n' + sh.vertexShader.replace('#include <project_vertex>',
      '#include <project_vertex>\n  vSunAt = (sunFromWorld * modelMatrix * vec4(transformed, 1.0)).xyz;');
    sh.fragmentShader = `precision highp sampler3D;
varying vec3 vSunAt; uniform sampler3D sunIndex; uniform sampler2D sunValue; uniform vec3 sunLo; uniform vec3 sunSpan; uniform vec3 sunDims;
uniform float sunCell; uniform vec3 sunDir; uniform float sunPower; uniform float sunSky; uniform float sunPhoto;
` + sh.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
  if (${plain ? 'gl_FrontFacing' : 'true'}) {
    // which way the surface faces, in the mesh's own frame, from how its place changes across the screen
    vec3 facing = normalize(cross(dFdx(vSunAt), dFdy(vSunAt)));
    if (!gl_FrontFacing) facing = -facing;
    vec3 g = (vSunAt + facing * sunCell - sunLo) / sunSpan * sunDims - 0.5;
    ivec3 dims = ivec3(sunDims), g0 = ivec3(floor(g));
    vec3 f = g - floor(g);
    vec2 got = vec2(0.0); float had = 0.0;
    for (int c = 0; c < 8; c++) {
      ivec3 o = ivec3(c & 1, (c >> 1) & 1, c >> 2);
      vec4 cell = texelFetch(sunIndex, clamp(g0 + o, ivec3(0), dims - 1), 0);
      if (cell.a < 0.5) continue;
      int point = int(cell.r * 255.0 + 0.5) + 256 * int(cell.g * 255.0 + 0.5) + 65536 * int(cell.b * 255.0 + 0.5);
      vec3 w3 = mix(1.0 - f, f, vec3(o));
      float w = w3.x * w3.y * w3.z + 1e-4;
      got += w * texelFetch(sunValue, ivec2(point % ${VALUE_W}, point / ${VALUE_W}), 0).rg; had += w;
    }
    vec2 light = had > 0.0 ? got / had : vec2(0.0, 0.5);
    float direct = light.r * max(dot(facing, sunDir), 0.0);
    // the sun's warm light, the sky's cooler one (and a little from all round, so that shade keeps its shape), and
    // some thrown back up by the ground. Shade is a third as dark as a camera would have it, to be read on a screen
    vec3 lit = vec3(1.0, 0.94, 0.84) * (1.6 * sunPower * direct) + vec3(0.66, 0.76, 0.9) * (sunSky * (0.8 * light.g + 0.14))
      + vec3(0.55, 0.48, 0.4) * (0.24 * sunSky * (0.5 - 0.5 * facing.y));
    vec3 rock = mix(vec3(0.37, 0.35, 0.325), diffuseColor.rgb * 0.62, sunPhoto);
    diffuseColor.rgb = rock * lit;
  }`);
  };

  function material(o) {
    const surface = o.userData.surface || o.material, plain = page.plainBacks(o);
    let m = o.userData.sunMat;
    if (!m || m.userData.plain !== plain) {
      m?.dispose();
      m = o.userData.sunMat = new THREE.MeshBasicMaterial({ color: 0xffffff, map: surface.map || null, vertexColors: !!surface.vertexColors });
      m.userData.plain = plain;
      page.seeThrough(m, plain, patch(plain), 'sun');
    }
    if (m.map !== (surface.map || null)) { const had = !!m.map; m.map = surface.map || null; if (had !== !!m.map) m.needsUpdate = true; }
    for (const k of ['side', 'stencilWrite', 'stencilRef', 'stencilFunc', 'stencilZPass']) m[k] = surface[k];
    return m;
  }

  // The sun's path across the sky on the date set, and where it is on it: round the mesh, in its own frame (so drawn
  // again for a new date or facing, and moved with the mesh each frame)
  let marks = null;
  function mark() {
    if (sun?.state !== 'ready') return;
    if (!marks) {
      const group = new THREE.Group();
      const arc = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xf2b705, transparent: true, opacity: 0.8 }));
      const dot = new THREE.Mesh(new THREE.SphereGeometry(1, 20, 12), new THREE.MeshBasicMaterial({ color: 0xffc928 }));
      group.add(arc, dot); group.matrixAutoUpdate = false; arc.frustumCulled = false;
      page.scene.add(group);
      marks = { group, arc, dot };
    }
    const { lo, size } = sun.bake.head, at = place() || { lat: 37, lng: -118 }, { ms } = when();
    const far = 0.62 * Math.hypot(...size), middle = lo.map((v, i) => v + size[i] / 2);
    const toward = s => { const b = (s.bearing - facing()) * RAD, h = s.height * RAD; return [middle[0] + far * Math.cos(h) * Math.sin(b), middle[1] + far * Math.sin(h), middle[2] - far * Math.cos(h) * Math.cos(b)]; };
    const start = ms - set.minutes * 60000, points = [];
    let last = null;
    for (let m = 0; m <= 1440; m += 10) {
      const s = sunAt(at.lat, at.lng, start + m * 60000), p = s.height > 0 ? toward(s) : null;
      if (p && last) points.push(...last, ...p);
      last = p;
    }
    marks.arc.geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
    marks.dot.visible = sun.now.height > 0;
    marks.dot.position.fromArray(toward(sun.now)); marks.dot.scale.setScalar(0.035 * far);
  }

  function drop() {
    stop();
    if (marks) marks.group.visible = false;
    sun?.index?.dispose(); sun?.value?.dispose();
    if (sun?.index && uniforms.sunIndex.value === sun.index) uniforms.sunIndex.value = uniforms.sunValue.value = null;
    sun = null;
  }

  async function load(id) {
    const mine = sun = { id, state: 'loading' };
    const auth = () => (page.token() ? { headers: { Authorization: 'Bearer ' + page.token() } } : {});
    try {
      for (;;) {
        const res = await fetch(`/api/meshes/${id}/sun`, auth());
        if (!res.ok) throw new Error(`the server answered ${res.status}`);
        const info = await res.json();
        if (sun !== mine) return;
        mine.info = info;
        if (info.state === 'ready') break;
        if (info.state !== 'baking') { mine.state = info.state === 'failed' ? 'error' : 'none'; mine.why = info.why; return void page.refresh(); }
        mine.state = 'baking'; mine.progress = info.progress;
        panel();
        await new Promise(r => setTimeout(r, 1500));
        if (sun !== mine) return;
      }
      const bin = await fetch(mine.info.url, auth());
      if (!bin.ok) throw new Error(`the server answered ${bin.status}`);
      // kept gzipped: the server may send it as it is, or already unzipped by the way (Content-Encoding)
      let buf = await bin.arrayBuffer();
      const first = new Uint8Array(buf, 0, 2);
      if (first[0] === 0x1f && first[1] === 0x8b) buf = await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      const bake = parseBake(buf), grid = indexGrid(bake);
      if (sun !== mine) return;
      const index = new THREE.Data3DTexture(grid.data, ...grid.dims);
      Object.assign(index, { format: THREE.RGBAFormat, type: THREE.UnsignedByteType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, unpackAlignment: 1, needsUpdate: true });
      const rows = Math.ceil(bake.count / VALUE_W), values = new Uint8Array(2 * VALUE_W * rows);
      for (let i = 0; i < bake.count; i++) values[2 * i + 1] = bake.sky[i];
      const value = new THREE.DataTexture(values, VALUE_W, rows, THREE.RGFormat, THREE.UnsignedByteType);
      Object.assign(value, { minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, unpackAlignment: 1, needsUpdate: true });
      Object.assign(mine, { state: 'ready', bake, grid, index, value, values });
      uniforms.sunIndex.value = index; uniforms.sunValue.value = value;
      uniforms.sunLo.value.fromArray(grid.lo); uniforms.sunSpan.value.fromArray(grid.span); uniforms.sunDims.value.fromArray(grid.dims); uniforms.sunCell.value = grid.cell;
      if (set.facing == null && mine.info.heading) set.facing = mine.info.heading.deg;
      relight();
    } catch (e) {
      if (sun !== mine) return;
      mine.state = 'error'; mine.why = e.message;
    }
    page.refresh();
  }

  // Whether the mode's on for this mesh and ready to draw: loading its bake if it isn't yet
  function want(on) {
    const rec = on ? page.mesh() : null, id = rec?.id || null;
    if (sun && sun.id !== id) drop();
    if (id && !sun) load(id);
    panel();
    if (marks) marks.group.visible = sun?.state === 'ready';
    return sun?.state === 'ready';
  }

  const place = () => { const i = sun?.info; return i?.lat != null && i?.lng != null ? { lat: i.lat, lng: i.lng } : null; };
  const facing = () => set.facing ?? sun?.info?.heading?.deg ?? 0;
  function when() {       // the time set, as ms, at the place (or at the visitor's own, with no place known)
    const [y, m, d] = set.date.split('-').map(Number), at = place();
    const noonUtc = Date.UTC(y, m - 1, d, 12);
    const zone = at ? zoneFor(at.lng, noonUtc) : { hours: -new Date(noonUtc).getTimezoneOffset() / 60, name: '', own: true };
    return { ms: Date.UTC(y, m - 1, d) + (set.minutes - zone.hours * 60) * 60000, zone };
  }
  function relight() {
    if (sun?.state !== 'ready') return;
    const at = place() || { lat: 37, lng: -118 }, { ms } = when(), s = sunAt(at.lat, at.lng, ms);
    const turned = (s.bearing - facing()) * RAD, up = s.height * RAD;
    uniforms.sunDir.value.set(Math.cos(up) * Math.sin(turned), Math.sin(up), -Math.cos(up) * Math.cos(turned));
    // its light fades through the last degrees above the horizon, and the sky's through twilight
    uniforms.sunPower.value = Math.min(Math.max((s.height + 0.5) / 8, 0), 1);
    uniforms.sunSky.value = Math.min(Math.max((s.height + 8) / 14, 0.06), 1);
    const known = set.facing === (sun.info.heading?.deg ?? null);
    sunlight(sun.bake, s.bearing - facing(), s.height, known ? sun.info.heading?.sd_deg ?? 0 : 0, sun.values);
    sun.value.needsUpdate = true;
    sun.now = s;
    mark();
    page.woke();
  }

  // Each frame the mode's drawn by: the mesh's own coordinates from the view's (it sways, and is fitted to others)
  function update() {
    if (sun?.state !== 'ready') return;
    const node = page.meshNode();
    if (!node) return;
    node.updateWorldMatrix(true, false);
    uniforms.sunFromWorld.value.copy(node.matrixWorld).invert();
    uniforms.sunPhoto.value = photo ? 1 : 0;
    if (marks) { marks.group.matrix.copy(node.matrixWorld); marks.group.matrixWorldNeedsUpdate = true; }
  }

  function stop() { if (playing) { clearInterval(playing); playing = null; } }
  function play() {
    if (playing) return stop();
    playing = setInterval(() => {
      if (sun?.state !== 'ready') return stop();
      set.minutes = (set.minutes + 5) % 1440;
      relight(); panel();
    }, 80);
  }

  // The row over the viewer: the date, the time, play, plain rock or its photos, and which way it's taken to face
  function panel() {
    const el = page.el, on = !!sun;
    let html = '';
    if (on && sun.state === 'loading') html = '<span class="sum">Sun: asking the server…</span>';
    else if (on && sun.state === 'baking') html = `<span class="sum">Sun: working out what each part of it sees of the sky${sun.progress != null ? ` (${Math.round(100 * sun.progress)}%)`
      : sun.info?.ahead ? ` (${sun.info.ahead} ahead of it)` : ''}… about a minute, once for each mesh.</span>`;
    else if (on && sun.state === 'none') html = `<span class="sum">Sun: ${page.esc(sun.why || "this mesh hasn't what it takes")}.</span>`;
    else if (on && sun.state === 'error') html = `<span class="sum">Sun: couldn't be had (${page.esc(sun.why || '')}).</span>`;
    else if (on) {
      const { zone } = when(), s = sun.now, h = sun.info.heading, at = place();
      const where = s ? (s.height > 0 ? `sun ${Math.round(s.height)}° up, to the ${compass(s.bearing)}` : 'sun down') : '';
      const from = h && page.esc((h.detail || h.source).replace(/\s*\(to about [^)]*\)/, ''));       // (the skyline's own word on how good it is)
      const sure = h ? (set.facing === h.deg ? `facing ${Math.round(h.deg)}°${h.sd_deg != null ? `, give or take ${Math.round(h.sd_deg)}°` : ''}, from ${from}`
        : `facing ${Math.round(facing())}°, set here (${Math.round(h.deg)}° from ${from})`)
        : `which way it faces isn't known: ${Math.round(facing())}° set here, so these are not its real hours`;
      html = `<span><input type="date" id="sun-date" value="${set.date}" aria-label="Date"></span>
        <span class="grow"><input type="range" id="sun-time" min="0" max="1435" step="5" value="${set.minutes}" aria-label="Time of day"></span>
        <span><b id="sun-clock">${clock(set.minutes)}</b> <span class="sum">${page.esc(zone.name)}</span></span>
        <button class="sm sec" data-sun="play" aria-pressed="${!!playing}" title="Run through the day">${playing ? 'Pause' : 'Play'}</button>
        <span class="seg"><button data-sun="rock" class="${photo ? '' : 'on'}" title="The rock plain, lit only by this sun and sky">Rock</button><button data-sun="photo" class="${photo ? 'on' : ''}" title="Its photos' colours under this light: their own sun and shadows are still in them">Photo</button></span>
        <span class="sum" id="sun-where">${where}</span>
        <span title="Which way the mesh faces decides when the sun reaches each side of it. Drag to try others."><label class="sum" for="sun-facing">Facing</label> <input type="range" id="sun-facing" min="0" max="359" step="1" value="${Math.round(facing())}">${h && set.facing !== h.deg ? ' <button class="sm sec" data-sun="reset">Reset</button>' : ''}</span>
        <span class="sum wide">${sure}${at ? '' : '; where it is isn\'t known either, so the sun is as at 37° north'}. The yellow line is the sun's path that day. Trees, other rocks and far hills aren't counted.</span>`;
    }
    const key = on ? sun.state : '';
    if (el.hidden !== !on) el.hidden = !on;
    if (key === 'ready' && said === 'ready' && el.querySelector('#sun-time')) {      // only what changed, so a slider being dragged isn't replaced
      el.querySelector('#sun-clock').textContent = clock(set.minutes);
      if (document.activeElement?.id !== 'sun-time') el.querySelector('#sun-time').value = set.minutes;
      const s = sun.now;
      el.querySelector('#sun-where').textContent = s ? (s.height > 0 ? `sun ${Math.round(s.height)}° up, to the ${compass(s.bearing)}` : 'sun down') : '';
      const p = el.querySelector('[data-sun=play]'); p.textContent = playing ? 'Pause' : 'Play'; p.setAttribute('aria-pressed', !!playing);
      return;
    }
    said = key;
    el.innerHTML = html;
  }
  const compass = b => ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'][Math.round(b / 45) % 8];
  const redraw = () => { said = ''; panel(); };

  page.el.addEventListener('input', e => {
    if (e.target.id === 'sun-time') { set.minutes = +e.target.value; relight(); panel(); }
    else if (e.target.id === 'sun-date' && e.target.value) { set.date = e.target.value; relight(); redraw(); }
    else if (e.target.id === 'sun-facing') { set.facing = +e.target.value; relight(); panel(); }      // its words follow once it's let go
  });
  page.el.addEventListener('change', e => { if (e.target.id === 'sun-facing') redraw(); });
  page.el.addEventListener('click', e => {
    const what = e.target.closest('[data-sun]')?.dataset.sun;
    if (what === 'play') { play(); panel(); }
    else if (what === 'rock' || what === 'photo') { photo = what === 'photo'; redraw(); page.woke(); }
    else if (what === 'reset') { set.facing = sun?.info?.heading?.deg ?? null; relight(); redraw(); }
  });

  return { want, material, update, drop, state: () => sun?.state || null, set: more => { Object.assign(set, more); relight(); redraw(); } };
}
