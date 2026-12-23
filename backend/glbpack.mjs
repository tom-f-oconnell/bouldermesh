// Packs a reconstruction's GLB for the viewer to download (glbpack.py says what for, and runs this with node or deno):
//
//     glbpack.mjs <source.glb> <out dir> <preview faces> <make a preview from faces> [<middle faces> <make a middle from faces>]
//         [--hidden=<file>]        (a byte for each of the source's faces, 1 for one cleanup hides: simplified, none crosses the cut)
//         [--keep=<copy>,...]      (those that are as they'd be made now, which aren't made again)
//         [--check=<copy>:<file>]  (one that may be: not made if its seams are as closed as they'd be now, and printed as "whole")
//         [--holds=<file>]         (JSON {holds: [[x, y, z, reach]], error}: simplified copies keep the surface within reach of each
//                                   hold to within error, both in the mesh's units, however far the rest goes: keepHolds())
//
// writes into <out dir>
//   full.glb             the same meshes, primitives and faces, compressed with meshoptimizer (EXT_meshopt_compression):
//                        positions as floats with fewer bits (its exponential filter), so in the same coordinates,
//                        texture coordinates as 16-bit integers, faces in the order that compresses best (and each
//                        may start at another of its corners, which keeps the way it faces)
//   full.faces.bin       for each of its faces, in order, the source's face it is (a uint32 index over all primitives)
//   preview.glb          if <preview faces> isn't 0 and the source has at least <make a preview from> faces: simplified to
//                        about <preview faces>,
//   preview.faces.bin    and for each of its faces a source face it shares a corner with, so in the same piece
//   middle.glb           likewise, if <middle faces> isn't 0 and the source has at least <make a middle from> faces: for
//   middle.faces.bin     phones, which get it in place of every face (a sixth of Spots of Time's 3.1M)
// (simplified copies of several primitives are made of them all together, so they don't part where they meet: simpler())
// (a simplified copy's record has "error": the most any of its primitives was moved, as a share of that one's size)
// and prints what it made as JSON. It decodes what it wrote and checks it against the source before it says so.
import fs from 'node:fs';
import { MeshoptEncoder as E } from './vendor/meshoptimizer/meshopt_encoder.mjs';
import { MeshoptSimplifier as S } from './vendor/meshoptimizer/meshopt_simplifier.mjs';
import { MeshoptDecoder as D } from './vendor/meshoptimizer/meshopt_decoder.mjs';

const POSITION_BITS = 16, NORMAL_BITS = 12;
const GRID_SHARE = 1 / 8;        // of the median edge: a mesh of several primitives whose positions would be rounded to more than this
                                 // has them all rounded to this alike, so that its seams don't open (gridOf())
const PREVIEW_ERROR = 0.01;      // the most a preview may differ from the source, as a share of its size
const MIDDLE_ERROR = 0.002;      // and the middle copy, which is looked at as closely as every face
const HOLDS_SHARE = 0.5;        // the most of a simplified copy's faces that holds' surroundings may keep, before they're simplified further
const GLB = 0x46546c67, JSON_CHUNK = 0x4e4f534a, BIN_CHUNK = 0x004e4942;
// whose a copy is, in its asset (glbpack.py's COPYRIGHT, the same words)
const COPYRIGHT = 'BoulderMesh (https://boulderme.sh) and the photographers whose photos it was made from. Not licensed for copying or redistribution without permission.';
const TYPES = { 5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array, 5121: Uint8Array };
const WIDTH = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
const UNSUPPORTED = ['KHR_draco_mesh_compression', 'EXT_meshopt_compression', 'KHR_meshopt_compression', 'KHR_mesh_quantization',
  'EXT_mesh_gpu_instancing'];

function readGlb(buf) {
  if (buf.readUInt32LE(0) !== GLB || buf.readUInt32LE(16) !== JSON_CHUNK) throw new Error('not a GLB file');
  const n = buf.readUInt32LE(12), at = 20 + n, { text, inline } = withoutBuffers(buf.subarray(20, at));
  const json = JSON.parse(text);
  const bin = at + 8 <= buf.length && buf.readUInt32LE(at + 4) === BIN_CHUNK ? buf.subarray(at + 8, at + 8 + buf.readUInt32LE(at)) : null;
  return { json, bin, inline };
}

// A GLB's JSON as text, with the buffers in data URIs (as OpenMVS writes those of each texture but the first) taken out
// and decoded each on its own, in inline by the INLINE uri that takes its place: all together they can be longer than a
// string can be (512 MB), as a capture's 25.7M faces were in 866 MB of JSON
const INLINE = 'bm-inline:';
function withoutBuffers(chunk) {
  const parts = [], inline = [], start = Buffer.from('"data:application/');
  let from = 0;
  for (let i = chunk.indexOf(start); i >= 0; i = chunk.indexOf(start, from)) {
    const end = chunk.indexOf(0x22, i + 1), comma = chunk.indexOf(0x2c, i);
    if (end < 0) throw new Error('a data URI in the GLB\'s JSON doesn\'t end');
    if (comma < 0 || comma > end || chunk.toString('latin1', comma - 7, comma) !== ';base64') { from = end + 1; continue; }
    parts.push(chunk.subarray(from, i), Buffer.from(`"${INLINE}${inline.length}"`));
    inline.push(Buffer.from(chunk.toString('latin1', comma + 1, end), 'base64'));
    from = end + 1;
  }
  parts.push(chunk.subarray(from));
  return { text: Buffer.concat(parts).toString('utf8'), inline };
}

// A buffer: the BIN chunk, or one in a data URI, as OpenMVS writes the second when it splits a texture in two
function buffer(src, b) {
  src.buffers ??= {};
  if (src.buffers[b]) return src.buffers[b];
  const uri = src.json.buffers[b].uri;
  if (uri === undefined && b === 0 && src.bin) return src.buffers[b] = src.bin;
  if (uri?.startsWith(INLINE)) return src.buffers[b] = src.inline[+uri.slice(INLINE.length)];
  const data = /^data:[^,]*;base64,(.*)$/s.exec(uri || '');
  if (!data) throw new Error('only geometry inside the GLB is supported');
  return src.buffers[b] = Buffer.from(data[1], 'base64');
}

