import { groupBySteps, isAi } from "../state/changes";
import { useStore } from "../state/store";

/** Features in order; those created inside an AI step sit under the step's name. */
export function Timeline() {
  const tree = useStore((s) => s.tree);
  const log = useStore((s) => s.log);
  const selection = useStore((s) => s.selection);
  const select = useStore((s) => s.select);
  const stepOf = new Map<string, string>();
  for (const group of groupBySteps(log)) {
    if (!group.step) continue;
    for (const entry of group.entries) for (const id of entry.affected) if (!stepOf.has(id)) stepOf.set(id, group.step);
  }
  const features = tree?.parts.flatMap((p) => p.features) ?? [];
  const chips: { step: string | null; items: typeof features }[] = [];
  for (const feature of features) {
    const step = stepOf.get(feature.id) ?? null;
    const last = chips[chips.length - 1];
    if (last && last.step === step && step !== null) last.items.push(feature);
    else chips.push({ step, items: [feature] });
  }
  return (
    <div className="flex items-stretch gap-2 px-2 py-1 overflow-x-auto h-[58px] bg-neutral-950" data-testid="timeline">
      {chips.length === 0 && <span className="text-neutral-500 self-center">Timeline is empty</span>}
      {chips.map((chip, i) => (
        <div key={i} className={`flex flex-col ${chip.step ? "border border-blue-700/60 rounded px-1" : ""}`}>
          {chip.step && <span className="text-[10px] text-blue-300" data-testid="step-label">{chip.step}</span>}
          <div className="flex gap-1">
            {chip.items.map((f) => (
              <button
                key={f.id}
                data-testid={`chip-${f.id}`}
                className={`btn text-xs ${selection.kind === "feature" && selection.id === f.id ? "btn-on" : ""} ${f.state === "error" || f.state === "suspended" ? "border-red-600" : ""}`}
                onClick={() => select({ kind: "feature", id: f.id })}
                title={f.line}
              >
                {f.id} {f.type}
                {isAi(log.find((e) => e.affected.includes(f.id))?.actor ?? "") ? " ✦" : ""}
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
