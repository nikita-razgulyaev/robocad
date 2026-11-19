import { useState } from "react";
import { groupBySteps, isAi } from "../state/changes";
import { useStore } from "../state/store";

export function AiPanel() {
  const header = useStore((s) => s.header);
  const log = useStore((s) => s.log);
  const decisions = useStore((s) => s.decisions);
  const tree = useStore((s) => s.tree);
  const showChanges = useStore((s) => s.showChanges);
  const changesText = useStore((s) => s.changesText);
  const fresh = useStore((s) => s.fresh);
  const { stop, resume, say, answerDecision, markAllSeen, toggleChanges, select, focusBody } = useStore.getState();
  const [text, setText] = useState("");
  const pending = decisions.filter((d) => d.status === "pending");
  const failing = tree?.parts.flatMap((p) => p.features).filter((f) => f.state === "error" || f.state === "suspended") ?? [];
  const groups = groupBySteps(log.filter((e) => isAi(e.actor) || e.actor === "human"));

  return (
    <div className="flex flex-col h-full" data-testid="ai-panel">
      <div className="panel-title flex items-center gap-2">
        <span>AI panel</span>
        <span data-testid="header-msgs" className="text-neutral-500">msgs {header.msgs}</span>
        <span data-testid="header-warn" className="text-amber-400">warn {header.warn}</span>
        {header.stop ? (
          <button data-testid="resume" className="btn btn-on ml-auto" onClick={() => void resume()}>Resume</button>
        ) : (
          <button data-testid="stop" className="btn ml-auto border-red-600 text-red-300" onClick={() => void stop()}>■ Stop</button>
        )}
      </div>
      {header.stop && <div data-testid="stopped-banner" className="px-2 py-1 bg-red-950 text-red-300">AI stopped — its model commands are rejected until Resume.</div>}

      <div className="flex-1 min-h-0 overflow-auto px-2 py-1 text-xs" data-testid="activity-log">
        {groups.length === 0 && <div className="text-neutral-500">No activity yet</div>}
        {groups.map((group, i) => (
          <div key={i} className="mb-1">
            {group.step && <div className="text-blue-300">▸ {group.step} ({group.actor})</div>}
            {group.entries.map((entry) =>
              entry.changes.map((line, j) => (
                <div key={`${entry.rev}-${j}`} className={isAi(entry.actor) ? "" : "text-neutral-400"}>
                  <span className="text-neutral-600">r{entry.rev}</span> {line}{" "}
                  {!isAi(entry.actor) && <span className="text-neutral-600">(you)</span>}
                </div>
              )),
            )}
          </div>
        ))}
      </div>

      {pending.length > 0 && (
        <div className="border-t border-neutral-800 px-2 py-1" data-testid="decisions">
          <div className="text-[11px] uppercase text-neutral-400">Questions</div>
          {pending.map((d) => (
            <div key={d.id} className="mb-1">
              <div>{d.topic} <span className="text-neutral-500">(default {d.default ?? "none"})</span></div>
              <div className="flex flex-wrap gap-1">
                {d.options.map((o) => (
                  <button key={o.id} data-testid={`answer-${d.id}-${o.id}`} className="btn text-xs" title={`${o.pros} / ${o.cons}`} onClick={() => void answerDecision(d.id, o.id)}>
                    {o.label}{o.recommended ? " ★" : ""}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {(failing.length > 0 || (tree?.warnings.length ?? 0) > 0) && (
        <div className="border-t border-neutral-800 px-2 py-1 text-xs max-h-24 overflow-auto" data-testid="warnings">
          <div className="text-[11px] uppercase text-neutral-400">Warnings</div>
          {tree?.warnings.map((w) => <div key={w} className="text-amber-400">{w}</div>)}
          {failing.map((f) => (
            <button key={f.id} className="block text-left text-red-400 hover:underline" onClick={() => { select({ kind: "feature", id: f.id }); const b = tree?.parts.flatMap((p) => p.bodies).find((x) => x.feature === f.id); if (b) focusBody(b.name); }}>
              {f.id} {f.type}: {f.error?.code ?? f.state}
            </button>
          ))}
        </div>
      )}

      {showChanges && (
        <pre className="border-t border-neutral-800 px-2 py-1 text-xs max-h-28 overflow-auto" data-testid="changes-list">{changesText.join("\n")}</pre>
      )}

      <div className="border-t border-neutral-800 p-2 flex flex-col gap-1">
        <div className="flex gap-1">
          <button data-testid="changes-toggle" className={`btn text-xs ${showChanges ? "btn-on" : ""}`} onClick={() => void toggleChanges()}>Changes</button>
          <button data-testid="mark-seen" className="btn text-xs" disabled={Object.keys(fresh).length === 0} onClick={markAllSeen}>Mark all seen</button>
        </div>
        <form
          className="flex gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            void say(text);
            setText("");
          }}
        >
          <input data-testid="say-input" className="flex-1 bg-neutral-800 border border-neutral-700 rounded px-2 py-1" placeholder="Say to AI…" value={text} onChange={(e) => setText(e.target.value)} />
          <button data-testid="say-send" className="btn" type="submit">Send</button>
        </form>
      </div>
    </div>
  );
}
