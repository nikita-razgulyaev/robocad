// Чистые функции без DOM/WebGL — их можно проверять в Node.

/** Разбор бинарного кадра сетки "RCM1" (см. robocad/server/meshframe.py). */
export function parseFrame(buf) {
  const dv = new DataView(buf);
  const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
  if (magic !== 'RCM1') throw new Error('Некорректный кадр сетки');
  const headerLen = dv.getUint32(4, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, headerLen)));
  let offset = 8 + headerLen;
  const take = (Ctor, count) => {
    const arr = new Ctor(buf, offset, count);
    offset += arr.byteLength;
    return arr;
  };
  const V = header.vertices, T = header.triangles, E = header.edge_vertices;
  const positions = take(Float32Array, V * 3);
  const normals = take(Float32Array, V * 3);
  const indices = take(Uint32Array, T * 3);
  const edges = take(Float32Array, E * 3);
  return { header, positions, normals, indices, edges };
}

/** Для каждого треугольника — номер грани CAD (для выбора мышью). */
export function faceByTriangle(header) {
  const arr = new Int32Array(header.triangles).fill(-1);
  for (const [face, start, count] of header.faces) {
    for (let t = start; t < start + count; t++) arr[t] = face;
  }
  return arr;
}

/** Центр масс (по площади) и внешняя нормаль грани. */
export function faceStats(mesh, face) {
  const range = mesh.header.faces.find((f) => f[0] === face);
  if (!range) return null;
  const [, start, count] = range;
  const p = mesh.positions, idx = mesh.indices;
  let area = 0;
  const c = [0, 0, 0], n = [0, 0, 0];
  for (let t = start; t < start + count; t++) {
    const a = idx[t * 3] * 3, b = idx[t * 3 + 1] * 3, d = idx[t * 3 + 2] * 3;
    const ux = p[b] - p[a], uy = p[b + 1] - p[a + 1], uz = p[b + 2] - p[a + 2];
    const vx = p[d] - p[a], vy = p[d + 1] - p[a + 1], vz = p[d + 2] - p[a + 2];
    const cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
    const ta = Math.hypot(cx, cy, cz) / 2;
    area += ta;
    c[0] += ((p[a] + p[b] + p[d]) / 3) * ta;
    c[1] += ((p[a + 1] + p[b + 1] + p[d + 1]) / 3) * ta;
    c[2] += ((p[a + 2] + p[b + 2] + p[d + 2]) / 3) * ta;
    n[0] += cx; n[1] += cy; n[2] += cz;
  }
  if (area === 0) return null;
  const centroid = c.map((v) => v / area);
  let len = Math.hypot(...n) || 1;
  let normal = n.map((v) => v / len);
  // ориентация: по вершинным нормалям сетки (они смотрят наружу)
  const v0 = idx[start * 3] * 3;
  const mn = mesh.normals;
  if (normal[0] * mn[v0] + normal[1] * mn[v0 + 1] + normal[2] * mn[v0 + 2] < 0) normal = normal.map((v) => -v);
  return { area, centroid, normal, count };
}

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };

/** Локальная система координат грани — зеркало Frame.on_face из kernel/shape.py. */
export function faceFrame(normal) {
  const n = norm(normal);
  let ref = [1, 0, 0];
  if (Math.abs(dot(n, ref)) > 1 - 1e-9) ref = [0, 1, 0];
  const along = dot(ref, n);
  const x = norm([ref[0] - n[0] * along, ref[1] - n[1] * along, ref[2] - n[2] * along]);
  const y = cross(n, x);
  return { n, x, y };
}

/** Мировая точка на грани -> локальные (u, v) в мм, как их ждёт feature.hole. */
export function toFaceUV(point, normal) {
  const { n, x, y } = faceFrame(normal);
  const off = dot(point, n);
  const origin = [n[0] * off, n[1] * off, n[2] * off];
  const d = [point[0] - origin[0], point[1] - origin[1], point[2] - origin[2]];
  return { u: dot(d, x), v: dot(d, y), x, y, n, origin };
}