function accessor(src, i) {
  const a = src.json.accessors[i], T = TYPES[a.componentType], width = WIDTH[a.type];
  if (!T || !width || a.sparse || a.bufferView === undefined) throw new Error('unusual accessors aren\'t supported');
  const v = src.json.bufferViews[a.bufferView], bytes = buffer(src, v.buffer || 0);
  if (v.byteStride && v.byteStride !== T.BYTES_PER_ELEMENT * width) throw new Error('interleaved geometry isn\'t supported');
  const start = bytes.byteOffset + (v.byteOffset || 0) + (a.byteOffset || 0), length = a.count * width;
  return { values: new T(bytes.buffer.slice(start, start + length * T.BYTES_PER_ELEMENT)), width, count: a.count, a };
}

// For each face of `after`, which of `before`'s it is: the same corners, in the same order, after `remap`. Reordering for
// the vertex cache moves whole faces without turning them.
function facesMoved(before, remap, after) {
  const n = after.length / 3, head = new Int32Array(remap.length).fill(-1), next = new Int32Array(n), from = new Uint32Array(n);
  const taken = new Uint8Array(n);
  for (let j = n - 1; j >= 0; j--) { next[j] = head[after[3 * j]]; head[after[3 * j]] = j; }
  for (let i = 0; i < n; i++) {
    const a = remap[before[3 * i]], b = remap[before[3 * i + 1]], c = remap[before[3 * i + 2]];
    let j = head[a];
    while (j >= 0 && (taken[j] || after[3 * j + 1] !== b || after[3 * j + 2] !== c)) j = next[j];
    if (j < 0) throw new Error(`face ${i} was lost in reordering`);
    taken[j] = 1; from[j] = i;
  }
  return from;
}

// A primitive's faces (in the source's vertex numbering, with `origin`: the source face each comes from), reordered to
// compress well, with only the vertices they use. Returns the new faces, the vertex each new one was, and their origins.
function reorder(faces, origin) {
  const order = faces.slice();
  const [remap, unique] = E.reorderMesh(order, true, false);
  const moved = facesMoved(faces, remap, order), origins = new Uint32Array(moved.length);
  for (let j = 0; j < moved.length; j++) origins[j] = origin[moved[j]];
  const was = new Uint32Array(unique);
  for (let v = 0; v < remap.length; v++) if (remap[v] !== 0xffffffff) was[remap[v]] = v;
  return { faces: order, was, origins };
}

function gather(values, width, was) {
  const out = new values.constructor(was.length * width);
  for (let i = 0; i < was.length; i++) for (let k = 0; k < width; k++) out[i * width + k] = values[was[i] * width + k];
  return out;
}

const decodeExp = (bytes, n) => {    // the floats the exponential filter's output stands for, as a decoder makes them
  const ints = new Int32Array(bytes.buffer, bytes.byteOffset, n), out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = (ints[i] << 8 >> 8) * 2 ** (ints[i] >> 24);
  return out;
};

class Writer {
  constructor() { this.parts = []; this.packed = 0; this.plain = 0; this.views = []; this.accessors = []; }
  view(raw, count, stride, mode, filter, target) {
    const data = E.encodeGltfBuffer(raw, count, stride, mode);
    const pad = -this.packed % 4 & 3;
    if (pad) this.parts.push(new Uint8Array(pad));
    this.packed += pad;
    this.plain += -this.plain % 4 & 3;
    const ext = { buffer: 0, byteOffset: this.packed, byteLength: data.length, byteStride: stride, count, mode };
    if (filter) ext.filter = filter;
    this.views.push({ buffer: 1, byteOffset: this.plain, byteLength: count * stride, ...(target === 34962 ? { byteStride: stride } : {}), target,
      extensions: { EXT_meshopt_compression: ext } });
    this.parts.push(data);
    this.packed += data.length; this.plain += count * stride;
    return this.views.length - 1;
  }
  accessor(view, componentType, count, type, extra = {}) {
    this.accessors.push({ bufferView: view, componentType, count, type, ...extra });
    return this.accessors.length - 1;
  }
}

function attribute(w, name, values, width, count, grid = 0, far = null) {
  if (!(values instanceof Float32Array)) throw new Error(`${name} isn't floats, which isn't supported`);
  if (name === 'POSITION' || name === 'NORMAL') {
    if (width !== 3) throw new Error(`${name} isn't 3D`);
    let bits = name === 'POSITION' ? POSITION_BITS : NORMAL_BITS;
    if (name === 'POSITION' && grid) {      // on the mesh's grid, with the bits to hold that exactly
      let most = 0;
      const was = values;     // far vertices (farOf()) kept as they are, off the grid
      values = values.map((x, i) => { if (isFar(far, was, i / 3 | 0)) return x; const r = Math.round(x / grid) * grid; most = Math.max(most, Math.abs(r)); return r; });
      bits = Math.min(24, Math.max(bits, Math.ceil(Math.log2(most / grid + 1)) + 1));
    }
    // a primitive with far vertices: an exponent for each vertex, as one for all its x (or y, or z) would be the far ones',
    // and round its near ones by units
    let anyFar = false;
    for (let v = 0; name === 'POSITION' && v < count && !anyFar; v++) anyFar = isFar(far, values, v);
    const raw = E.encodeFilterExp(values, count, 12, bits, anyFar ? 'SharedVector' : 'SharedComponent'), shown = decodeExp(raw, count * 3);
    const extra = {};
    if (name === 'POSITION') {
      if (grid && shown.some((x, i) => x !== values[i] && !isFar(far, values, i / 3 | 0))) throw new Error('positions changed in packing');
      extra.min = [Infinity, Infinity, Infinity]; extra.max = [-Infinity, -Infinity, -Infinity];
      for (let i = 0; i < shown.length; i++) { const k = i % 3; if (shown[i] < extra.min[k]) extra.min[k] = shown[i]; if (shown[i] > extra.max[k]) extra.max[k] = shown[i]; }
    }
    return { index: w.accessor(w.view(raw, count, 12, 'ATTRIBUTES', 'EXPONENTIAL', 34962), 5126, count, 'VEC3', extra), shown, kind: 'float' };
  }
  if (name.startsWith('TEXCOORD_') && width === 2 && values.every(x => x >= 0 && x <= 1)) {
    const q = new Uint16Array(values.length);
    for (let i = 0; i < values.length; i++) q[i] = Math.round(values[i] * 65535);
    return { index: w.accessor(w.view(new Uint8Array(q.buffer), count, 4, 'ATTRIBUTES', null, 34962), 5123, count, 'VEC2', { normalized: true }), shown: q, kind: 'unorm16' };
  }
  if (name === 'COLOR_0' && (width === 3 || width === 4)) {     // as RGBA, as a vertex attribute's stride must be a multiple of 4
    const q = new Uint16Array(count * 4);
    for (let i = 0; i < count; i++) for (let k = 0; k < 4; k++) q[i * 4 + k] = k < width ? Math.round(Math.min(1, Math.max(0, values[i * width + k])) * 65535) : 65535;
    return { index: w.accessor(w.view(new Uint8Array(q.buffer), count, 8, 'ATTRIBUTES', null, 34962), 5123, count, 'VEC4', { normalized: true }), shown: q, kind: 'unorm16' };
  }
  throw new Error(`the attribute ${name} isn't supported`);
}

