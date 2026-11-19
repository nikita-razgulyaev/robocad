import { useStore } from "../state/store";

const TABS = [
  { id: "solid", label: "Solid", enabled: true, why: "" },
  { id: "sketch", label: "Sketch", enabled: false, why: "Sketch editor arrives in Phase 3" },
  { id: "assembly", label: "Assembly", enabled: false, why: "Assemblies arrive in Phase 5" },
  { id: "inspect", label: "Inspect", enabled: true, why: "" },
];

export function Toolbar() {
  const header = useStore((s) => s.header);
  const connected = useStore((s) => s.connected);
  const name = useStore((s) => s.tree?.name ?? "—");
  const { undo, save, openProject } = useStore.getState();
  return (
    <div className="flex items-center gap-2 px-2 py-1 border-b border-neutral-800 bg-neutral-950">
      <strong className="mr-2">RoboCAD</strong>
      {TABS.map((tab) => (
        <button key={tab.id} className={`btn ${tab.id === "solid" ? "btn-on" : ""}`} disabled={!tab.enabled} title={tab.why}>
          {tab.label}
        </button>
      ))}
      <span className="mx-2 text-neutral-600">|</span>
      <button className="btn" onClick={() => void undo()} data-testid="undo">Undo</button>
      <button className="btn" disabled title="Redo is not implemented yet">Redo</button>
      <button className="btn" onClick={() => void save()} data-testid="save">Save</button>
      <button
        className="btn"
        onClick={() => {
          const path = window.prompt("Project folder or .rcad path");
          if (path) void openProject(path);
        }}
      >
        Open…
      </button>
      <span className="ml-auto text-neutral-400" data-testid="project-name">{name}</span>
      <span data-testid="rev" className="text-neutral-400">rev {header.rev}</span>
      <span data-testid="conn" className={connected ? "text-green-400" : "text-red-400"}>
        {connected ? "● connected" : "○ offline"}
      </span>
    </div>
  );
}
