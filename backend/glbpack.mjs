// Packs a reconstruction's GLB for the viewer to download (glbpack.py says what for, and runs this with node or deno):
//
//     glbpack.mjs <source.glb> <out dir> <preview faces> <make a preview from faces> [<middle faces> <make a middle from faces>]
//         [--keep=<copy>,...]      (those that are as they'd be made now, which aren't made again)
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
const PREVIEW_ERROR = 0.01;      // the most a preview may differ from the source, as a share of its size
const MIDDLE_ERROR = 0.002;      // and the middle copy, which is looked at as closely as every face
const GLB = 0x46546c67, JSON_CHUNK = 0x4e4f534a, BIN_CHUNK = 0x004e4942;
const TYPES = { 5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array, 5121: Uint8Array };
const WIDTH = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
const UNSUPPORTED = ['KHR_draco_mesh_compression', 'EXT_meshopt_compression', 'KHR_meshopt_compression', 'KHR_mesh_quantization',
  'EXT_mesh_gpu_instancing'];

function readGlb(buf) {
  if (buf.readUInt32LE(0) !== GLB || buf.readUInt32LE(16) !== JSON_CHUNK) throw new Error('not a GLB file');
  const n = buf.readUInt32LE(12), json = JSON.parse(buf.toString('utf8', 20, 20 + n)), at = 20 + n;
  const bin = at + 8 <= buf.length && buf.readUInt32LE(at + 4) === BIN_CHUNK ? buf.subarray(at + 8, at + 8 + buf.readUInt32LE(at)) : null;
  return { json, bin };
}

