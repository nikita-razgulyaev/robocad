/** Parser for the binary mesh frame produced by robocad/server/meshframe.py ("RCM1"). */

export interface MeshHeader {
  body: string;
  key: string;
  rev: number;
  vertices: number;
  triangles: number;
  edge_vertices: number;
  faces: [number, number, number][]; // [face id, first triangle, triangle count]
  edges: [number, number, number][]; // [edge id, first vertex, vertex count]
  bbox: [number[], number[]];
}

export interface ParsedMesh {
  header: MeshHeader;
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
  edgePositions: Float32Array;
}

const MAGIC = [0x52, 0x43, 0x4d, 0x31]; // "RCM1"

export function parseMeshFrame(buffer: ArrayBuffer): ParsedMesh {
  const bytes = new Uint8Array(buffer);
  if (MAGIC.some((byte, i) => bytes[i] !== byte)) throw new Error("not a RoboCAD mesh frame");
  const view = new DataView(buffer);
  const headerLength = view.getUint32(4, true);
  const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + headerLength))) as MeshHeader;
  let cursor = 8 + headerLength;
  // copy out of the frame so each array is aligned regardless of the header length
  const take = <T extends Float32Array | Uint32Array>(Ctor: new (b: ArrayBuffer) => T, count: number): T => {
    const size = count * 4;
    const slice = buffer.slice(cursor, cursor + size);
    cursor += size;
    return new Ctor(slice);
  };
  const positions = take(Float32Array, header.vertices * 3);
  const normals = take(Float32Array, header.vertices * 3);
  const indices = take(Uint32Array, header.triangles * 3);
  const edgePositions = take(Float32Array, header.edge_vertices * 3);
  return { header, positions, normals, indices, edgePositions };
}

/** Triangle index (as reported by a raycast hit) -> face id, via the frame's face ranges. */
export function faceOfTriangle(faces: [number, number, number][], triangle: number): number | null {
  let low = 0;
  let high = faces.length - 1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    const [face, start, count] = faces[mid] as [number, number, number];
    if (triangle < start) high = mid - 1;
    else if (triangle >= start + count) low = mid + 1;
    else return face;
  }
  return null;
}

/** Segment index of a LineSegments hit -> edge id. Edges are polylines turned into segments. */
export function edgeOfSegment(edges: [number, number, number][], segment: number): number | null {
  let cumulative = 0;
  for (const [edge, , vertices] of edges) {
    const segments = vertices - 1;
    if (segment < cumulative + segments) return edge;
    cumulative += segments;
  }
  return null;
}

/** Expand edge polylines into vertex pairs for THREE.LineSegments. */
export function polylinesToSegments(edges: [number, number, number][], positions: Float32Array): Float32Array {
  let segments = 0;
  for (const [, , count] of edges) segments += count - 1;
  const out = new Float32Array(segments * 6);
  let cursor = 0;
  for (const [, first, count] of edges) {
    for (let i = 0; i < count - 1; i++) {
      for (let k = 0; k < 3; k++) {
        out[cursor++] = positions[(first + i) * 3 + k] as number;
      }
      for (let k = 0; k < 3; k++) {
        out[cursor++] = positions[(first + i + 1) * 3 + k] as number;
      }
    }
  }
  return out;
}
