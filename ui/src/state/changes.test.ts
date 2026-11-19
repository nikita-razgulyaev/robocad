import { describe, expect, it } from "vitest";
import type { BodyRow, JournalEntry } from "../protocol/types";
import { applyEntries, bodyIsFresh, groupBySteps, markSeen, refreshDelay } from "./changes";

const entry = (rev: number, actor: string, affected: string[], step: string | null = null): JournalEntry => ({
  rev, actor, step, command: "x", changes: [`~${affected[0]}`], affected,
});

describe("change markers", () => {
  it("marks only what the AI touched, never the owner's own edits", () => {
    const fresh = applyEntries({}, [entry(1, "ai:a", ["f1"]), entry(2, "human", ["param:w"]), entry(3, "ai:a", ["f2"])]);
    expect(fresh).toEqual({ f1: 1, f2: 3 });
  });

  it("clears on seen and keeps the rest", () => {
    expect(markSeen({ f1: 1, f2: 3 }, "f1")).toEqual({ f2: 3 });
    const same = { f1: 1 };
    expect(markSeen(same, "zzz")).toBe(same);
  });

  it("tints a body when its feature is fresh", () => {
    const body = { feature: "f2" } as BodyRow;
    expect(bodyIsFresh({ f2: 5 }, body)).toBe(true);
    expect(bodyIsFresh({ f1: 5 }, body)).toBe(false);
  });

  it("refreshes agent batches immediately and coalesces human edits", () => {
    expect(refreshDelay([entry(1, "ai:a", ["f1"])])).toBe(0);
    expect(refreshDelay([entry(1, "human", ["f1"]), entry(2, "ai:a", ["f1"])])).toBe(0);
    expect(refreshDelay([entry(1, "human", ["f1"])])).toBe(500);
  });

  it("groups consecutive entries of one named step", () => {
    const groups = groupBySteps([
      entry(1, "ai:a", ["f1"], "Bracket"),
      entry(2, "ai:a", ["f2"], "Bracket"),
      entry(3, "human", ["param:w"]),
      entry(4, "human", ["param:h"]),
    ]);
    expect(groups.map((g) => [g.step, g.entries.length])).toEqual([["Bracket", 2], [null, 1], [null, 1]]);
  });
});
