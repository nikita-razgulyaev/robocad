import {
  AmbientLight,
  Box3,
  BufferAttribute,
  BufferGeometry,
  Color,
  DirectionalLight,
  DoubleSide,
  Group,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  PerspectiveCamera,
  Plane,
  Raycaster,
  Scene,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { acceleratedRaycast, computeBoundsTree, disposeBoundsTree } from "three-mesh-bvh";
import { edgeOfSegment, faceOfTriangle, polylinesToSegments, type ParsedMesh } from "../protocol/meshframe";
import type { SectionAxis, SelectFilter, Selection } from "../state/store";

// three-mesh-bvh: accelerated raycasts so picking stays fast on large meshes
(BufferGeometry.prototype as unknown as { computeBoundsTree: unknown }).computeBoundsTree = computeBoundsTree;
(BufferGeometry.prototype as unknown as { disposeBoundsTree: unknown }).disposeBoundsTree = disposeBoundsTree;
Mesh.prototype.raycast = acceleratedRaycast;

const PALETTE = [0x78a0cd, 0xcd966e, 0x82b982, 0xbe82be, 0xc8be6e];
const FRESH_EMISSIVE = 0x2a64d8;
const SELECT_COLOR = 0xff8a1f;
const CLICK_SLOP_PX = 4;

export interface PickHandlers {
  face(body: string, face: number): void;
  edge(body: string, edge: number, length: number): void;
  body(body: string): void;
  none(): void;
}

interface BodyView {
  name: string;
  mesh: ParsedMesh;
  group: Group;
  solid: Mesh;
  edges: LineSegments;
  edgeLengths: Map<number, number>;
}

export const VIEW_DIRECTIONS: Record<string, [number, number, number]> = {
  iso: [1, -1, 0.9],
  top: [0, 0, 1],
  bottom: [0, 0, -1],
  front: [0, -1, 0.0001],
  back: [0, 1, 0.0001],
  right: [1, 0.0001, 0],
  left: [-1, 0.0001, 0],
};

/** Owns the WebGL scene. React talks to it only through these methods (render on demand). */
export class ViewportController {
  readonly renderer: WebGLRenderer;
  readonly scene = new Scene();
  readonly camera = new PerspectiveCamera(35, 1, 0.1, 5000);
  private readonly controls: OrbitControls;
  private readonly raycaster = new Raycaster();
  private readonly bodies = new Map<string, BodyView>();
  private readonly overlay = new Group();
  private readonly clip = new Plane(new Vector3(0, 0, -1), 0);
  private readonly resizeObserver: ResizeObserver;
  private frameRequested = false;
  private filter: SelectFilter = "face";
  private fresh = new Set<string>();
  private pointerStart: Vector2 | null = null;
  private fitted = false;
  renders = 0;

  constructor(
    private readonly host: HTMLElement,
    private readonly handlers: PickHandlers,
  ) {
    this.renderer = new WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setClearColor(0x1c1f24);
    this.renderer.localClippingEnabled = true;
    host.appendChild(this.renderer.domElement);

    this.camera.up.set(0, 0, 1); // Z-up like the core; must precede OrbitControls
    this.camera.position.set(80, -80, 70);
    this.scene.add(this.camera, this.overlay);
    this.scene.add(new AmbientLight(0xffffff, 0.55));
    const headlight = new DirectionalLight(0xffffff, 1.6);
    headlight.position.set(0.5, 0.3, 1);
    this.camera.add(headlight); // light follows the camera: no dark sides while orbiting

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false; // render on demand: no idle animation loop
    this.controls.addEventListener("change", () => this.requestRender());

    const element = this.renderer.domElement;
    element.addEventListener("pointerdown", this.onPointerDown);
    element.addEventListener("pointerup", this.onPointerUp);
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(host);
    this.resize();
  }

  dispose(): void {
    this.resizeObserver.disconnect();
    this.controls.dispose();
    for (const view of this.bodies.values()) this.disposeBody(view);
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  // ---- scene content ---------------------------------------------------------
  setMeshes(meshes: Record<string, ParsedMesh>): void {
    for (const [name, view] of this.bodies) {
      const next = meshes[name];
      if (!next || next.header.key !== view.mesh.header.key) {
        this.disposeBody(view);
        this.bodies.delete(name);
      }
    }
    let index = 0;
    for (const [name, mesh] of Object.entries(meshes)) {
      if (!this.bodies.has(name)) this.bodies.set(name, this.createBody(name, mesh, index));
      index += 1;
    }
    this.applyTint();
    if (!this.fitted && this.bodies.size > 0) {
      this.fit();
      this.fitted = true;
    }
    this.requestRender();
  }

  private createBody(name: string, mesh: ParsedMesh, index: number): BodyView {
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new BufferAttribute(mesh.positions, 3));
    geometry.setAttribute("normal", new BufferAttribute(mesh.normals, 3));
    geometry.setIndex(new BufferAttribute(mesh.indices, 1));
    // indirect: the BVH must not reorder the index buffer, or triangle ids stop matching the
    // frame's face ranges (and the shared typed array would be mutated)
    (geometry as unknown as { computeBoundsTree(options: { indirect: boolean }): void }).computeBoundsTree({
      indirect: true,
    });
    const material = new MeshStandardMaterial({
      color: PALETTE[index % PALETTE.length],
      roughness: 0.6,
      metalness: 0.05,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
      clippingPlanes: [],
    });
    const solid = new Mesh(geometry, material);
    solid.name = name;

    const edgeGeometry = new BufferGeometry();
    edgeGeometry.setAttribute(
      "position",
      new BufferAttribute(polylinesToSegments(mesh.header.edges, mesh.edgePositions), 3),
    );
    const edges = new LineSegments(edgeGeometry, new LineBasicMaterial({ color: 0x0d1014, clippingPlanes: [] }));

    const edgeLengths = new Map<number, number>();
    for (const [edge, first, count] of mesh.header.edges) {
      let length = 0;
      for (let i = 0; i < count - 1; i++) {
        const a = new Vector3().fromArray(mesh.edgePositions, (first + i) * 3);
        const b = new Vector3().fromArray(mesh.edgePositions, (first + i + 1) * 3);
        length += a.distanceTo(b);
      }
      edgeLengths.set(edge, length);
    }

    const group = new Group();
    group.add(solid, edges);
    this.scene.add(group);
    return { name, mesh, group, solid, edges, edgeLengths };
  }

  private disposeBody(view: BodyView): void {
    (view.solid.geometry as unknown as { disposeBoundsTree(): void }).disposeBoundsTree();
    view.solid.geometry.dispose();
    (view.solid.material as MeshStandardMaterial).dispose();
    view.edges.geometry.dispose();
    (view.edges.material as LineBasicMaterial).dispose();
    this.scene.remove(view.group);
  }

  /** Subtle tint for bodies the AI changed and the owner has not seen yet. */
  setFreshBodies(names: Set<string>): void {
    this.fresh = names;
    this.applyTint();
    this.requestRender();
  }

  private applyTint(): void {
    for (const [name, view] of this.bodies) {
      const material = view.solid.material as MeshStandardMaterial;
      material.emissive = new Color(this.fresh.has(name) ? FRESH_EMISSIVE : 0x000000);
      material.emissiveIntensity = this.fresh.has(name) ? 0.35 : 0;
    }
  }

  setFilter(filter: SelectFilter): void {
    this.filter = filter;
  }

  // ---- selection highlight --------------------------------------------------------
  setSelection(selection: Selection, measured: { body: string; face: number }[] = []): void {
    for (const child of [...this.overlay.children]) {
      this.overlay.remove(child);
      if (child instanceof Mesh || child instanceof LineSegments) child.geometry.dispose();
    }
    const faces = selection.kind === "face" ? [{ body: selection.body, face: selection.face }] : [];
    for (const item of [...faces, ...measured]) this.highlightFace(item.body, item.face);
    if (selection.kind === "edge") this.highlightEdge(selection.body, selection.edge);
    if (selection.kind === "body") this.highlightBody(selection.body);
    this.requestRender();
  }

  private highlightFace(body: string, face: number): void {
    const view = this.bodies.get(body);
    const range = view?.mesh.header.faces.find(([id]) => id === face);
    if (!view || !range) return;
    const [, start, count] = range;
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", view.solid.geometry.getAttribute("position"));
    geometry.setIndex(new BufferAttribute(view.mesh.indices.subarray(start * 3, (start + count) * 3), 1));
    const material = new MeshStandardMaterial({
      color: SELECT_COLOR,
      emissive: SELECT_COLOR,
      emissiveIntensity: 0.6,
      transparent: true,
      opacity: 0.75,
      polygonOffset: true,
      polygonOffsetFactor: -2,
      polygonOffsetUnits: -2,
      side: DoubleSide,
      depthWrite: false,
      clippingPlanes: this.clippingPlanes(),
    });
    const mesh = new Mesh(geometry, material);
    mesh.name = "selection";
    this.overlay.add(mesh);
  }

  private highlightEdge(body: string, edge: number): void {
    const view = this.bodies.get(body);
    const range = view?.mesh.header.edges.find(([id]) => id === edge);
    if (!view || !range) return;
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new BufferAttribute(polylinesToSegments([range], view.mesh.edgePositions), 3));
    const line = new LineSegments(geometry, new LineBasicMaterial({ color: SELECT_COLOR, depthTest: false }));
    line.renderOrder = 10;
    this.overlay.add(line);
  }

  private highlightBody(body: string): void {
    const view = this.bodies.get(body);
    if (!view) return;
    const material = new MeshStandardMaterial({
      color: SELECT_COLOR,
      transparent: true,
      opacity: 0.25,
      depthWrite: false,
      clippingPlanes: this.clippingPlanes(),
    });
    const mesh = new Mesh(view.solid.geometry.clone(), material);
    this.overlay.add(mesh);
  }

  // ---- section view ---------------------------------------------------------------------
  setSection(axis: SectionAxis, offset: number): void {
    const normals: Record<string, [number, number, number]> = { x: [-1, 0, 0], y: [0, -1, 0], z: [0, 0, -1] };
    const planes = this.clippingPlanes(axis);
    if (axis !== "off") {
      const n = normals[axis] as [number, number, number];
      this.clip.normal.set(...n);
      this.clip.constant = offset; // keep the half with coordinate <= offset
    }
    for (const view of this.bodies.values()) {
      const solid = view.solid.material as MeshStandardMaterial;
      solid.clippingPlanes = planes;
      solid.side = axis === "off" ? 0 : DoubleSide;
      solid.needsUpdate = true;
      (view.edges.material as LineBasicMaterial).clippingPlanes = planes;
    }
    this.requestRender();
  }

  private sectionActive = false;
  private clippingPlanes(axis?: SectionAxis): Plane[] {
    if (axis !== undefined) this.sectionActive = axis !== "off";
    return this.sectionActive ? [this.clip] : [];
  }

  /** World bounds of everything shown (for the section slider range and fit). */
  bounds(): { min: [number, number, number]; max: [number, number, number] } | null {
    const box = new Box3();
    for (const view of this.bodies.values()) box.expandByObject(view.solid);
    if (box.isEmpty()) return null;
    return { min: box.min.toArray() as [number, number, number], max: box.max.toArray() as [number, number, number] };
  }

  // ---- camera ----------------------------------------------------------------------------
  fit(): void {
    this.lookFrom(VIEW_DIRECTIONS.iso as [number, number, number]);
  }

  lookFrom(direction: [number, number, number]): void {
    const bounds = this.bounds();
    const box = new Box3();
    if (bounds) box.set(new Vector3(...bounds.min), new Vector3(...bounds.max));
    else box.set(new Vector3(-20, -20, -20), new Vector3(20, 20, 20));
    const center = box.getCenter(new Vector3());
    const radius = Math.max(box.getSize(new Vector3()).length() / 2, 1);
    const distance = radius / Math.sin((this.camera.fov * Math.PI) / 360) * 1.05;
    const dir = new Vector3(...direction).normalize();
    this.camera.position.copy(center).addScaledVector(dir, distance);
    this.camera.near = Math.max(distance / 1000, 0.01);
    this.camera.far = distance * 20;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(center);
    this.controls.update();
    this.requestRender();
  }

  focusBody(name: string): void {
    const view = this.bodies.get(name);
    if (!view) return;
    const box = new Box3().setFromObject(view.solid);
    const center = box.getCenter(new Vector3());
    const offset = this.camera.position.clone().sub(this.controls.target);
    this.controls.target.copy(center);
    this.camera.position.copy(center).add(offset);
    this.controls.update();
    this.requestRender();
  }

  // ---- picking -----------------------------------------------------------------------------
  private readonly onPointerDown = (event: PointerEvent): void => {
    this.pointerStart = new Vector2(event.clientX, event.clientY);
  };

  private readonly onPointerUp = (event: PointerEvent): void => {
    const start = this.pointerStart;
    this.pointerStart = null;
    if (!start || start.distanceTo(new Vector2(event.clientX, event.clientY)) > CLICK_SLOP_PX) return; // an orbit drag
    this.pick(event.clientX, event.clientY);
  };

  /** Raycast at client coordinates and report through the handlers. Exposed for tests. */
  pick(clientX: number, clientY: number): void {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const solids = [...this.bodies.values()].map((v) => v.solid);
    const hit = this.raycaster.intersectObjects(solids, false).find((h) => this.visibleThroughSection(h.point));

    if (this.filter === "edge") {
      const picked = this.pickEdge(hit?.distance ?? Infinity);
      if (picked) this.handlers.edge(picked.body, picked.edge, picked.length);
      else this.handlers.none();
      return;
    }
    if (!hit || hit.faceIndex === undefined || hit.faceIndex === null) {
      this.handlers.none();
      return;
    }
    const view = this.bodies.get(hit.object.name);
    if (!view) return;
    if (this.filter === "body") {
      this.handlers.body(view.name);
      return;
    }
    const face = faceOfTriangle(view.mesh.header.faces, hit.faceIndex);
    if (face !== null) this.handlers.face(view.name, face);
  }

  private visibleThroughSection(point: Vector3): boolean {
    return !this.sectionActive || this.clip.distanceToPoint(point) >= 0;
  }

  private pickEdge(surfaceDistance: number): { body: string; edge: number; length: number } | null {
    const distance = this.camera.position.distanceTo(this.controls.target);
    this.raycaster.params.Line = { threshold: Math.max(distance * 0.008, 0.05) };
    let best: { body: string; edge: number; length: number; at: number } | null = null;
    for (const view of this.bodies.values()) {
      for (const hit of this.raycaster.intersectObject(view.edges, false)) {
        if (hit.distance > surfaceDistance + distance * 0.01 || hit.index === undefined) continue; // hidden edge
        const edge = edgeOfSegment(view.mesh.header.edges, Math.floor(hit.index / 2));
        if (edge !== null && (!best || hit.distance < best.at)) {
          best = { body: view.name, edge, length: view.edgeLengths.get(edge) ?? 0, at: hit.distance };
        }
      }
    }
    return best;
  }

  /** Client (viewport) coordinates of a world point; lets tests click on known geometry. */
  screenOf(x: number, y: number, z: number): { x: number; y: number } {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const p = new Vector3(x, y, z).project(this.camera);
    return { x: rect.left + ((p.x + 1) / 2) * rect.width, y: rect.top + ((1 - p.y) / 2) * rect.height };
  }

  stats(): { bodies: number; triangles: number; renders: number } {
    let triangles = 0;
    for (const v of this.bodies.values()) triangles += v.mesh.header.triangles;
    return { bodies: this.bodies.size, triangles, renders: this.renders };
  }

  // ---- render on demand --------------------------------------------------------------------------
  requestRender(): void {
    if (this.frameRequested) return;
    this.frameRequested = true;
    requestAnimationFrame(() => {
      this.frameRequested = false;
      this.renderer.render(this.scene, this.camera);
      this.renders += 1;
    });
  }

  private resize(): void {
    const width = Math.max(this.host.clientWidth, 1);
    const height = Math.max(this.host.clientHeight, 1);
    this.renderer.setSize(width, height, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }
}

export type { Object3D };
