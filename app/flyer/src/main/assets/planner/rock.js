// A bouldermesh mesh kept on the phone, read and drawn for the flight planner: its shape for planner.py (geometry()),
// and what a camera anywhere round it would see, with how far off each pixel is (look()), which the app's vision matches
// the drone's video to. WebGL alone, no library but meshoptimizer's decoder, which the site's copies are packed with.
import { MeshoptDecoder } from '/static/meshopt_decoder.mjs';

const COMPONENTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };
const ARRAYS = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const FULL = { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 };     // a normalized number's 1

const VERTEX = `#version 300 es
uniform mat4 see; uniform mat3 lay; in vec3 at; in vec2 uv; out vec2 on; out float far;
void main(){ gl_Position = see * vec4(at, 1.); far = gl_Position.w; on = (lay * vec3(uv, 1.)).xy; }`;
const COLOUR = `#version 300 es
precision highp float; uniform sampler2D skin; uniform vec4 tint; in vec2 on; in float far; out vec4 c;
void main(){ if (!gl_FrontFacing) discard; c = vec4(texture(skin, on).rgb * tint.rgb, 1.); }`;
// the distance ahead as 24 bits of the furthest told, in a plain picture: reading floats back isn't every phone's to give
const DEPTH = `#version 300 es
precision highp float; uniform float most; in vec2 on; in float far; out vec4 c;
void main(){ if (!gl_FrontFacing) discard; float v = clamp(far / most, 0., 1.) * 16777215.; float hi = floor(v / 65536.); v -= hi * 65536.;
  float mid = floor(v / 256.); c = vec4(hi / 255., mid / 255., (floor(v - mid * 256.)) / 255., 1.); }`;

function parts(glb){
  const v = new DataView(glb);
  if (v.getUint32(0, true) !== 0x46546c67) throw new Error('that isn\'t a mesh this can read');
  let at = 12, json = null, bin = null;
  while (at < glb.byteLength){
    const n = v.getUint32(at, true), kind = v.getUint32(at + 4, true), body = glb.slice(at + 8, at + 8 + n);
    if (kind === 0x4e4f534a) json = JSON.parse(new TextDecoder().decode(body)); else if (kind === 0x004e4942) bin ||= new Uint8Array(body);
    at += 8 + n;
  }
  return { json, bin };
}

/** Reads an accessor as plain numbers: floats, or an index as Uint32Array. */
function reader(json, bin){
  const views = [];
  const view = i => views[i] ||= (() => {
    const b = json.bufferViews[i], packed = b.extensions?.EXT_meshopt_compression || b.extensions?.KHR_meshopt_compression;
    if (!packed) return { bytes: bin.subarray(b.byteOffset || 0, (b.byteOffset || 0) + b.byteLength), stride: b.byteStride };
    const out = new Uint8Array(packed.count * packed.byteStride);
    MeshoptDecoder.decodeGltfBuffer(out, packed.count, packed.byteStride, bin.subarray(packed.byteOffset || 0, (packed.byteOffset || 0) + packed.byteLength), packed.mode, packed.filter);
    return { bytes: out, stride: packed.byteStride };
  })();
  return (i, whole = false) => {
    const a = json.accessors[i], { bytes, stride } = view(a.bufferView), n = COMPONENTS[a.type], Kind = ARRAYS[a.componentType];
    const size = Kind.BYTES_PER_ELEMENT, step = whole ? size * n : stride || size * n, from = a.byteOffset || 0, one = a.normalized ? FULL[a.componentType] : 1;
    const out = new (whole ? Uint32Array : Float32Array)(a.count * n), d = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const get = { 5120: 'getInt8', 5121: 'getUint8', 5122: 'getInt16', 5123: 'getUint16', 5125: 'getUint32', 5126: 'getFloat32' }[a.componentType];
    for (let k = 0; k < a.count; k++) for (let c = 0; c < n; c++) out[k * n + c] = d[get](from + k * step + c * size, true) / one;
    return out;
  };
}

const times = (a, b) => { const o = new Array(16).fill(0); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k]; return o; };
function placed(n){
  if (n.matrix) return n.matrix;
  const [x, y, z, w] = n.rotation || [0, 0, 0, 1], [a, b, c] = n.scale || [1, 1, 1], [p, q, r] = n.translation || [0, 0, 0];
  return [(1 - 2 * (y * y + z * z)) * a, 2 * (x * y + z * w) * a, 2 * (x * z - y * w) * a, 0, 2 * (x * y - z * w) * b, (1 - 2 * (x * x + z * z)) * b, 2 * (y * z + x * w) * b, 0,
    2 * (x * z + y * w) * c, 2 * (y * z - x * w) * c, (1 - 2 * (x * x + y * y)) * c, 0, p, q, r, 1];
}

