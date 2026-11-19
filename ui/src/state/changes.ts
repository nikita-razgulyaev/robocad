import type { BodyRow, JournalEntry } from "../protocol/types";

/** id (f2, param:plate_w, ref:...) -> rev at which the AI last changed it. */
export type Fresh = Record<string, number>;

export const HUMAN = "human";
export const HUMAN_COALESCE_MS = 500;

/** Items the AI added/changed get a marker until the owner has seen them. Own edits don't. */
export function applyEntries(fresh: Fresh, entries: JournalEntry[]): Fresh {
  const next = { ...fresh };
  for (const entry of entries) {
    if (entry.actor === HUMAN) continue;
    for (const id of entry.affected) next[id] = entry.rev;
  }
  return next;
}

export function markSeen(fresh: Fresh, id: string): Fresh {
  if (!(id in fresh)) return fresh;
  const { [id]: _removed, ...rest } = fresh;
  return rest;
}

export function bodyIsFresh(fresh: Fresh, body: BodyRow): boolean {
  return body.feature in fresh;
}

/** Agent steps refresh the view at once (batched at step end); human edits are coalesced. */
export function refreshDelay(entries: JournalEntry[]): number {
  return entries.some((entry) => entry.actor !== HUMAN) ? 0 : HUMAN_COALESCE_MS;
}

/** Group journal entries by step title for the activity log / timeline. */
export interface LogGroup {
  step: string | null;
  actor: string;
  entries: JournalEntry[];
}

export function groupBySteps(entries: JournalEntry[]): LogGroup[] {
  const groups: LogGroup[] = [];
  for (const entry of entries) {
    const last = groups[groups.length - 1];
    if (last && last.step !== null && last.step === entry.step && last.actor === entry.actor) {
      last.entries.push(entry);
    } else {
      groups.push({ step: entry.step, actor: entry.actor, entries: [entry] });
    }
  }
  return groups;
}

export function isAi(actor: string): boolean {
  return actor.startsWith("ai");
}