// Border vertices within this share of the source's median edge of each other are the same place, split: OpenMVS splits
// vertices along texture seams, and the copies can be a hair apart (up to about a tenth of an edge)
const SEAM_SHARE = 0.15;
// A copy made before seams were closed as they are now (seamed()) has holes if its open edges are longer than this many
// times its source's, and is made again (--check)
const HOLES = 1.02;

// SEAM_SHARE of the median edge of some primitives' faces ([{P, faces}]), as a length
function seamGap(parts) {
  const total = parts.reduce((n, p) => n + p.faces.length / 3, 0), step = 3 * Math.max(1, Math.ceil(total / 100000)), L = [];
  for (const { P, faces } of parts) for (let f = 0; f < faces.length; f += step) {
    const a = 3 * faces[f], b = 3 * faces[f + 1];
    L.push(Math.hypot(P[a] - P[b], P[a + 1] - P[b + 1], P[a + 2] - P[b + 2]));
  }
  return L.length ? SEAM_SHARE * Float64Array.from(L).sort()[L.length >> 1] : 0;
}

// Vertices this many times as far from the middle of a mesh's as its median one: bad depths, thousands to millions of
// units out (Green Wall Boulder, Dec 8, 2026: 260,000 of its 952,717 faces, hidden by its cleanup as stray pieces). They
// are left off the grid (gridOf()), at their own rounding: on it, every vertex had to be rounded to 2 units, and every
// copy and its tiles failed their checks for days.
const FAR_TIMES = 100;

// Where a mesh's far vertices start (FAR_TIMES), from some primitives' positions ([{P}]): {c, r2}, the middle and the
// squared distance from it, or null if they're all in one place
function farOf(parts) {
  const n = parts.reduce((t, p) => t + p.P.length / 3, 0), step = Math.max(1, Math.ceil(n / 100000)), xyz = [[], [], []];
  for (const { P } of parts) for (let v = 0; v < P.length / 3; v += step) for (let k = 0; k < 3; k++) xyz[k].push(P[3 * v + k]);
  if (!xyz[0].length) return null;
  const median = a => Float64Array.from(a).sort()[a.length >> 1], c = xyz.map(median);
  const d = median(xyz[0].map((x, i) => Math.hypot(x - c[0], xyz[1][i] - c[1], xyz[2][i] - c[2])));
  return d > 0 ? { c, r2: (FAR_TIMES * d) ** 2 } : null;
}
const isFar = (far, P, v) => !!far && (P[3 * v] - far.c[0]) ** 2 + (P[3 * v + 1] - far.c[1]) ** 2 + (P[3 * v + 2] - far.c[2]) ** 2 > far.r2;

// The grid all of a mesh's positions are put on, a power of two, or 0 if each primitive's own rounding is fine enough, or
// it's the only one (on its own rounding alone, copies of a vertex stay together). POSITION_BITS round a primitive's to a
// step by how far out it reaches: neighbours' differ, and so do their copies of the vertices where they meet, by up to
// half a face on the biggest meshes (Spots of Time: 0.002, of edges of 0.0036). Fine cracks in every copy (Nov 28).
// Returns {grid, coarse}: coarse if 24 bits can't hold one as fine as GRID_SHARE of the median edge asks.
function gridOf(parts, farAt = null) {
  if (parts.length < 2) return { grid: 0 };
  let most = 0, step = 0;
  for (const { P } of parts) {
    const far = [0, 0, 0];
    for (let i = 0; i < P.length; i++) if (!isFar(farAt, P, i / 3 | 0)) far[i % 3] = Math.max(far[i % 3], Math.abs(P[i]));
    for (const x of far) if (x > 0) { most = Math.max(most, x); step = Math.max(step, 2 ** (Math.floor(Math.log2(x)) + 2 - POSITION_BITS)); }
  }
  const edge = seamGap(parts) / SEAM_SHARE, want = 2 ** Math.floor(Math.log2(edge * GRID_SHARE));
  if (!(edge > 0) || step <= edge * GRID_SHARE) return { grid: 0 };
  const grid = Math.max(want, 2 ** (Math.floor(Math.log2(most)) - 21));      // as fine as 24 bits hold
  return { grid, coarse: grid > want };
}

// The edges of one face only, as numbers (a * n + b, a < b, of n vertices)
function borderEdges(n, faces) {
  const keys = new Float64Array(faces.length);
  for (let i = 0; i < faces.length; i += 3) for (let k = 0; k < 3; k++) {
    const a = faces[i + k], b = faces[i + (k + 1) % 3];
    keys[i + k] = a < b ? a * n + b : b * n + a;
  }
  keys.sort();
  let at = 0;
  for (let i = 0; i < keys.length;) {
    let j = i + 1;
    while (j < keys.length && keys[j] === keys[i]) j++;
    if (j - i === 1) keys[at++] = keys[i];
    i = j;
  }
  return keys.slice(0, at);
}

// A point with more than this many others within gap of it is in no pair (near()): not a seam's copies a hair apart, but
// faces far finer than the rest of the mesh's, all within gap of each other. 8840fca8b681's 236k faces in 2.5 cm (photos
// placed shrunk to a speck, Dec 2026) made 600M pairs, more than an array sorts.
const CROWD = 32;
const WRAP = 2 ** 17;           // near()'s cells' coordinates are taken round this, so that three make a code under 2^53