// A buffer: the BIN chunk, or one in a data URI, as OpenMVS writes the second when it splits a texture in two
function buffer(src, b) {
  src.buffers ??= {};
  if (src.buffers[b]) return src.buffers[b];
  const uri = src.json.buffers[b].uri;
  if (uri === undefined && b === 0 && src.bin) return src.buffers[b] = src.bin;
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

function attribute(w, name, values, width, count) {
  if (!(values instanceof Float32Array)) throw new Error(`${name} isn't floats, which isn't supported`);
  if (name === 'POSITION' || name === 'NORMAL') {
    if (width !== 3) throw new Error(`${name} isn't 3D`);
    const bits = name === 'POSITION' ? POSITION_BITS : NORMAL_BITS;
    const raw = E.encodeFilterExp(values, count, 12, bits, 'SharedComponent'), shown = decodeExp(raw, count * 3);
    const extra = {};
    if (name === 'POSITION') {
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

// Positions for simplifying a primitive, its seams closed. OpenMVS splits vertices along texture seams, and the copies
// can be a hair apart (up to about a tenth of an edge), so to the simplifier each side of a seam was a border of its
// own: simplified apart, they opened cracks all over (the holes in Exodia's preview on a phone, Nov 28). Here border
// vertices within SEAM_SHARE of the median edge of each other are put in one place (unless two corners of a face), so
// they're seams it keeps together; the borders left (the mesh's own edges, and where another primitive's faces go on)
// are kept where they are (LockBorder), so primitives don't part either. The copies keep their own positions.
const SEAM_SHARE = 0.15;
function seamed(P, faces) {
  const n = P.length / 3, nf = faces.length / 3, keys = new Float64Array(faces.length);
  for (let i = 0; i < faces.length; i += 3) for (let k = 0; k < 3; k++) {     // each edge as a number, sorted: those once are borders
    const a = faces[i + k], b = faces[i + (k + 1) % 3];
    keys[i + k] = a < b ? a * n + b : b * n + a;
  }
  keys.sort();
  const border = new Uint8Array(n);
  for (let i = 0; i < keys.length;) {
    let j = i + 1;
    while (j < keys.length && keys[j] === keys[i]) j++;
    if (j - i === 1) { border[Math.floor(keys[i] / n)] = 1; border[keys[i] % n] = 1; }
    i = j;
  }
  const out = Float32Array.from(P), B = [];
  for (let v = 0; v < n; v++) if (border[v]) B.push(v);
  if (B.length < 2) return out;
  const lengths = new Float32Array(Math.min(nf, 100000));
  for (let j = 0; j < lengths.length; j++) {
    const f = 3 * Math.floor(j * nf / lengths.length), a = 3 * faces[f], b = 3 * faces[f + 1];
    lengths[j] = Math.hypot(P[a] - P[b], P[a + 1] - P[b + 1], P[a + 2] - P[b + 2]);
  }
  lengths.sort();
  const gap = SEAM_SHARE * lengths[lengths.length >> 1];
  if (!(gap > 0)) return out;
  // the border vertices by the cell of a grid of `gap` they're in, to find those near each in the 27 cells round it
  const m = B.length, cell = new Float64Array(3 * m), lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < m; i++) for (let k = 0; k < 3; k++) {
    const c = Math.floor(P[3 * B[i] + k] / gap);
    cell[3 * i + k] = c; lo[k] = Math.min(lo[k], c); hi[k] = Math.max(hi[k], c);
  }
  const ny = hi[1] - lo[1] + 3, nz = hi[2] - lo[2] + 3;
  const code = (x, y, z) => ((x - lo[0] + 1) * ny + (y - lo[1] + 1)) * nz + (z - lo[2] + 1);
  const codes = new Float64Array(m);
  for (let i = 0; i < m; i++) codes[i] = code(cell[3 * i], cell[3 * i + 1], cell[3 * i + 2]);
  const order = Uint32Array.from({ length: m }, (_, i) => i).sort((a, b) => codes[a] - codes[b]);
  const sorted = Float64Array.from(order, i => codes[i]);
  const first = c => { let a = 0, b = m; while (a < b) { const h = (a + b) >> 1; if (sorted[h] < c) a = h + 1; else b = h; } return a; };
  // each border vertex's faces, to keep a face's own corners apart
  const slot = new Int32Array(n).fill(-1);
  B.forEach((v, i) => { slot[v] = i; });
  const count = new Uint32Array(m + 1);
  for (let i = 0; i < faces.length; i++) if (slot[faces[i]] >= 0) count[slot[faces[i]] + 1]++;
  for (let i = 0; i < m; i++) count[i + 1] += count[i];
  const fill = count.slice(0, m), around = new Uint32Array(count[m]);
  for (let i = 0; i < faces.length; i++) if (slot[faces[i]] >= 0) around[fill[slot[faces[i]]]++] = Math.floor(i / 3);
  const together = (a, b) => {
    for (let x = count[a]; x < count[a + 1]; x++) for (let y = count[b]; y < count[b + 1]; y++) if (around[x] === around[y]) return true;
    return false;
  };
  const parent = Int32Array.from({ length: m }, (_, i) => i);
  const find = i => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  for (let i = 0; i < m; i++) {
    const a = B[i];
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const c = code(cell[3 * i] + dx, cell[3 * i + 1] + dy, cell[3 * i + 2] + dz);
      for (let s = first(c); s < m && sorted[s] === c; s++) {
        const j = order[s], b = B[j];
        if (b <= a || Math.hypot(P[3 * a] - P[3 * b], P[3 * a + 1] - P[3 * b + 1], P[3 * a + 2] - P[3 * b + 2]) > gap || together(i, j)) continue;
        const ri = find(i), rj = find(j);
        if (ri !== rj) parent[Math.max(ri, rj)] = Math.min(ri, rj);
      }
    }
  }
  for (let i = 0; i < m; i++) {
    const r = B[find(i)], v = B[i];
    if (r !== v) for (let k = 0; k < 3; k++) out[3 * v + k] = P[3 * r + k];
  }
  return out;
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
      const r = attribute(w, name, gather(a.values, a.width, was), a.width, was.length);
      attributes[name] = r.index; shown[name] = r;
    }
    const indices = w.accessor(w.view(new Uint8Array(faces.buffer), faces.length, 4, 'TRIANGLES', null, 34963), 5125, faces.length, 'SCALAR');
    checks.push({ prim, faces, was, origins, shown, offset: prim.offset });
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
  out.asset = { ...json.asset, extras: { ...(json.asset?.extras || {}), bouldermesh: { lod, faces: total } } };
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
// comes from (for a preview: shares a corner with) the source face its origin says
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
    const P = c.prim.attributes.POSITION.values, src = c.prim.faces, pos = c.shown.POSITION.shown, tol = c.prim.scale * 2 ** -12;
    const near = (v, s) => Math.abs(pos[3 * v] - P[3 * s]) <= tol && Math.abs(pos[3 * v + 1] - P[3 * s + 1]) <= tol && Math.abs(pos[3 * v + 2] - P[3 * s + 2]) <= tol;
    for (let j = 0; j < faces.length / 3; j++) {
      const o = c.origins[j];
      const fits = exact ? [0, 1, 2].every(k => near(faces[3 * j + k], src[3 * o + k])) : [0, 1, 2].some(k => near(faces[3 * j], src[3 * o + k]));
      if (!fits) throw new Error(`face ${j} isn't where its source face ${o} was`);
    }
  }
}

