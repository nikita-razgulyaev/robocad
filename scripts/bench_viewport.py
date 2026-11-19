"""Spike S3 measurement: BVH build, pick latency and frame time for a ~500k-triangle mesh.

Runs the real UI in headless Chromium. WebGL is SwiftShader (CPU), so frame times are an upper
bound for a weak GPU, not a GPU benchmark. Run: python scripts/bench_viewport.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "bench-token-0123456789"
ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]

BENCH_JS = """
async () => {
  const v = window.__robocad.viewport;
  const nx = 700, ny = 360;                       // 2*nx*ny = 504,000 triangles
  const verts = (nx + 1) * (ny + 1);
  const positions = new Float32Array(verts * 3), normals = new Float32Array(verts * 3);
  for (let j = 0; j <= ny; j++) for (let i = 0; i <= nx; i++) {
    const k = (j * (nx + 1) + i) * 3, x = i / nx * 200, y = j / ny * 100;
    positions[k] = x; positions[k + 1] = y; positions[k + 2] = 4 * Math.sin(x / 9) * Math.cos(y / 7);
    normals[k + 2] = 1;
  }
  const indices = new Uint32Array(nx * ny * 6); let c = 0;
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const a = j * (nx + 1) + i, b = a + 1, d = a + nx + 1, e = d + 1;
    indices[c++] = a; indices[c++] = b; indices[c++] = d; indices[c++] = b; indices[c++] = e; indices[c++] = d;
  }
  const header = { body: 'big', key: 'bench', rev: 1, vertices: verts, triangles: nx * ny * 2,
    edge_vertices: 0, faces: [[0, 0, nx * ny * 2]], edges: [], bbox: [[0, 0, -4], [200, 100, 4]] };
  const t0 = performance.now();
  v.setMeshes({ big: { header, positions, normals, indices, edgePositions: new Float32Array(0) } });
  const buildMs = performance.now() - t0;
  v.lookFrom([0, 0, 1]);
  await new Promise(r => setTimeout(r, 1500));
  const picks = [];
  for (let n = 0; n < 40; n++) {
    const p = v.screenOf(20 + n * 4, 20 + (n * 7) % 60, 0);
    const s = performance.now(); v.pick(p.x, p.y); picks.push(performance.now() - s);
  }
  picks.sort((a, b) => a - b);
  const r0 = v.renders, f0 = performance.now();
  for (let n = 0; n < 20; n++) { v.lookFrom([Math.cos(n / 3), Math.sin(n / 3) - 1, 0.9]); await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0))); }
  const frames = v.renders - r0, secs = (performance.now() - f0) / 1000;
  return { triangles: nx * ny * 2, bvhBuildMs: Math.round(buildMs), pickMedianMs: +picks[20].toFixed(2),
           pickMaxMs: +picks[39].toFixed(2), frames, fps: +(frames / secs).toFixed(1) };
}
"""


def main() -> None:
    port = 18765
    env = {**os.environ, "ROBOCAD_TOKEN": TOKEN, "ROBOCAD_PORT": str(port)}
    server = subprocess.Popen(
        [sys.executable, "-m", "robocad.server.cli", "serve"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(3)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=ARGS)
            page = browser.new_page(viewport={"width": 1400, "height": 850})
            page.goto(f"http://127.0.0.1:{port}/?token={TOKEN}")
            page.wait_for_selector("[data-testid=app][data-connected=true]")
            page.wait_for_function("window.__robocad && window.__robocad.viewport")
            print(page.evaluate(BENCH_JS))
            browser.close()
    finally:
        server.terminate()
        tempfile.gettempdir()


if __name__ == "__main__":
    main()