/**
 * A mesh, read. glb: its file. hidden: null, or a Set of the pieces not shown, with labels, each face's piece as the
 * site numbers this copy's faces. Its shapes are {at, uv, index, image (its number in the file, or null), tint, lay}.
 */
export async function read(glb, labels = null, hidden = null){
  await MeshoptDecoder.ready;
  const { json, bin } = parts(glb), get = reader(json, bin), shapes = [], found = new Map();
  const walk = (i, m) => { const n = json.nodes[i], here = times(m, placed(n)); if (n.mesh != null && !found.has(n.mesh)) found.set(n.mesh, here); for (const c of n.children || []) walk(c, here); };
  for (const i of json.scenes[json.scene || 0].nodes) walk(i, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  let face = 0;
  for (const [mi, m] of [...found].sort((a, b) => a[0] - b[0])) for (const p of json.meshes[mi].primitives){
    if ((p.mode ?? 4) !== 4) continue;
    const at = get(p.attributes.POSITION), uv = p.attributes.TEXCOORD_0 != null ? get(p.attributes.TEXCOORD_0) : new Float32Array(at.length / 3 * 2);
    let index = p.indices != null ? get(p.indices, true) : Uint32Array.from({ length: at.length / 3 }, (_, k) => k);
    for (let k = 0; k < at.length; k += 3){
      const [x, y, z] = [at[k], at[k + 1], at[k + 2]];
      for (let r = 0; r < 3; r++) at[k + r] = m[r] * x + m[4 + r] * y + m[8 + r] * z + m[12 + r];
    }
    const faces = index.length / 3;
    if (labels && hidden?.size){
      let n = 0;
      for (let f = 0; f < faces; f++) if (!hidden.has(labels[face + f])){ index[n++] = index[f * 3]; index[n++] = index[f * 3 + 1]; index[n++] = index[f * 3 + 2]; }
      index = index.slice(0, n);
    }
    face += faces;
    const look = json.materials?.[p.material]?.pbrMetallicRoughness || {}, t = look.baseColorTexture, tex = t && json.textures[t.index];
    const { offset: o = [0, 0], scale: s = [1, 1], rotation: a = 0 } = t?.extensions?.KHR_texture_transform || {};
    shapes.push({ at, uv, index, image: tex ? tex.source ?? tex.extensions?.EXT_texture_webp?.source ?? null : null, tint: look.baseColorFactor || [1, 1, 1, 1],
      lay: [Math.cos(a) * s[0], -Math.sin(a) * s[0], 0, Math.sin(a) * s[1], Math.cos(a) * s[1], 0, o[0], o[1], 1] });
  }
  if (labels && face !== labels.length) throw new Error('its stray pieces don\'t match it: download it again');
  return shapes;
}

/** Every shape's faces as one: bytes for planner.py, "RKGM", how many points and faces, the points (3 floats) and the faces (3 whole numbers). */
export function geometry(shapes){
  const points = shapes.reduce((n, s) => n + s.at.length / 3, 0), faces = shapes.reduce((n, s) => n + s.index.length / 3, 0);
  const out = new ArrayBuffer(12 + points * 12 + faces * 12), head = new DataView(out);
  head.setUint32(0, 0x4d474b52, true); head.setUint32(4, points, true); head.setUint32(8, faces, true);
  const at = new Float32Array(out, 12, points * 3), index = new Uint32Array(out, 12 + points * 12, faces * 3);
  let p = 0, f = 0;
  for (const s of shapes){ at.set(s.at, p * 3); for (let k = 0; k < s.index.length; k++) index[f + k] = s.index[k] + p; p += s.at.length / 3; f += s.index.length; }
  return out;
}

/** Draws a mesh's pictures. Each of the file's images is given by skin(), one at a time, as together they'd fill a phone's memory; one left out is grey. */
export class Look {
  constructor(shapes){
    this.canvas = document.createElement('canvas');
    const gl = this.gl = this.canvas.getContext('webgl2', { antialias: true, preserveDrawingBuffer: true, alpha: false });
    if (!gl) throw new Error('this phone\'s web view can\'t draw a mesh');
    const make = (v, f) => {
      const p = gl.createProgram();
      for (const [kind, text] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]){ const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s); gl.attachShader(p, s); }
      gl.bindAttribLocation(p, 0, 'at'); gl.bindAttribLocation(p, 1, 'uv'); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('the mesh can\'t be drawn: ' + gl.getProgramInfoLog(p));
      return { p, of: n => gl.getUniformLocation(p, n) };
    };
    this.colour = make(VERTEX, COLOUR); this.depth = make(VERTEX, DEPTH);
    const most = gl.getParameter(gl.MAX_TEXTURE_SIZE), wide = gl.getExtension('EXT_texture_filter_anisotropic');
    this.make = im => {
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      if (im && Math.max(im.width, im.height) <= most) gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, im);
      else gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([128, 128, 128, 255]));
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      if (wide) gl.texParameterf(gl.TEXTURE_2D, wide.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(wide.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
      return t;
    };
    this.skins = []; this.none = this.make(null);
    this.shapes = shapes.map(s => {
      const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
      for (const [n, data, size] of [[0, s.at, 3], [1, s.uv, 2]]){ gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); gl.enableVertexAttribArray(n); gl.vertexAttribPointer(n, size, gl.FLOAT, false, 0, 0); }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, s.index, gl.STATIC_DRAW);
      return { vao, n: s.index.length, image: s.image, tint: s.tint, lay: s.lay };
    });
    gl.enable(gl.DEPTH_TEST);
  }

  /** The n-th image, as something to draw (an ImageBitmap): it can be closed after. */
  skin(n, im){ this.skins[n] = this.make(im); }

  draw(kind, c, w, h, most){
    const gl = this.gl, tx = Math.tan(c.hfov * Math.PI / 360), near = most / 5000, dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    // rows: right, up and ahead from the eye, then to WebGL's box, with the distance ahead as w
    const rows = [[...c.right.map(v => v / tx), -dot(c.right, c.eye) / tx], [...c.up.map(v => v * w / h / tx), -dot(c.up, c.eye) * w / h / tx]];
    const k = (most + near) / (most - near), d = -dot(c.ahead, c.eye);
    rows.push([...c.ahead.map(v => v * k), d * k - 2 * most * near / (most - near)], [...c.ahead, d]);
    gl.useProgram(kind.p); gl.viewport(0, 0, w, h);
    gl.uniformMatrix4fv(kind.of('see'), false, [0, 1, 2, 3].flatMap(j => rows.map(r => r[j])));
    gl.uniform1f(kind.of('most'), most);
    gl.clearColor(...(kind === this.colour ? [.62, .72, .84, 1] : [0, 0, 0, 1])); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    for (const s of this.shapes){
      gl.uniformMatrix3fv(kind.of('lay'), false, s.lay); gl.uniform4fv(kind.of('tint'), s.tint);
      gl.bindTexture(gl.TEXTURE_2D, this.skins[s.image] || this.none); gl.bindVertexArray(s.vao); gl.drawElements(gl.TRIANGLES, s.n, gl.UNSIGNED_INT, 0);
    }
  }

  /**
   * What a camera sees. c: {w, h, hfov (degrees), eye, right, up, ahead (in the mesh's coordinates)}; most: the furthest told, in them.
   * unit: what a distance is told in (the mesh's units each), up to 65535 of them.
   * Returns {jpeg: a Blob, depth: how far ahead the rock at each pixel of a picture half as wide is, 0 for none, dw, dh}.
   */
  async look(c, most, unit){
    const gl = this.gl, dw = c.w >> 1, dh = c.h >> 1;
    if (gl.isContextLost()) throw new Error('the phone ran out of what it draws with: close other apps and try again');
    this.canvas.width = c.w; this.canvas.height = c.h;
    this.draw(this.colour, c, c.w, c.h, most);
    const jpeg = await new Promise((yes, no) => this.canvas.toBlob(b => b ? yes(b) : no(new Error('the picture came out empty')), 'image/jpeg', .92));
    // not on the canvas, whose edges are smoothed: a distance halfway between two rocks is neither's
    const to = gl.createFramebuffer(), pic = gl.createRenderbuffer(), z = gl.createRenderbuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, to);
    gl.bindRenderbuffer(gl.RENDERBUFFER, pic); gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA8, dw, dh); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, pic);
    gl.bindRenderbuffer(gl.RENDERBUFFER, z); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, dw, dh); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, z);
    this.draw(this.depth, c, dw, dh, most);
    const got = new Uint8Array(dw * dh * 4), depth = new Uint16Array(dw * dh);
    gl.readPixels(0, 0, dw, dh, gl.RGBA, gl.UNSIGNED_BYTE, got);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.deleteFramebuffer(to); gl.deleteRenderbuffer(pic); gl.deleteRenderbuffer(z);
    for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++){
      const i = ((dh - 1 - y) * dw + x) * 4;       // WebGL's rows go up
      const far = (got[i] * 65536 + got[i + 1] * 256 + got[i + 2]) / 16777215 * most / unit;
      depth[y * dw + x] = far > 0 && far < 65535 ? Math.max(1, Math.round(far)) : 0;
    }
    return { jpeg, depth, dw, dh };
  }

  close(){ this.gl.getExtension('WEBGL_lose_context')?.loseContext(); }
}
