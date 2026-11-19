import { useEffect, useRef, useState } from "react";
import { bodyIsFresh } from "../state/changes";
import { useStore, type SectionAxis, type SelectFilter } from "../state/store";
import { VIEW_DIRECTIONS, ViewportController } from "../viewport/ViewportController";

declare global {
  interface Window {
    __robocad?: { viewport: ViewportController | null; store: typeof useStore };
  }
}

const VIEW_BUTTONS = ["iso", "top", "front", "right", "back", "left", "bottom"] as const;

export function ViewportPanel() {
  const host = useRef<HTMLDivElement>(null);
  const [controller, setController] = useState<ViewportController | null>(null);
  const meshes = useStore((s) => s.meshes);
  const tree = useStore((s) => s.tree);
  const fresh = useStore((s) => s.fresh);
  const selection = useStore((s) => s.selection);
  const filter = useStore((s) => s.filter);
  const measureMode = useStore((s) => s.measureMode);
  const measureFaces = useStore((s) => s.measureFaces);
  const measureText = useStore((s) => s.measureText);
  const section = useStore((s) => s.section);
  const focusRequest = useStore((s) => s.focusRequest);
  const { setFilter, setMeasureMode, setSection } = useStore.getState();

  useEffect(() => {
    if (!host.current) return;
    const { selectFace, select } = useStore.getState();
    const created = new ViewportController(host.current, {
      face: (body, face) => void selectFace(body, face),
      edge: (body, edge, length) => select({ kind: "edge", body, edge, length }),
      body: (body) => select({ kind: "body", body }),
      none: () => select({ kind: "none" }),
    });
    setController(created);
    window.__robocad = { viewport: created, store: useStore };
    return () => {
      created.dispose();
      window.__robocad = undefined;
    };
  }, []);

  useEffect(() => controller?.setMeshes(meshes), [controller, meshes]);
  useEffect(() => controller?.setFilter(filter), [controller, filter]);
  useEffect(() => {
    if (!controller || !tree) return;
    const names = new Set(
      tree.parts.flatMap((p) => p.bodies).filter((b) => bodyIsFresh(fresh, b)).map((b) => b.name),
    );
    controller.setFreshBodies(names);
  }, [controller, tree, fresh]);
  useEffect(() => {
    controller?.setSelection(
      selection,
      measureFaces.map((f) => ({ body: f.body, face: f.face })),
    );
  }, [controller, selection, measureFaces]);
  useEffect(() => controller?.setSection(section.axis, section.offset), [controller, section, meshes]);
  useEffect(() => {
    if (controller && focusRequest) controller.focusBody(focusRequest.body);
  }, [controller, focusRequest]);

  const bounds = controller?.bounds() ?? null;
  const axisIndex = section.axis === "x" ? 0 : section.axis === "y" ? 1 : 2;
  const low = bounds ? bounds.min[axisIndex] ?? 0 : 0;
  const high = bounds ? bounds.max[axisIndex] ?? 1 : 1;

  return (
    <div className="absolute inset-0" data-testid="viewport">
      <div ref={host} className="absolute inset-0" data-testid="canvas-host" />
      <div className="absolute top-2 left-2 flex flex-wrap gap-1 max-w-[70%]" data-testid="view-controls">
        {VIEW_BUTTONS.map((view) => (
          <button key={view} className="btn text-xs" onClick={() => controller?.lookFrom(VIEW_DIRECTIONS[view] as [number, number, number])}>
            {view}
          </button>
        ))}
        <button className="btn text-xs" onClick={() => controller?.fit()}>fit</button>
      </div>
      <div className="absolute top-2 right-2 flex gap-1 items-center bg-neutral-900/80 rounded p-1">
        <span className="text-neutral-400 text-xs">select</span>
        {(["face", "edge", "body"] as SelectFilter[]).map((f) => (
          <button key={f} data-testid={`filter-${f}`} className={`btn text-xs ${filter === f ? "btn-on" : ""}`} onClick={() => setFilter(f)}>
            {f}
          </button>
        ))}
        <button data-testid="measure" className={`btn text-xs ${measureMode ? "btn-on" : ""}`} onClick={() => setMeasureMode(!measureMode)}>
          measure
        </button>
        <select
          data-testid="section-axis"
          className="btn text-xs"
          value={section.axis}
          onChange={(e) => {
            const axis = e.target.value as SectionAxis;
            const b = controller?.bounds();
            const index = axis === "x" ? 0 : axis === "y" ? 1 : 2;
            setSection(axis, b ? (b.min[index] ?? 0) + ((b.max[index] ?? 0) - (b.min[index] ?? 0)) / 2 : 0);
          }}
        >
          <option value="off">section: off</option>
          <option value="x">section X</option>
          <option value="y">section Y</option>
          <option value="z">section Z</option>
        </select>
        {section.axis !== "off" && (
          <input
            data-testid="section-offset"
            type="range"
            min={low}
            max={high}
            step={(high - low) / 100 || 0.1}
            value={section.offset}
            onChange={(e) => setSection(section.axis, Number(e.target.value))}
          />
        )}
      </div>
      {measureMode && (
        <div className="absolute bottom-2 left-2 bg-neutral-900/90 rounded px-2 py-1" data-testid="measure-readout">
          {measureText ?? `Pick two faces (${measureFaces.length}/2)`}
        </div>
      )}
    </div>
  );
}