// The pairs of points (X, 3 numbers each) within gap of each other: {d, i, j}, each in step, nearest first; none of a
// point with more than CROWD
function near(X, gap) {
  const m = X.length / 3, cell = new Float64Array(3 * m);
  for (let i = 0; i < 3 * m; i++) cell[i] = Math.floor(X[i] / gap);
  // a cell's code: its coordinates each taken round WRAP, an exact integer however far out the points reach. One by the
  // cells' whole extent wasn't, past 2^53 (Green Wall Boulder's bad depths, 1e12 cells out, put up to 27 neighbouring
  // cells in one, and counted points in it as often). Cells a multiple of WRAP apart share a code, and are told apart below.
  const wrap = x => (x % WRAP + WRAP) % WRAP, code = (x, y, z) => (wrap(x) * WRAP + wrap(y)) * WRAP + wrap(z);
  const codes = new Float64Array(m);
  for (let i = 0; i < m; i++) codes[i] = code(cell[3 * i], cell[3 * i + 1], cell[3 * i + 2]);
  const order = new Uint32Array(m);
  for (let i = 0; i < m; i++) order[i] = i;
  order.sort((a, b) => codes[a] - codes[b]);
  const sorted = new Float64Array(m);
  for (let i = 0; i < m; i++) sorted[i] = codes[order[i]];
  const first = c => { let a = 0, b = m; while (a < b) { const h = (a + b) >> 1; if (sorted[h] < c) a = h + 1; else b = h; } return a; };
  let room = 1024, n = 0, D = new Float64Array(room), I = new Uint32Array(room), J = new Uint32Array(room);
  const crowded = new Uint8Array(m);
  for (let i = 0; i < m; i++) {
    const had = n;
    let others = 0;
    look: for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const x = cell[3 * i] + dx, y = cell[3 * i + 1] + dy, z = cell[3 * i + 2] + dz, c = code(x, y, z);
      for (let s = first(c); s < m && sorted[s] === c; s++) {
        const j = order[s];
        if (j === i || cell[3 * j] !== x || cell[3 * j + 1] !== y || cell[3 * j + 2] !== z) continue;
        const d = Math.hypot(X[3 * i] - X[3 * j], X[3 * i + 1] - X[3 * j + 1], X[3 * i + 2] - X[3 * j + 2]);
        if (d > gap) continue;
        if (++others > CROWD) { crowded[i] = 1; n = had; break look; }
        if (j < i) continue;
        if (n === room) { room *= 2; const g = (T, A) => { const B = new T(room); B.set(A); return B; }; D = g(Float64Array, D); I = g(Uint32Array, I); J = g(Uint32Array, J); }
        D[n] = d; I[n] = i; J[n] = j; n++;
      }
    }
  }
  let kept = 0;
  for (let k = 0; k < n; k++) if (!crowded[I[k]] && !crowded[J[k]]) { D[kept] = D[k]; I[kept] = I[k]; J[kept] = J[k]; kept++; }
  n = kept;
  const by = new Uint32Array(n);
  for (let k = 0; k < n; k++) by[k] = k;
  by.sort((a, b) => D[a] - D[b] || a - b);
  return { i: by.map(k => I[k]), j: by.map(k => J[k]) };
}

// Positions for simplifying faces, their seams closed: border vertices within gap (seamGap()) of each other put in one
// place, nearest first, so that they're seams the simplifier keeps together rather than borders that part. Never so that
// two corners of a face would be in one place, however many vertices are joined to bring them there: it drops such faces,
// and each was a hole (59,880 of 1.1M on Exodia, where pairs alone were looked at, within a gap of the median edge of
// faces simplified once already; Nov 28). The copies themselves keep their own positions.
function seamed(P, faces, gap) {
  const n = P.length / 3, out = Float32Array.from(P), slot = new Int32Array(n).fill(-1), B = [];
  for (const key of borderEdges(n, faces)) { slot[Math.floor(key / n)] = 0; slot[key % n] = 0; }
  for (let v = 0; v < n; v++) if (slot[v] === 0) { slot[v] = B.length; B.push(v); }
  const m = B.length;
  if (m < 2 || !(gap > 0)) return out;
  const count = new Uint32Array(m + 1);       // each border vertex's faces
  for (let i = 0; i < faces.length; i++) if (slot[faces[i]] >= 0) count[slot[faces[i]] + 1]++;
  for (let i = 0; i < m; i++) count[i + 1] += count[i];
  const fill = count.slice(0, m), around = new Uint32Array(count[m]);
  for (let i = 0; i < faces.length; i++) if (slot[faces[i]] >= 0) around[fill[slot[faces[i]]]++] = Math.floor(i / 3);
  const X = new Float64Array(3 * m);
  for (let i = 0; i < m; i++) for (let k = 0; k < 3; k++) X[3 * i + k] = P[3 * B[i] + k];
  const root = new Int32Array(m), next = new Int32Array(m);      // those joined: the one they stand for, and each the next, round
  for (let i = 0; i < m; i++) root[i] = next[i] = i;
  const shareFace = (a, b) => {
    for (let x = count[a]; x < count[a + 1]; x++) for (let y = count[b]; y < count[b + 1]; y++) if (around[x] === around[y]) return true;
    return false;
  };
  const squeezes = (a, b) => {
    let x = a;
    do { let y = b; do { if (shareFace(x, y)) return true; y = next[y]; } while (y !== b); x = next[x]; } while (x !== a);
    return false;
  };
  const pairs = near(X, gap);
  for (let k = 0; k < pairs.i.length; k++) {
    const a = root[pairs.i[k]], b = root[pairs.j[k]];
    if (a === b || squeezes(a, b)) continue;
    const to = Math.min(a, b), from = Math.max(a, b);
    let y = from;
    do { root[y] = to; y = next[y]; } while (y !== from);
    [next[to], next[from]] = [next[from], next[to]];
  }
  for (let i = 0; i < m; i++) if (root[i] !== i) for (let k = 0; k < 3; k++) out[3 * B[i] + k] = P[3 * B[root[i]] + k];
  return out;
}

// How long the open edges of some primitives' faces ([{P, faces}]) are together: edges of one face only, once border
// vertices within gap of each other, of one primitive or of two, are taken as one
function openLength(parts, gap) {
  const xs = [], ends = [];
  for (const { P, faces } of parts) {
    const n = P.length / 3, id = new Int32Array(n).fill(-1);
    const at = v => { if (id[v] < 0) { id[v] = xs.length / 3; xs.push(P[3 * v], P[3 * v + 1], P[3 * v + 2]); } return id[v]; };
    for (const key of borderEdges(n, faces)) ends.push(at(Math.floor(key / n)), at(key % n));
  }
  const X = Float64Array.from(xs), m = X.length / 3, parent = new Int32Array(m), joined = new Float64Array(ends.length / 2), by = new Uint32Array(joined.length);
  if (!m || !(gap > 0)) return 0;
  for (let i = 0; i < m; i++) parent[i] = i;
  const find = i => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const pairs = near(X, gap);
  for (let k = 0; k < pairs.i.length; k++) { const a = find(pairs.i[k]), b = find(pairs.j[k]); if (a !== b) parent[Math.max(a, b)] = Math.min(a, b); }
  for (let e = 0; e < joined.length; e++) {
    const a = find(ends[2 * e]), b = find(ends[2 * e + 1]);
    by[e] = e; joined[e] = a === b ? -1 - e : a < b ? a * m + b : b * m + a;      // (below 0: its ends are one)
  }
  by.sort((a, b) => joined[a] - joined[b]);
  let total = 0;
  for (let i = 0; i < by.length;) {
    let j = i + 1;
    while (j < by.length && joined[by[j]] === joined[by[i]]) j++;
    const a = 3 * ends[2 * by[i]], b = 3 * ends[2 * by[i] + 1];
    if (j - i === 1 && joined[by[i]] >= 0) total += Math.hypot(X[a] - X[b], X[a + 1] - X[b + 1], X[a + 2] - X[b + 2]);
    i = j;
  }
  return total;
}

