import type { FeatureRow } from "../protocol/types";
import { useStore } from "../state/store";

function Marks({ locked, state, fresh }: { locked: boolean; state?: FeatureRow["state"]; fresh: boolean }) {
  return (
    <span className="ml-auto flex gap-1 text-[11px]">
      {fresh && <span className="dot-new" data-testid="fresh-dot" title="changed by AI, not seen yet" />}
      {locked && <span title="human_owned (AI cannot edit)">🔒</span>}
      {(state === "error" || state === "suspended") && <span className="text-red-400" title={state}>⚠</span>}
    </span>
  );
}

export function Browser() {
  const tree = useStore((s) => s.tree);
  const fresh = useStore((s) => s.fresh);
  const selection = useStore((s) => s.selection);
  const { select, markSeen, focusBody } = useStore.getState();
  if (!tree) return <div className="p-2 text-neutral-500">No project loaded</div>;

  const row = (active: boolean) =>
    `flex items-center gap-1 px-2 py-0.5 cursor-pointer hover:bg-neutral-800 ${active ? "bg-neutral-700" : ""}`;

  return (
    <div data-testid="browser">
      <div className="panel-title">Browser</div>
      <div className="px-2 py-1 text-neutral-400">Parameters</div>
      {tree.params.map((p) => {
        const id = `param:${p.name}`;
        return (
          <div
            key={p.name}
            className={row(selection.kind === "param" && selection.name === p.name)}
            data-testid={`param-${p.name}`}
            onMouseEnter={() => markSeen(id)}
            onClick={() => select({ kind: "param", name: p.name })}
          >
            <span>{p.name}</span>
            <span className="text-neutral-500">= {p.value ?? "?"}</span>
            <Marks locked={p.locked} fresh={id in fresh} />
          </div>
        );
      })}
      {tree.parts.map((part) => (
        <div key={part.id}>
          <div className="px-2 py-1 mt-1 text-neutral-400">{part.name}</div>
          {part.bodies.map((body) => (
            <div
              key={body.id}
              className={row(selection.kind === "body" && selection.body === body.name)}
              data-testid={`body-${body.name}`}
              onMouseEnter={() => markSeen(body.feature)}
              onClick={() => {
                select({ kind: "body", body: body.name });
                focusBody(body.name);
              }}
            >
              <span>▣ {body.name}</span>
              <Marks locked={body.locked} state={body.valid ? "ok" : "error"} fresh={body.feature in fresh} />
            </div>
          ))}
          {part.features.map((feature) => (
            <div
              key={feature.id}
              className={`${row(selection.kind === "feature" && selection.id === feature.id)} pl-5`}
              data-testid={`feature-${feature.id}`}
              onMouseEnter={() => markSeen(feature.id)}
              onClick={() => select({ kind: "feature", id: feature.id })}
            >
              <span className={feature.suppressed ? "line-through text-neutral-500" : ""}>
                {feature.id} {feature.type}
              </span>
              <span className="text-neutral-500 truncate">{feature.name}</span>
              <Marks locked={feature.locked} state={feature.state} fresh={feature.id in fresh} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}