async function main() {
  const given = process.argv.slice(2), [path, outDir, previewArg, previewFromArg, middleArg, middleFromArg] = given.filter(a => !a.startsWith('--'));
  const keep = new Set(given.filter(a => a.startsWith('--keep=')).flatMap(a => a.slice(7).split(',')));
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
  if (!keep.has('full')) {     // in a block of its own, so that its copy and checks' decoded arrays can go before the simplified copies are made
    const full = pack(src, prim => ({ faces: prim.faces, origin: Uint32Array.from({ length: prim.faces.length / 3 }, (_, i) => i) }), 'full');
    check(full.glb, full.checks, true);
    write('full', full);
  }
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
      const [faces, error] = S.simplify(prim.faces, prim.attributes.POSITION.values, 3, Math.max(3, Math.floor(prim.faces.length * (want / offset) / 3) * 3), maxError, []);
      for (let i = 0; i < prim.faces.length; i++) corner[prim.faces[i]] = Math.floor(i / 3);
      const r = pack(src, () => ({ faces, origin: Uint32Array.from({ length: faces.length / 3 }, (_, j) => corner[faces[3 * j]]) }), lod);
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
      const [f, e] = S.simplify(prim.faces, prim.attributes.POSITION.values, 3, t, maxError, ['LockBorder']);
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
    const target = Math.max(3, Math.floor(want) * 3);
    const [faces, last] = S.simplify(I2, seamed(P2.subarray(0, 3 * m), I2), 3, Math.min(target, I2.length), maxError, []);
    const error = worst + last;
    const mine = prims.map(() => []), origins = prims.map(() => []);
    for (let j = 0; j < faces.length; j += 3) {
      const k = owner[faces[j]];
      if (owner[faces[j + 1]] !== k || owner[faces[j + 2]] !== k) throw new Error('a simplified face has corners of two primitives');
      mine[k].push(was[faces[j]], was[faces[j + 1]], was[faces[j + 2]]);
      origins[k].push(corner[faces[j]]);
    }
    const byPrim = new Map(prims.map((prim, k) => [prim, { faces: Uint32Array.from(mine[k]), origin: Uint32Array.from(origins[k]) }]));
    const r = pack(src, prim => byPrim.get(prim), lod);
    check(r.glb, r.checks, false);
    write(lod, r);
    made[lod].error = error;
  };
  if (previewFaces > 0 && offset >= previewFrom && !keep.has('preview')) simpler('preview', previewFaces, PREVIEW_ERROR);
  const middleFaces = +(middleArg || 0), middleFrom = middleFromArg === undefined ? 2 * middleFaces : +middleFromArg;
  if (middleFaces > 0 && offset >= middleFrom && !keep.has('middle')) simpler('middle', middleFaces, MIDDLE_ERROR);
  made.source_faces = offset;
  made.primitives = Object.keys(src.prims).length;
  made.seconds = Math.round((performance.now() - started) / 100) / 10;
  console.log(JSON.stringify(made));
}

main().catch(e => { console.error(e.message || String(e)); process.exit(1); });