// A packed copy's primitives, as a viewer would decode them; with uvs, each one's texture coordinates too (UV: floats,
// two a vertex, however they were packed; null for one with none)
function partsOf(glb, uvs = false) {
  const { json, bin } = readGlb(glb), got = i => {
    const a = json.accessors[i], e = json.bufferViews[a.bufferView].extensions.EXT_meshopt_compression, out = new Uint8Array(e.count * e.byteStride);
    D.decodeGltfBuffer(out, e.count, e.byteStride, new Uint8Array(bin.buffer, bin.byteOffset + e.byteOffset, e.byteLength), e.mode, e.filter);
    return out.buffer;
  };
  const uv = i => {
    if (i == null) return null;
    const a = json.accessors[i], raw = got(i);
    if (a.componentType === 5126) return new Float32Array(raw);
    const top = a.componentType === 5123 ? 65535 : 255;
    return Float32Array.from(a.componentType === 5123 ? new Uint16Array(raw) : new Uint8Array(raw), v => a.normalized ? v / top : v);
  };
  return json.meshes.flatMap(m => m.primitives.map(p => ({ P: new Float32Array(got(p.attributes.POSITION)), faces: new Uint32Array(got(p.indices)),
                                                           ...(uvs ? { UV: uv(p.attributes.TEXCOORD_0) } : {}) })));
}

// One version of the source: its faces given by make(primitive), which returns {faces, origin} in the source's numbering
function pack(src, make, lod) {
  const { json } = src, w = new Writer(), out = structuredClone(json), checks = [];
  let total = 0;
  out.meshes = json.meshes.map((m, mi) => ({ ...m, primitives: m.primitives.map((p, pi) => {
    const prim = src.prims[`${mi}/${pi}`], made = make(prim);
    const { faces, was, origins } = reorder(made.faces, made.origin);
    const attributes = {}, shown = {};
    for (const [name, a] of Object.entries(prim.attributes)) {
      const r = attribute(w, name, gather(a.values, a.width, was), a.width, was.length, src.grid, src.far);
      attributes[name] = r.index; shown[name] = r;
    }
    const indices = w.accessor(w.view(new Uint8Array(faces.buffer), faces.length, 4, 'TRIANGLES', null, 34963), 5125, faces.length, 'SCALAR');
    checks.push({ prim, faces, was, origins, shown, offset: prim.offset, grid: src.grid, coarse: src.coarse, far: src.far });
    total += faces.length / 3;
    return { ...p, attributes, indices };
  }) }));
  const packed = new Uint8Array(w.packed + (-w.packed % 4 & 3));
  let at = 0;
  for (const part of w.parts) { packed.set(part, at); at += part.length; }
  out.accessors = w.accessors; out.bufferViews = w.views;
  out.buffers = [{ byteLength: packed.length }, { byteLength: w.plain, extensions: { EXT_meshopt_compression: { fallback: true } } }];
  out.extensionsUsed = [...new Set([...(json.extensionsUsed || []), 'EXT_meshopt_compression'])];
  out.extensionsRequired = [...new Set([...(json.extensionsRequired || []), 'EXT_meshopt_compression'])];
  out.asset = { ...json.asset, copyright: COPYRIGHT, extras: { ...(json.asset?.extras || {}), bouldermesh: { lod, faces: total } } };
  let text = Buffer.from(JSON.stringify(out));
  text = Buffer.concat([text, Buffer.alloc(-text.length % 4 & 3, 0x20)]);
  const head = Buffer.alloc(12);
  head.writeUInt32LE(GLB, 0); head.writeUInt32LE(2, 4); head.writeUInt32LE(12 + 8 + text.length + 8 + packed.length, 8);
  const chunk = (n, kind) => { const b = Buffer.alloc(8); b.writeUInt32LE(n, 0); b.writeUInt32LE(kind, 4); return b; };
  const glb = Buffer.concat([head, chunk(text.length, JSON_CHUNK), text, chunk(packed.length, BIN_CHUNK), Buffer.from(packed.buffer)]);
  const origins = new Uint32Array(total);
  let k = 0;
  for (const c of checks) for (let j = 0; j < c.origins.length; j++) origins[k++] = c.offset + c.origins[j];
  return { glb, origins, checks, faces: total };
}

// Decodes a packed file as a viewer would, and checks it against what went in: every face's corners, and that each face
// comes from (for a preview: shares a corner with) the source face its origin says. A corner on the mesh's grid (gridOf())
// must be exactly where rounding its source corner to the grid puts it: up to half the grid away, which on a primitive
// near the middle can be more than its own rounding would move it (a tile of 3 faces, of 24334670a67c, Dec 2026). Others,
// and all on a coarse grid too, within a step of the primitive's own rounding.
function check(glb, checks, exact) {
  const { json, bin } = readGlb(glb);
  const decoded = i => {
    const a = json.accessors[i], v = json.bufferViews[a.bufferView], e = v.extensions.EXT_meshopt_compression;
    const out = new Uint8Array(e.count * e.byteStride);
    D.decodeGltfBuffer(out, e.count, e.byteStride, new Uint8Array(bin.buffer, bin.byteOffset + e.byteOffset, e.byteLength), e.mode, e.filter);
    return out;
  };
  let p = 0;
  for (const m of json.meshes) for (const prim of m.primitives) {
    const c = checks[p++], got = new Uint32Array(decoded(prim.indices).buffer), faces = c.faces;
    if (got.length !== faces.length) throw new Error('faces were lost in packing');
    for (let j = 0; j < faces.length; j += 3) {     // the index codec may start a face at another of its corners
      const [a, b, d] = faces.subarray(j, j + 3), [x, y, z] = got.subarray(j, j + 3);
      if (!(x === a && y === b && z === d || x === b && y === d && z === a || x === d && y === a && z === b)) throw new Error('faces changed in packing');
    }
    for (const [name, r] of Object.entries(c.shown)) {
      const got = decoded(prim.attributes[name]), want = r.kind === 'float' ? new Uint8Array(new Float32Array(r.shown).buffer) : new Uint8Array(r.shown.buffer);
      if (got.length !== want.length || got.some((x, i) => x !== want[i])) throw new Error(`${name} changed in packing`);
    }
    const P = c.prim.attributes.POSITION.values, src = c.prim.faces, pos = c.shown.POSITION.shown, tol = c.prim.scale * 2 ** -12, g = c.grid;
    const within = (v, s) => Math.abs(pos[3 * v] - P[3 * s]) <= tol && Math.abs(pos[3 * v + 1] - P[3 * s + 1]) <= tol && Math.abs(pos[3 * v + 2] - P[3 * s + 2]) <= tol;
    const near = (v, s) => !g || isFar(c.far, P, s) ? within(v, s)
      : [0, 1, 2].every(k => pos[3 * v + k] === Math.round(P[3 * s + k] / g) * g) && (!c.coarse || within(v, s));
    for (let j = 0; j < faces.length / 3; j++) {
      const o = c.origins[j];
      const fits = exact ? [0, 1, 2].every(k => near(faces[3 * j + k], src[3 * o + k])) : [0, 1, 2].some(k => [0, 1, 2].some(n => near(faces[3 * j + n], src[3 * o + k])));
      if (!fits) throw new Error(`face ${j} isn't where its source face ${o} was`);
    }
  }
}

