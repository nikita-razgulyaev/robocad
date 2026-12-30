import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { parseFrame, faceByTriangle, faceStats } from './geom.js';

const PALETTE = [0x78a0cd, 0xcd966e, 0x82b982, 0xbe82be, 0xc8be6e, 0x6fb7b7, 0xd98c8c];
const VIEW_DIRS = {
  iso: [1, -1, 0.9], top: [0, -0.0001, 1], bottom: [0, -0.0001, -1],
  front: [0, -1, 0], back: [0, 1, 0], right: [1, 0, 0], left: [-1, 0, 0],
};

export class Viewport {
  constructor(container, { onPick, onHover }) {
    this.container = container;
    this.onPick = onPick;
    this.onHover = onHover;
    this.pickMode = 'face'; // 'face' | 'edge'
    this.bodies = new Map(); // name -> {key, mesh, edges, data, tri, color}
    this.selectedBody = null;
    this.showEdges = true;
    this.showGrid = true;
    this.dark = false;
    this.ortho = false;

    this.scene = new THREE.Scene();
    this.persp = new THREE.PerspectiveCamera(35, 1, 0.1, 100000);
    this.persp.up.set(0, 0, 1);
    this.orthoCam = new THREE.OrthographicCamera(-50, 50, 50, -50, -100000, 100000);
    this.orthoCam.up.set(0, 0, 1);
    this.camera = this.persp;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.screenSpacePanning = true;

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x9aa0ab, 2.4));
    this.key = new THREE.DirectionalLight(0xffffff, 1.8);
    this.key.position.set(1, -1.5, 2);
    this.persp.add(this.key);
    this.scene.add(this.persp, this.orthoCam);

    this.root = new THREE.Group();
    this.scene.add(this.root);
    this.gridGroup = new THREE.Group();
    this.scene.add(this.gridGroup);
    this.overlay = new THREE.Group();
    this.scene.add(this.overlay);
    this.jointGroup = new THREE.Group();
    this.scene.add(this.jointGroup);
    this.refGroup = new THREE.Group();
    this.scene.add(this.refGroup);
    this.refs = new Map();
    this.hoverMesh = null;
    this.selMeshes = [];
    this.edgeHover = null;
    this.edgeSel = [];
    this.marker = null;

    this.raycaster = new THREE.Raycaster();
    this._bindEvents();
    this.setTheme(false);
    this.resize();
    this.buildGrid(100);
    this.setView('iso');
    const loop = () => {
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
      requestAnimationFrame(loop);
    };
    loop();
    new ResizeObserver(() => this.resize()).observe(container);
  }

  setTheme(dark) {
    this.dark = dark;
    this.scene.background = new THREE.Color(dark ? 0x1d2026 : 0xf3f5f8);
    for (const b of this.bodies.values()) b.edges.material.color.set(dark ? 0xd8dde6 : 0x1e2228);
    this.buildGrid(this.gridSize || 100);
  }

  resize() {
    const w = this.container.clientWidth || 1;
    const h = this.container.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.persp.aspect = w / h;
    this.persp.updateProjectionMatrix();
    this._fitOrtho();
  }

  _fitOrtho() {
    const w = this.container.clientWidth || 1;
    const h = this.container.clientHeight || 1;
    const half = this.orthoHalf || 60;
    this.orthoCam.left = (-half * w) / h;
    this.orthoCam.right = (half * w) / h;
    this.orthoCam.top = half;
    this.orthoCam.bottom = -half;
    this.orthoCam.updateProjectionMatrix();
  }

  /** Перспектива <-> ортогональная проекция (как в Fusion). */
  setOrtho(on) {
    if (on === this.ortho) return;
    const target = this.controls.target.clone();
    const dir = this.camera.position.clone().sub(target);
    const dist = dir.length();
    const from = this.camera;
    const to = on ? this.orthoCam : this.persp;
    this.orthoHalf = dist * Math.tan((this.persp.fov * Math.PI) / 360);
    if (on) { this.orthoCam.zoom = 1; this._fitOrtho(); }
    to.position.copy(target).add(dir);
    to.up.copy(from.up);
    to.lookAt(target);
    to.add(this.key);
    this.camera = to;
    this.controls.object = to;
    this.ortho = on;
    this.controls.update();
  }

  // ---- сетка и оси -----------------------------------------------------------
  buildGrid(extent) {
    this.gridSize = extent;
    while (this.gridGroup.children.length) {
      const c = this.gridGroup.children.pop();
      c.geometry?.dispose();
    }
    const raw = Math.max(extent, 20) / 10;
    const pow = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) || pow * 10;
    const cells = 20;
    const grid = new THREE.GridHelper(step * cells, cells, this.dark ? 0x59606d : 0xaab1bd, this.dark ? 0x333943 : 0xd5dae2);
    grid.rotation.x = Math.PI / 2;
    grid.visible = this.showGrid;
    this.gridGroup.add(grid);
    this.gridStep = step;
    const len = Math.max(step * 2, extent / 3);
    const axes = new THREE.BufferGeometry();
    axes.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, len, 0, 0, 0, 0, 0, 0, len, 0, 0, 0, 0, 0, 0, len], 3));
    axes.setAttribute('color', new THREE.Float32BufferAttribute([0.9, 0.2, 0.2, 0.9, 0.2, 0.2, 0.2, 0.7, 0.2, 0.2, 0.7, 0.2, 0.2, 0.4, 0.95, 0.2, 0.4, 0.95], 3));
    this.gridGroup.add(new THREE.LineSegments(axes, new THREE.LineBasicMaterial({ vertexColors: true })));
  }

  setGrid(on) {
    this.showGrid = on;
    const g = this.gridGroup.children[0];
    if (g) g.visible = on;
  }

  // ---- тела ---------------------------------------------------------------------
  hasBody(name, key) {
    const b = this.bodies.get(name);
    return !!b && b.key === key;
  }

  removeMissing(names) {
    for (const [name, b] of [...this.bodies]) {
      if (!names.includes(name)) {
        this.root.remove(b.mesh, b.edges);
        b.mesh.geometry.dispose();
        b.edges.geometry.dispose();
        this.bodies.delete(name);
      }
    }
  }

  setBody(name, key, frameBuf) {
    const data = parseFrame(frameBuf);
    const old = this.bodies.get(name);
    let color = old?.color;
    const matrix = old?.mesh.matrix.clone();
    if (old) {
      this.root.remove(old.mesh, old.edges);
      old.mesh.geometry.dispose();
      old.edges.geometry.dispose();
    } else {
      color = PALETTE[this.bodies.size % PALETTE.length];
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
    geo.setAttribute('normal', new THREE.BufferAttribute(data.normals, 3));
    geo.setIndex(new THREE.BufferAttribute(data.indices, 1));
    const mat = new THREE.MeshStandardMaterial({ color, roughness: 0.62, metalness: 0.05, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData.body = name;
    mesh.matrixAutoUpdate = false;

    const pairs = [];
    for (const [, start, count] of data.header.edges) {
      for (let i = 0; i < count - 1; i++) pairs.push(start + i, start + i + 1);
    }
    const egeo = new THREE.BufferGeometry();
    egeo.setAttribute('position', new THREE.BufferAttribute(data.edges, 3));
    egeo.setIndex(pairs);
    const edges = new THREE.LineSegments(egeo, new THREE.LineBasicMaterial({ color: this.dark ? 0xd8dde6 : 0x1e2228 }));
    edges.visible = this.showEdges;
    edges.matrixAutoUpdate = false;
    if (matrix) { mesh.matrix.copy(matrix); edges.matrix.copy(matrix); }

    this.root.add(mesh, edges);
    this.bodies.set(name, { key, mesh, edges, data, tri: faceByTriangle(data.header), color });
    this.refreshSelectionTint();
  }

  /** Поза звена: 4x4 в порядке three.js (по столбцам). */
  setMatrix(name, arr16) {
    const b = this.bodies.get(name);
    if (!b) return;
    b.mesh.matrix.fromArray(arr16);
    b.edges.matrix.fromArray(arr16);
    b.mesh.matrixWorldNeedsUpdate = true;
    b.edges.matrixWorldNeedsUpdate = true;
  }

  selectBody(name) {
    this.selectedBody = name;
    this.refreshSelectionTint();
  }

  refreshSelectionTint() {
    for (const [name, b] of this.bodies) {
      b.mesh.material.emissive.set(name === this.selectedBody ? 0x1f3f7a : 0x000000);
      b.mesh.material.emissiveIntensity = name === this.selectedBody ? 0.5 : 0;
    }
  }

  setEdges(on) {
    this.showEdges = on;
    for (const b of this.bodies.values()) b.edges.visible = on;
  }

  setOpacity(on) {
    for (const b of this.bodies.values()) {
      b.mesh.material.transparent = on;
      b.mesh.material.opacity = on ? 0.45 : 1;
      b.mesh.material.depthWrite = !on;
      b.mesh.material.needsUpdate = true;
    }
  }

  bounds() {
    const box = new THREE.Box3();
    for (const b of this.bodies.values()) {
      const [lo, hi] = b.data.header.bbox;
      box.expandByPoint(new THREE.Vector3(...lo));
      box.expandByPoint(new THREE.Vector3(...hi));
    }
    return box.isEmpty() ? null : box;
  }

  updateScale() {
    const box = this.bounds();
    const size = box ? box.getSize(new THREE.Vector3()).length() : 100;
    const extent = Math.max(size * 1.5, 40);
    if (Math.abs(extent - (this.gridSize || 0)) / extent > 0.4) this.buildGrid(extent);
  }

  setView(name) {
    const dir = new THREE.Vector3(...(VIEW_DIRS[name] || VIEW_DIRS.iso)).normalize();
    const box = this.bounds();
    const center = box ? box.getCenter(new THREE.Vector3()) : new THREE.Vector3(0, 0, 0);
    const radius = box ? Math.max(box.getSize(new THREE.Vector3()).length() / 2, 5) : 60;
    const dist = (radius / Math.sin((this.persp.fov * Math.PI) / 360)) * 1.15;
    for (const cam of [this.persp, this.orthoCam]) {
      cam.position.copy(center).addScaledVector(dir, dist);
      cam.near = cam === this.orthoCam ? -dist * 100 : Math.max(dist / 1000, 0.01);
      cam.far = dist * 200;
    }
    this.persp.updateProjectionMatrix();
    this.orthoHalf = radius * 1.25;
    this.orthoCam.zoom = 1;
    this._fitOrtho();
    this.controls.target.copy(center);
    this.controls.update();
  }

  // ---- выбор -------------------------------------------------------------------------
  _bindEvents() {
    const el = this.renderer.domElement;
    let down = null;
    el.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY }; });
    el.addEventListener('pointerup', (e) => {
      if (!down) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      down = null;
      if (moved > 4 || e.button !== 0) return;
      this.onPick(this.pickAny(e), e);
    });
    let raf = 0;
    el.addEventListener('pointermove', (e) => {
      if (e.buttons) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => this.onHover(this.pickAny(e), e));
    });
    el.addEventListener('pointerleave', () => this.onHover(null));
    el.addEventListener('dblclick', () => this.setView('iso'));
  }

  _ray(e) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const box = this.bounds();
    const size = box ? box.getSize(new THREE.Vector3()).length() : 100;
    this.raycaster.params.Line.threshold = Math.max(size / 160, 0.4);
  }

  pickAny(e) {
    this._ray(e);
    const edge = this.pickMode === 'edge' ? this._pickEdge() : null;
    return edge || this._pickFace();
  }

  _pickFace() {
    const meshes = [...this.bodies.values()].map((b) => b.mesh);
    for (const m of meshes) m.updateMatrixWorld(true);
    const hit = this.raycaster.intersectObjects(meshes, false)[0];
    if (!hit) return null;
    const name = hit.object.userData.body;
    const b = this.bodies.get(name);
    const face = b.tri[hit.faceIndex];
    if (face < 0) return null;
    const local = hit.object.worldToLocal(hit.point.clone());
    return { type: 'face', body: name, face, point: local.toArray(), ...faceStats(b.data, face) };
  }

  _pickEdge() {
    const lines = [...this.bodies.values()].map((b) => b.edges);
    for (const l of lines) l.updateMatrixWorld(true);
    const faceHit = this.raycaster.intersectObjects([...this.bodies.values()].map((b) => b.mesh), false)[0];
    const slack = this.raycaster.params.Line.threshold * 2;
    const hit = this.raycaster.intersectObjects(lines, false).filter((h) => !faceHit || h.distance <= faceHit.distance + slack)[0];
    if (!hit) return null;
    const [name, b] = [...this.bodies.entries()].find(([, x]) => x.edges === hit.object);
    const idx = b.edges.geometry.index.array;
    const vertex = idx[hit.index];
    const range = b.data.header.edges.find(([, s, c]) => vertex >= s && vertex < s + c);
    if (!range) return null;
    const [edge, start, count] = range;
    const pts = [];
    for (let i = 0; i < count; i++) pts.push(new THREE.Vector3(b.data.edges[(start + i) * 3], b.data.edges[(start + i) * 3 + 1], b.data.edges[(start + i) * 3 + 2]));
    let len = 0;
    for (let i = 1; i < pts.length; i++) len += pts[i].distanceTo(pts[i - 1]);
    let acc = 0;
    let mid = pts[0].clone();
    for (let i = 1; i < pts.length; i++) {
      const seg = pts[i].distanceTo(pts[i - 1]);
      if (acc + seg >= len / 2) { mid = pts[i - 1].clone().lerp(pts[i], (len / 2 - acc) / (seg || 1)); break; }
      acc += seg;
    }
    return { type: 'edge', body: name, edge, mid: mid.toArray(), length: len };
  }

  _faceOverlay(body, face, color, opacity) {
    const b = this.bodies.get(body);
    if (!b) return null;
    const range = b.data.header.faces.find((f) => f[0] === face);
    if (!range) return null;
    const [, start, count] = range;
    const pos = new Float32Array(count * 9);
    const p = b.data.positions, idx = b.data.indices;
    for (let t = 0; t < count; t++) {
      for (let k = 0; k < 3; k++) {
        const vi = idx[(start + t) * 3 + k] * 3;
        pos.set([p[vi], p[vi + 1], p[vi + 2]], t * 9 + k * 3);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color, transparent: true, opacity, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide }));
    m.userData.host = b.mesh;
    return m;
  }

  _attach(m) { m.userData.host.add(m); }
  _detach(m) { m.parent?.remove(m); m.geometry.dispose(); }

  _edgeOverlay(body, edge, color) {
    const b = this.bodies.get(body);
    if (!b) return null;
    const range = b.data.header.edges.find((r) => r[0] === edge);
    if (!range) return null;
    const [, start, count] = range;
    const pts = [];
    for (let i = 0; i < count; i++) pts.push(new THREE.Vector3(b.data.edges[(start + i) * 3], b.data.edges[(start + i) * 3 + 1], b.data.edges[(start + i) * 3 + 2]));
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, depthTest: false }));
    line.renderOrder = 9;
    line.userData.host = b.mesh;
    return line;
  }

  setHover(hit) {
    if (this.hoverMesh) { this._detach(this.hoverMesh); this.hoverMesh = null; }
    if (this.edgeHover) { this._detach(this.edgeHover); this.edgeHover = null; }
    if (!hit) return;
    if (hit.type === 'edge') this.edgeHover = this._edgeOverlay(hit.body, hit.edge, 0x2f6df0);
    else this.hoverMesh = this._faceOverlay(hit.body, hit.face, 0x4c9aff, 0.28);
    if (this.hoverMesh) this._attach(this.hoverMesh);
    if (this.edgeHover) this._attach(this.edgeHover);
  }

  /** list: [{body, face}] — грани; edges: [{body, edge}] */
  setSelected(list, edges = []) {
    for (const m of this.selMeshes) this._detach(m);
    for (const m of this.edgeSel) this._detach(m);
    this.selMeshes = [];
    this.edgeSel = [];
    list.forEach((s, i) => {
      const m = this._faceOverlay(s.body, s.face, i === 0 ? 0xff8a1f : 0x2fbf71, 0.5);
      if (m) { this.selMeshes.push(m); this._attach(m); }
    });
    for (const s of edges) {
      const m = this._edgeOverlay(s.body, s.edge, 0xff8a1f);
      if (m) { this.edgeSel.push(m); this._attach(m); }
    }
  }

  setHoleMarker(point, normal, diameter) {
    if (this.marker) { this.overlay.remove(this.marker); this.marker.geometry.dispose(); this.marker = null; }
    if (!point || !normal || !(diameter > 0)) return;
    const pts = [];
    const n = new THREE.Vector3(...normal).normalize();
    const a = Math.abs(n.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
    const u = new THREE.Vector3().crossVectors(n, a).normalize();
    const v = new THREE.Vector3().crossVectors(n, u).normalize();
    const c = new THREE.Vector3(...point).addScaledVector(n, 0.05);
    for (let i = 0; i <= 48; i++) {
      const t = (i / 48) * Math.PI * 2;
      pts.push(c.clone().addScaledVector(u, (Math.cos(t) * diameter) / 2).addScaledVector(v, (Math.sin(t) * diameter) / 2));
    }
    this.marker = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xe5322d, depthTest: false }));
    this.marker.renderOrder = 10;
    this.overlay.add(this.marker);
  }

  /** Оси шарниров: [{origin:[x,y,z], axis:[x,y,z], type, matrix:[16]|null}] */
  setJoints(list, visible) {
    while (this.jointGroup.children.length) {
      const c = this.jointGroup.children.pop();
      c.traverse((o) => { o.geometry?.dispose(); });
    }
    if (!visible) return;
    const box = this.bounds();
    const size = box ? box.getSize(new THREE.Vector3()).length() : 100;
    const len = Math.max(size * 0.18, 8);
    for (const j of list) {
      const g = new THREE.Group();
      if (j.matrix) { g.matrixAutoUpdate = false; g.matrix.fromArray(j.matrix); }
      const origin = new THREE.Vector3(...j.origin);
      const dir = new THREE.Vector3(...j.axis).normalize();
      const color = j.type === 'prismatic' ? 0x00a86b : j.type === 'fixed' ? 0x888888 : 0xe08a00;
      const arrow = new THREE.ArrowHelper(dir, origin.clone().addScaledVector(dir, -len / 2), len, color, len * 0.25, len * 0.12);
      arrow.line.material.depthTest = false;
      arrow.cone.material.depthTest = false;
      arrow.renderOrder = 11;
      const dot = new THREE.Mesh(new THREE.SphereGeometry(len * 0.07, 12, 8), new THREE.MeshBasicMaterial({ color, depthTest: false }));
      dot.position.copy(origin);
      dot.renderOrder = 11;
      g.add(arrow, dot);
      this.jointGroup.add(g);
    }
  }

  /** Эталонная сетка (STL) — полупрозрачный «призрак» для сравнения. */
  setReference(name, frameBuf, visible = true) {
    this.removeReference(name);
    const data = parseFrame(frameBuf);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
    geo.setAttribute('normal', new THREE.BufferAttribute(data.normals, 3));
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xff8a1f, transparent: true, opacity: 0.35, roughness: 0.8, depthWrite: false, side: THREE.DoubleSide }));
    mesh.visible = visible;
    mesh.renderOrder = 2;
    this.refGroup.add(mesh);
    this.refs.set(name, mesh);
  }

  removeReference(name) {
    const m = this.refs.get(name);
    if (!m) return;
    this.refGroup.remove(m);
    m.geometry.dispose();
    this.refs.delete(name);
  }

  setReferenceVisible(name, on) {
    const m = this.refs.get(name);
    if (m) m.visible = on;
  }

  screenshotPng() {
    this.renderer.render(this.scene, this.camera);
    return this.renderer.domElement.toDataURL('image/png');
  }
}
