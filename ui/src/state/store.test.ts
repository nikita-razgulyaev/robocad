import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RpcClient } from "../protocol/client";
import { RpcError, type JournalEntry, type RpcResult } from "../protocol/types";
import { useStore } from "./store";

type Handler = (params: Record<string, unknown>) => Partial<RpcResult> | Error;

function fakeClient(handlers: Record<string, Handler>) {
  const calls: { method: string; params: Record<string, unknown> }[] = [];
  const client = {
    onEvent: () => {},
    onStatus: () => {},
    onHeader: () => {},
    call: async (method: string, params: Record<string, unknown> = {}) => {
      calls.push({ method, params });
      const out = handlers[method]?.(params) ?? { text: "" };
      if (out instanceof Error) throw out;
      return { text: "", header: null, frame: null, ...out } as RpcResult;
    },
  };
  return { client: client as unknown as RpcClient, calls };
}

const emptyTree = { rev: 1, name: "t", params: [], parts: [], names: [], warnings: [], param_error: null };
const journalEntry = (rev: number, actor: string): JournalEntry => ({
  rev, actor, step: "S", command: "feature.hole", changes: ["+f3 hole"], affected: ["f3"],
});

beforeEach(() => {
  vi.useFakeTimers();
  useStore.setState({ fresh: {}, log: [], toast: null, tree: null, header: { rev: 0, stop: false, msgs: 0, warn: 0, dec: 0 } });
});
afterEach(() => vi.useRealTimers());

describe("store", () => {
  const handlers = {
    "scene.tree": () => ({ data: emptyTree }),
    "decision.list": () => ({ data: { items: [] } }),
    "changes.since": () => ({ data: { entries: [] } }),
  };

  it("refreshes at once after an agent event and marks the touched items", async () => {
    const { client, calls } = fakeClient(handlers);
    useStore.getState().attach(client);
    const header = { rev: 4, stop: false, msgs: 0, warn: 0, dec: 0 };
    useStore.getState().handleEvent({ method: "event.changed", params: { rev: 4, header, entries: [journalEntry(4, "ai:claude")] } });
    expect(useStore.getState().fresh).toEqual({ f3: 4 });
    await vi.advanceTimersByTimeAsync(0);
    expect(calls.some((c) => c.method === "scene.tree")).toBe(true);
    expect(useStore.getState().log).toHaveLength(1);
  });

  it("coalesces human edits for 500 ms and does not mark them as AI changes", async () => {
    const { client, calls } = fakeClient(handlers);
    useStore.getState().attach(client);
    const header = { rev: 5, stop: false, msgs: 0, warn: 0, dec: 0 };
    for (let i = 0; i < 3; i++) {
      useStore.getState().handleEvent({ method: "event.changed", params: { rev: 5, header, entries: [journalEntry(5 + i, "human")] } });
    }
    await vi.advanceTimersByTimeAsync(499);
    expect(calls.filter((c) => c.method === "scene.tree")).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(2);
    expect(calls.filter((c) => c.method === "scene.tree")).toHaveLength(1); // three edits, one refresh
    expect(useStore.getState().fresh).toEqual({});
  });

  it("shows command errors as a toast with the hint", async () => {
    const error = new RpcError("E_LOCKED", "plate_w is locked", { code: "E_LOCKED", detail: "plate_w is locked", hint: "ask the owner" });
    const { client } = fakeClient({ "param.set": () => error });
    useStore.getState().attach(client);
    await useStore.getState().setParam("plate_w", "50 mm");
    expect(useStore.getState().toast).toBe("E_LOCKED: plate_w is locked — ask the owner");
  });

  it("sends stop/resume/say through the same command layer", async () => {
    const { client, calls } = fakeClient({});
    useStore.getState().attach(client);
    await useStore.getState().stop();
    await useStore.getState().say("  use 3.4 mm holes ");
    await useStore.getState().say("   ");
    expect(calls.map((c) => c.method)).toEqual(["session.stop", "session.say"]);
    expect(calls[1]?.params).toEqual({ text: "use 3.4 mm holes" });
  });

  it("mark all seen clears markers and moves the seen revision", () => {
    useStore.setState({ fresh: { f1: 1 }, header: { rev: 9, stop: false, msgs: 0, warn: 0, dec: 0 } });
    useStore.getState().markAllSeen();
    expect(useStore.getState().fresh).toEqual({});
    expect(useStore.getState().seenRev).toBe(9);
  });
});