// For each of P's n vertices, 1 if it's within reach of one of holds ([[x, y, z, reach]]), by a grid of the holds' cells
function nearHolds(P, n, holds) {
  const zone = new Uint8Array(n);
  if (!holds?.length) return zone;
  const cell = Math.max(...holds.map(h => h[3])), grid = new Map(), key = (x, y, z) => `${x},${y},${z}`;
  for (const h of holds) {
    const k = key(Math.floor(h[0] / cell), Math.floor(h[1] / cell), Math.floor(h[2] / cell));
    if (!grid.has(k)) grid.set(k, []);
    grid.get(k).push(h);
  }
  for (let v = 0; v < n; v++) {
    const x = P[3 * v], y = P[3 * v + 1], z = P[3 * v + 2], cx = Math.floor(x / cell), cy = Math.floor(y / cell), cz = Math.floor(z / cell);
    near: for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      for (const h of grid.get(key(cx + dx, cy + dy, cz + dz)) || []) {
        if ((x - h[0]) ** 2 + (y - h[1]) ** 2 + (z - h[2]) ** 2 <= h[3] ** 2) { zone[v] = 1; break near; }
      }
    }
  }
  return zone;
}

// Faces simplified with the vertices near holds (zone) kept where they were, simplified again around the holds only: no
// further than holdError there (absolute, in the mesh's units), keeping the vertices they share with the rest where they
// are, and with the faces near holds no more than HOLDS_SHARE of want, if that has to be loosened. lock: other vertices
// that must stay (a cut's). Returns [faces, how many are near holds].
function keepHolds(simplify, I, P, zone, lock, want, holdError, maxError) {
  const near = [], rest = [], shared = new Uint8Array(P.length / 3);
  for (let i = 0; i < I.length; i += 3) {
    const z = zone[I[i]] && zone[I[i + 1]] && zone[I[i + 2]];
    (z ? near : rest).push(I[i], I[i + 1], I[i + 2]);
  }
  if (!near.length) return [I, 0];
  for (const v of rest) shared[v] = 1;
  if (lock) for (let v = 0; v < shared.length; v++) shared[v] |= lock[v];
  const N = Uint32Array.from(near), most = Math.max(3, Math.floor(HOLDS_SHARE * want) * 3);
  let [kept] = simplify(N, P, 0, holdError, ['ErrorAbsolute'], shared);
  if (kept.length > most) [kept] = simplify(N, P, most, maxError, [], shared);
  const out = new Uint32Array(rest.length + kept.length);
  out.set(rest); out.set(kept, rest.length);
  return [out, kept.length / 3];
}

