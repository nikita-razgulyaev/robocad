import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { edgeOfSegment, faceOfTriangle, parseMeshFrame, polylinesToSegments } from "./meshframe";

const frame = readFileSync(resolve(process.cwd(), "src/test/fixtures/plate.rcm"));
const expected = JSON.parse(readFileSync(resolve(process.cwd(), "src/test/fixtures/plate.json"), "utf8")) as {
  bytes: number;
  triangles: number;
  faces: number;
};
const buffer = frame.buffer.slice(frame.byteOffset, frame.byteOffset + frame.byteLength) as ArrayBuffer;

describe("mesh frame written by the Python core", () => {
  const mesh = parseMeshFrame(buffer);

  it("matches the header counts", () => {
    expect(frame.byteLength).toBe(expected.bytes);
    expect(mesh.header.body).toBe("Plate");
    expect(mesh.header.triangles).toBe(expected.triangles);
    expect(mesh.indices.length).toBe(expected.triangles * 3);
    expect(mesh.positions.length).toBe(mesh.header.vertices * 3);
    expect(mesh.normals.length).toBe(mesh.positions.length);
    expect(mesh.header.faces.length).toBe(expected.faces);
  });

  it("has valid indices and a bbox of the 40x30x5 plate", () => {
    expect(Math.max(...mesh.indices)).toBeLessThan(mesh.header.vertices);
    const [low, high] = mesh.header.bbox;
    expect(low).toEqual([0, 0, 0]);
    expect(high).toEqual([40, 30, 5]);
  });

  it("face ranges tile the triangles and picking maps triangle -> face", () => {
    let cursor = 0;
    for (const [face, start, count] of mesh.header.faces) {
      expect(start).toBe(cursor);
      expect(faceOfTriangle(mesh.header.faces, start)).toBe(face);
      expect(faceOfTriangle(mesh.header.faces, start + count - 1)).toBe(face);
      cursor += count;
    }
    expect(cursor).toBe(mesh.header.triangles);
    expect(faceOfTriangle(mesh.header.faces, cursor)).toBeNull();
    expect(faceOfTriangle(mesh.header.faces, -1)).toBeNull();
  });

  it("expands edge polylines to segments and maps segments back to edges", () => {
    const segments = polylinesToSegments(mesh.header.edges, mesh.edgePositions);
    const total = mesh.header.edges.reduce((n, [, , count]) => n + count - 1, 0);
    expect(segments.length).toBe(total * 6);
    let cumulative = 0;
    for (const [edge, , count] of mesh.header.edges) {
      expect(edgeOfSegment(mesh.header.edges, cumulative)).toBe(edge);
      cumulative += count - 1;
    }
    expect(edgeOfSegment(mesh.header.edges, total)).toBeNull();
  });

  it("rejects foreign data", () => {
    expect(() => parseMeshFrame(new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8, 9]).buffer)).toThrow();
  });
});
