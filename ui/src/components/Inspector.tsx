import { useState } from "react";
import { useStore } from "../state/store";

function ParamRowEditor({ name, expr, value, locked }: { name: string; expr: string; value: number | null; locked: boolean }) {
  const [draft, setDraft] = useState(expr);
  const setParam = useStore((s) => s.setParam);
  const setLock = useStore((s) => s.setLock);
  const commit = () => {
    if (draft.trim() && draft !== expr) void setParam(name, draft.trim());
  };
  return (
    <tr>
      <td className="pr-2">{name}</td>
      <td>
        <input
          data-testid={`param-input-${name}`}
          className="w-28 bg-neutral-800 border border-neutral-700 rounded px-1"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
      </td>
      <td className="px-2 text-neutral-400">{value ?? "?"}</td>
      <td>
        <button className="btn text-xs" title={locked ? "Unlock (AI may edit)" : "Lock as human_owned"} onClick={() => void setLock(name, !locked)}>
          {locked ? "🔒" : "🔓"}
        </button>
      </td>
    </tr>
  );
}

export function Inspector() {
  const tree = useStore((s) => s.tree);
  const selection = useStore((s) => s.selection);
  const setLock = useStore((s) => s.setLock);
  const feature = selection.kind === "feature" ? tree?.parts.flatMap((p) => p.features).find((f) => f.id === selection.id) : undefined;
  const body = selection.kind === "body" ? tree?.parts.flatMap((p) => p.bodies).find((b) => b.name === selection.body) : undefined;

  return (
    <div data-testid="inspector">
      <div className="panel-title">Inspector</div>
      <div className="p-2 space-y-1" data-testid="selection-info">
        {selection.kind === "none" && <span className="text-neutral-500">Nothing selected</span>}
        {selection.kind === "face" && (
          <>
            <div>Face of <b>{selection.body}</b></div>
            <div data-testid="face-desc">{selection.desc ?? "…"}</div>
            {selection.handle && <div className="text-neutral-500">handle {selection.handle} (valid for this rev)</div>}
          </>
        )}
        {selection.kind === "edge" && (
          <div data-testid="edge-desc">Edge #{selection.edge} of <b>{selection.body}</b>, length {selection.length.toFixed(3)} mm</div>
        )}
        {body && (
          <>
            <div>Body <b>{body.name}</b> ({body.id})</div>
            <div>volume {body.volume?.toFixed(2) ?? "?"} mm³</div>
            <div>bbox {body.bbox[1].map((v, i) => (v - (body.bbox[0][i] ?? 0)).toFixed(1)).join(" × ")} mm</div>
            <button className="btn text-xs" onClick={() => void setLock(body.name, !body.locked)}>{body.locked ? "🔒 unlock" : "🔓 lock"}</button>
          </>
        )}
        {feature && (
          <>
            <div data-testid="feature-line">{feature.line}</div>
            {feature.error && <div className="text-red-400">{feature.error.code}: {feature.error.detail}</div>}
            {feature.warnings.map((w) => <div key={w} className="text-amber-400">{w}</div>)}
            <button className="btn text-xs" onClick={() => void setLock(feature.id, !feature.locked)}>{feature.locked ? "🔒 unlock" : "🔓 lock"}</button>
          </>
        )}
        {selection.kind === "param" && <span className="text-neutral-400">Edit it in the table below.</span>}
      </div>
      <div className="panel-title">Parameters</div>
      <table className="m-2 text-xs" data-testid="param-table">
        <tbody>
          {tree?.params.map((p) => (
            <ParamRowEditor key={`${p.name}:${p.expr}`} name={p.name} expr={p.expr} value={p.value} locked={p.locked} />
          ))}
        </tbody>
      </table>
      {tree?.param_error && <div className="px-2 text-red-400">{tree.param_error}</div>}
    </div>
  );
}