async function main() {
  const given = process.argv.slice(2), [path, outDir, previewArg, previewFromArg, middleArg, middleFromArg] = given.filter(a => !a.startsWith('--'));
  const keep = new Set(given.filter(a => a.startsWith('--keep=')).flatMap(a => a.slice(7).split(',')));
  const olds = new Map(given.filter(a => a.startsWith('--check=')).map(a => [a.slice(8, a.indexOf(':')), a.slice(a.indexOf(':') + 1)]));
  if (!path || !outDir) throw new Error('usage: glbpack.mjs <source.glb> <out dir> [preview faces] [make a preview from faces] [middle faces] [make a middle from faces]');
  await Promise.all([E.ready, S.ready, D.ready]);
  const started = performance.now();
  const src = readGlb(fs.readFileSync(path)), { json } = src;
  const used = [...(json.extensionsUsed || []), ...(json.extensionsRequired || [])];
  if (used.some(x => UNSUPPORTED.includes(x))) throw new Error(`already compressed or quantized (${used.join(', ')})`);
  if (json.skins?.length || json.animations?.length) throw new Error('animated meshes aren\'t supported');
  if (json.images?.some(i => i.bufferView !== undefined)) throw new Error('images inside the GLB aren\'t supported');
  src.prims = {};
  let offset = 0;
  (json.meshes || []).forEach((m, mi) => m.primitives.forEach((p, pi) => {
    if ((p.mode ?? 4) !== 4 || p.indices === undefined || p.targets) throw new Error('only indexed triangles are supported');
    const attributes = {};
    for (const [name, i] of Object.entries(p.attributes)) attributes[name] = accessor(src, i);
    const idx = accessor(src, p.indices), faces = Uint32Array.from(idx.values);
    const P = attributes.POSITION;
    if (!P) throw new Error('a primitive has no positions');
    let scale = 0;
    for (let i = 0; i < P.values.length; i++) scale = Math.max(scale, Math.abs(P.values[i]));
    src.prims[`${mi}/${pi}`] = { attributes, faces, vertices: P.count, offset, scale: scale || 1 };
    offset += faces.length / 3;
  }));
  if (!offset) throw new Error('no faces');
  const made = {}, previewFaces = previewArg === undefined ? 150000 : +previewArg;
  const previewFrom = previewFromArg === undefined ? 2 * previewFaces : +previewFromArg;
  const write = (lod, r) => {
    fs.writeFileSync(`${outDir}/${lod}.glb`, r.glb);
    fs.writeFileSync(`${outDir}/${lod}.faces.bin`, new Uint8Array(r.origins.buffer));
    made[lod] = { bytes: r.glb.length, faces: r.faces };
  };
  const parts = () => Object.values(src.prims).map(p => ({ P: p.attributes.POSITION.values.subarray(0, 3 * p.vertices), faces: p.faces }));
  let gapIs, openIs;
  const gap = () => gapIs ??= seamGap(parts());
  src.far = farOf(parts());
  ({ grid: src.grid, coarse: src.coarse } = gridOf(parts(), src.far));
  // whether a copy made before is as it would be now, or as good: on no coarser a grid than it would be, and if simplified,
  // with no holes its source hasn't. A few seconds, where making it, and drawing the mesh's picture again, take a minute
  // or more. (On a coarse grid the holes couldn't be told from its rounding; but then it's made again anyway.)
  const whole = lod => {
    if (!olds.has(lod)) return false;
    let ok = !src.grid;
    if (ok && lod !== 'full') {
      openIs ??= openLength(parts(), gap());
      const copy = openLength(partsOf(fs.readFileSync(olds.get(lod))), gap());
      (made.open ??= { source: +openIs.toPrecision(5) })[lod] = +copy.toPrecision(5);
      ok = copy <= HOLES * openIs;
    }
    if (ok) (made.whole ??= []).push(lod);
    return ok;
  };
  if (!keep.has('full') && !whole('full')) {     // in a block of its own, so that its copy and checks' decoded arrays can go before the simplified copies are made
    const full = pack(src, prim => ({ faces: prim.faces, origin: Uint32Array.from({ length: prim.faces.length / 3 }, (_, i) => i) }), 'full');
    check(full.glb, full.checks, true);
    write('full', full);
  }
  // the vertices on a cut, with faces hidden and shown both: kept where they are, so that no simplified face is on both sides
  const hidden = given.filter(a => a.startsWith('--hidden=')).map(a => fs.readFileSync(a.slice(9)))[0], cuts = new Map();
  if (hidden && hidden.length !== offset) throw new Error("the hidden faces aren't this mesh's");
  for (const p of hidden ? Object.values(src.prims) : []) {
    const v = new Uint8Array(p.vertices);
    for (let i = 0; i < p.faces.length; i++) v[p.faces[i]] |= hidden[p.offset + Math.floor(i / 3)] ? 2 : 1;
    cuts.set(p, v.map(x => x === 3 ? 1 : 0));
  }
  const simplify = (I, P, want, error, flags, lock) => lock
    ? S.simplifyWithAttributes(I, P, 3, new Float32Array(P.length / 3), 1, [0], lock, want, error, flags) : S.simplify(I, P, 3, want, error, flags);
  // the vertices near holds, which simplifying keeps closer to the source (keepHolds())
  const holdsArg = given.filter(a => a.startsWith('--holds=')).map(a => JSON.parse(fs.readFileSync(a.slice(8), 'utf8')))[0];
  const holds = holdsArg?.holds?.length ? holdsArg.holds : null, zones = new Map();
  for (const p of holds ? Object.values(src.prims) : []) zones.set(p, nearHolds(p.attributes.POSITION.values, p.vertices, holds));
  const either = (a, b) => !a ? b : !b ? a : a.map((x, i) => x | b[i]);
  // the corner a simplified face goes by for which side it's on: one that isn't on the cut, if it has one
  const side = (cut, a, b, c) => !cut || !cut[a] ? a : !cut[b] ? b : !cut[c] ? c : a;
  // a copy simplified to about `want` faces, moving none more than maxError of the mesh's size: all its primitives as
  // one, so that where one primitive's faces go on in another's (as along most of a patch's edge, in a texture split
  // into several images) they stay joined, then each face back to the primitive whose vertices it has. Simplified one
  // by one, every such edge was a border of its own, and they parted: Exodia's preview was full of holes (Nov 28).
  // One primitive has no other to part from, and is simplified at once: the steps below gave it slightly more open edges
  // than its source (1.00-1.13 times, on 8), where this gives exactly its own.
  const simpler = (lod, want, maxError) => {
    const prims = Object.values(src.prims), firsts = [];
    if (prims.length === 1) {
      const [prim] = prims, corner = new Uint32Array(prim.vertices);      // for each vertex, a face it's a corner of
      const zone = zones.get(prim), P = prim.attributes.POSITION.values;
      let [faces, error] = simplify(prim.faces, P, Math.max(3, Math.floor(prim.faces.length * (want / offset) / 3) * 3), maxError, [], either(cuts.get(prim), zone));
      if (zone) { let n; [faces, n] = keepHolds(simplify, faces, P, zone, cuts.get(prim), want, holdsArg.error, maxError); (made.held ??= {})[lod] = n; }
      for (let i = 0; i < prim.faces.length; i++) corner[prim.faces[i]] = Math.floor(i / 3);
      const r = pack(src, () => ({ faces, origin: Uint32Array.from({ length: faces.length / 3 }, (_, j) => corner[side(cuts.get(prim), faces[3 * j], faces[3 * j + 1], faces[3 * j + 2])]) }), lod);
      check(r.glb, r.checks, false);
      write(lod, r);
      made[lod].error = error;
      return;
    }
    // first each primitive on its own, its borders where they are (so nothing parts), down to 4 times the share wanted;
    // then all of what's left together, which, kept to the vertices left, takes little more memory than one by one did
    // (all at once took 2.9 GB for Exodia's 7.8M faces). The error given is the two steps' added.
    const share = Math.min(1, 4 * want / offset);
    let worst = 0, n = 0;
    for (const prim of prims) {
      const t = Math.max(3, Math.floor(prim.faces.length * share / 3) * 3);
      const [f, e] = simplify(prim.faces, prim.attributes.POSITION.values.subarray(0, 3 * prim.vertices), t, maxError, ['LockBorder'], either(cuts.get(prim), zones.get(prim)));
      worst = Math.max(worst, e);
      firsts.push(f);
      n += f.length;
    }
    // the vertices left, numbered anew: each one's primitive (owner), its number there (was), its position, and a face
    // of its primitive it's a corner of (corner: the simplified faces' origin, for the cleanup's pieces)
    const I2 = new Uint32Array(n), owner = new Uint32Array(n), was = new Uint32Array(n), corner = new Uint32Array(n), P2 = new Float32Array(3 * n);
    let at = 0, m = 0;
    prims.forEach((prim, k) => {
      const id = new Int32Array(prim.vertices).fill(-1), f = firsts[k], P = prim.attributes.POSITION.values;
      for (let i = 0; i < f.length; i++) {
        const v = f[i];
        if (id[v] < 0) {
          id[v] = m; owner[m] = k; was[m] = v;
          P2[3 * m] = P[3 * v]; P2[3 * m + 1] = P[3 * v + 1]; P2[3 * m + 2] = P[3 * v + 2];
          m++;
        }
        I2[at++] = id[v];
      }
      for (let i = 0; i < prim.faces.length; i++) if (id[prim.faces[i]] >= 0) corner[id[prim.faces[i]]] = Math.floor(i / 3);
    });
    firsts.length = 0;
    const cut = hidden && Uint8Array.from({ length: m }, (_, v) => cuts.get(prims[owner[v]])[was[v]]);
    const target = Math.max(3, Math.floor(want) * 3), PS = seamed(P2.subarray(0, 3 * m), I2, gap());
    const zone = holds && Uint8Array.from({ length: m }, (_, v) => zones.get(prims[owner[v]])[was[v]]);
    let [faces, last] = simplify(I2, PS, Math.min(target, I2.length), maxError, [], either(cut, zone));
    if (zone) { let n; [faces, n] = keepHolds(simplify, faces, PS, zone, cut, want, holdsArg.error, maxError); (made.held ??= {})[lod] = n; }
    const error = worst + last;
    const mine = prims.map(() => []), origins = prims.map(() => []);
    for (let j = 0; j < faces.length; j += 3) {
      const k = owner[faces[j]];
      if (owner[faces[j + 1]] !== k || owner[faces[j + 2]] !== k) throw new Error('a simplified face has corners of two primitives');
      mine[k].push(was[faces[j]], was[faces[j + 1]], was[faces[j + 2]]);
      origins[k].push(corner[side(cut, faces[j], faces[j + 1], faces[j + 2])]);
    }
    const byPrim = new Map(prims.map((prim, k) => [prim, { faces: Uint32Array.from(mine[k]), origin: Uint32Array.from(origins[k]) }]));
    const r = pack(src, prim => byPrim.get(prim), lod);
    check(r.glb, r.checks, false);
    write(lod, r);
    made[lod].error = error;
  };
  if (previewFaces > 0 && offset >= previewFrom && !keep.has('preview') && !whole('preview')) simpler('preview', previewFaces, PREVIEW_ERROR);
  const middleFaces = +(middleArg || 0), middleFrom = middleFromArg === undefined ? 2 * middleFaces : +middleFromArg;
  if (middleFaces > 0 && offset >= middleFrom && !keep.has('middle') && !whole('middle')) simpler('middle', middleFaces, MIDDLE_ERROR);
  made.source_faces = offset;
  made.primitives = Object.keys(src.prims).length;
  made.grid = src.grid;
  made.seconds = Math.round((performance.now() - started) / 100) / 10;
  console.log(JSON.stringify(made));
}

