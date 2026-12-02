// A packed mesh (packed/mesh.full.glb, EXT_meshopt_compression) as plain arrays: <out>.xyz.f32 (x y z a vertex, in the
// mesh's own frame), <out>.faces.u32 and <out>.json {vertices, faces, nodes}.   node unpack.mjs <mesh.full.glb> <out stem>
import fs from 'node:fs';
import { MeshoptDecoder as D } from '../../backend/vendor/meshoptimizer/meshopt_decoder.mjs';

const [glbPath, stem] = process.argv.slice(2);
const buf = fs.readFileSync(glbPath);
const jsonLen = buf.readUInt32LE(12), json = JSON.parse(buf.subarray(20, 20 + jsonLen).toString('utf8'));
const bin = buf.subarray(20 + jsonLen + 8);
await D.ready;
const TYPES = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const WIDTH = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
function accessor(i) {
  const a = json.accessors[i], v = json.bufferViews[a.bufferView], e = v.extensions && v.extensions.EXT_meshopt_compression;
  let bytes, stride;
  if (e) {
    bytes = new Uint8Array(e.count * e.byteStride); stride = e.byteStride;
    D.decodeGltfBuffer(bytes, e.count, e.byteStride, new Uint8Array(bin.buffer, bin.byteOffset + (e.byteOffset || 0), e.byteLength), e.mode, e.filter);
  } else {
    bytes = new Uint8Array(bin.buffer, bin.byteOffset + (v.byteOffset || 0), v.byteLength); stride = v.byteStride;
  }
  const T = TYPES[a.componentType], n = WIDTH[a.type], size = T.BYTES_PER_ELEMENT * n;
  stride = stride || size;
  const out = new Float64Array(a.count * n), view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), off = a.byteOffset || 0;
  const get = { 5120: 'getInt8', 5121: 'getUint8', 5122: 'getInt16', 5123: 'getUint16', 5125: 'getUint32', 5126: 'getFloat32' }[a.componentType];
  const norm = a.normalized ? { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 }[a.componentType] : 0;
  for (let k = 0; k < a.count; k++) for (let c = 0; c < n; c++) {
    const x = view[get](off + k * stride + c * T.BYTES_PER_ELEMENT, true);
    out[k * n + c] = norm ? Math.max(x / norm, -1) : x;
  }
  return out;
}
function matrixOf(node) {
  if (node.matrix) return node.matrix;
  const t = node.translation || [0, 0, 0], s = node.scale || [1, 1, 1], [x, y, z, w] = node.rotation || [0, 0, 0, 1];
  return [(1 - 2 * (y * y + z * z)) * s[0], 2 * (x * y + w * z) * s[0], 2 * (x * z - w * y) * s[0], 0,
          2 * (x * y - w * z) * s[1], (1 - 2 * (x * x + z * z)) * s[1], 2 * (y * z + w * x) * s[1], 0,
          2 * (x * z + w * y) * s[2], 2 * (y * z - w * x) * s[2], (1 - 2 * (x * x + y * y)) * s[2], 0, t[0], t[1], t[2], 1];
}
const mul = (a, b) => { const o = new Array(16).fill(0); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) o[j * 4 + i] += a[k * 4 + i] * b[j * 4 + k]; return o; };
const P = [], F = [], UV = [], prims = [];
let base = 0;
function walk(i, M) {
  const node = json.nodes[i], W = mul(M, matrixOf(node));
  if (node.mesh !== undefined) for (const p of json.meshes[node.mesh].primitives) {
    const pos = accessor(p.attributes.POSITION), idx = accessor(p.indices), uv = p.attributes.TEXCOORD_0 !== undefined ? accessor(p.attributes.TEXCOORD_0) : null;
    for (let k = 0; k < pos.length; k += 3) {
      const x = pos[k], y = pos[k + 1], z = pos[k + 2];
      P.push(W[0] * x + W[4] * y + W[8] * z + W[12], W[1] * x + W[5] * y + W[9] * z + W[13], W[2] * x + W[6] * y + W[10] * z + W[14]);
    }
    for (let k = 0; k < idx.length; k++) F.push(idx[k] + base);
    if (uv) for (let k = 0; k < uv.length; k++) UV.push(uv[k]); else for (let k = 0; k < pos.length / 3 * 2; k++) UV.push(0);
    const mat = p.material !== undefined ? json.materials[p.material] : null, tex = mat && mat.pbrMetallicRoughness && mat.pbrMetallicRoughness.baseColorTexture;
    const img = tex ? json.images[json.textures[tex.index].source] : null;
    prims.push({ first_vertex: base, vertices: pos.length / 3, first_face: (F.length - idx.length) / 3, faces: idx.length / 3, image: img && (img.uri || img.name || null),
                 uv_transform: tex && tex.extensions && tex.extensions.KHR_texture_transform || null });
    base += pos.length / 3;
  }
  for (const c of node.children || []) walk(c, W);
}
const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
for (const r of json.scenes[json.scene || 0].nodes) walk(r, I);
fs.writeFileSync(stem + '.xyz.f32', Buffer.from(new Float32Array(P).buffer));
fs.writeFileSync(stem + '.uv.f32', Buffer.from(new Float32Array(UV).buffer));
fs.writeFileSync(stem + '.faces.u32', Buffer.from(new Uint32Array(F).buffer));
fs.writeFileSync(stem + '.json', JSON.stringify({ vertices: P.length / 3, faces: F.length / 3, prims, nodes: json.nodes, images: json.images, used: json.extensionsUsed }));
console.log(P.length / 3, 'vertices', F.length / 3, 'faces', prims.length, 'primitives', JSON.stringify(json.nodes).slice(0, 300), JSON.stringify(json.images || []).slice(0, 300));