// glbpack.mjs --simplify <positions.f32> <faces.u32> <out.u32> <faces wanted> <error> [--lock=<file>] [--holds=<file>]:
// faces (uint32 triples of one mesh, its positions float32 triples) simplified as one surface, as copybake.py asks: lock
// a byte for each vertex, 1 to keep it where it is (a cut's); holds as for packing (keepHolds()). Prints {faces, error, held}.
async function simplifyOnly(args) {
  await S.ready;
  const [vf, ff, out, want, error] = args.filter(a => !a.startsWith('--'));
  const read = (f, T) => { const b = fs.readFileSync(f); return new T(b.buffer, b.byteOffset, b.byteLength / T.BYTES_PER_ELEMENT); };
  const P = read(vf, Float32Array), I = read(ff, Uint32Array), n = P.length / 3;
  const lock = args.filter(a => a.startsWith('--lock=')).map(a => read(a.slice(7), Uint8Array))[0] || null;
  const held = args.filter(a => a.startsWith('--holds=')).map(a => JSON.parse(fs.readFileSync(a.slice(8), 'utf8')))[0];
  const simplify = (I, P, want, error, flags, lock) => lock
    ? S.simplifyWithAttributes(I, P, 3, new Float32Array(P.length / 3), 1, [0], lock, want, error, flags) : S.simplify(I, P, 3, want, error, flags);
  const zone = held?.holds?.length ? nearHolds(P, n, held.holds) : null;
  const both = zone && lock ? zone.map((z, i) => z | lock[i]) : zone || lock;
  let [faces, err] = simplify(I, P, Math.max(3, Math.floor(+want) * 3), +error, [], both), near = 0;
  if (zone) [faces, near] = keepHolds(simplify, faces, P, zone, lock, +want, held.error, +error);
  fs.writeFileSync(out, Buffer.from(faces.buffer, faces.byteOffset, faces.byteLength));
  console.log(JSON.stringify({ faces: faces.length / 3, error: err, held: near }));
}

// glbpack.mjs --decode <copy.glb> <positions.f32> <faces.u32> [<uvs.f32>]: a packed copy's primitives decoded as one
// mesh, as the viewer gets it (partsOf()): positions float32 triples, faces uint32 triples numbered over them all, in
// primitive order, so face k is the k-th of its faces.bin; and, asked for, texture coordinates, float32 pairs (zeros for
// a primitive with none). For the server, which can read a copy where it can't read the GLB (glbpack.py)
async function decodeOnly(args) {
  await D.ready;
  const [glb, vf, ff, uf] = args.filter(a => !a.startsWith('--'));
  const parts = partsOf(fs.readFileSync(glb), !!uf);
  const nV = parts.reduce((n, p) => n + p.P.length, 0), nF = parts.reduce((n, p) => n + p.faces.length, 0);
  const P = new Float32Array(nV), F = new Uint32Array(nF), UV = uf && new Float32Array(nV / 3 * 2);
  let v = 0, f = 0;
  for (const p of parts) {
    P.set(p.P, v);
    if (UV && p.UV) UV.set(p.UV, v / 3 * 2);
    for (let i = 0; i < p.faces.length; i++) F[f + i] = p.faces[i] + v / 3;
    v += p.P.length; f += p.faces.length;
  }
  fs.writeFileSync(vf, Buffer.from(P.buffer));
  fs.writeFileSync(ff, Buffer.from(F.buffer));
  if (UV) fs.writeFileSync(uf, Buffer.from(UV.buffer));
  console.log(JSON.stringify({ vertices: nV / 3, faces: nF / 3 }));
}

(process.argv[2] === '--simplify' ? simplifyOnly(process.argv.slice(2)) : process.argv[2] === '--decode' ? decodeOnly(process.argv.slice(2)) : main()).catch(e => { console.error(e.message || String(e)); process.exit(1); });
