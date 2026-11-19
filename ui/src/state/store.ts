import { create } from "zustand";
import { parseMeshFrame, type ParsedMesh } from "../protocol/meshframe";
import type { RpcClient } from "../protocol/client";
import {
  RpcError,
  type DecisionRow,
  type Header,
  type JournalEntry,
  type ServerEvent,
  type Tree,
} from "../protocol/types";
import { applyEntries, markSeen, refreshDelay, type Fresh } from "./changes";

export type Selection =
  | { kind: "none" }
  | { kind: "face"; body: string; face: number; handle: string | null; desc: string | null }
  | { kind: "edge"; body: string; edge: number; length: number }
  | { kind: "body"; body: string }
  | { kind: "feature"; id: string }
  | { kind: "param"; name: string };

export type SelectFilter = "face" | "edge" | "body";
export type SectionAxis = "off" | "x" | "y" | "z";

interface FaceRow {
  h: string;
  desc: string;
}

const EMPTY_HEADER: Header = { rev: 0, stop: false, msgs: 0, warn: 0, dec: 0 };
const LOG_LIMIT = 300;

export interface AppState {
  connected: boolean;
  header: Header;
  tree: Tree | null;
  meshes: Record<string, ParsedMesh>;
  log: JournalEntry[];
  fresh: Fresh;
  seenRev: number;
  decisions: DecisionRow[];
  selection: Selection;
  filter: SelectFilter;
  measureMode: boolean;
  measureFaces: Extract<Selection, { kind: "face" }>[];
  measureText: string | null;
  section: { axis: SectionAxis; offset: number };
  showChanges: boolean;
  changesText: string[];
  toast: string | null;
  focusRequest: { body: string; nonce: number } | null;
  lastRefreshMs: number;
}

export interface AppActions {
  attach(client: RpcClient): void;
  reload(seenRev?: number): Promise<void>;
  handleEvent(event: ServerEvent): void;
  setParam(name: string, expr: string): Promise<void>;
  setLock(id: string, locked: boolean): Promise<void>;
  stop(): Promise<void>;
  resume(): Promise<void>;
  say(text: string): Promise<void>;
  undo(): Promise<void>;
  save(): Promise<void>;
  openProject(path: string): Promise<void>;
  answerDecision(id: string, option: string): Promise<void>;
  select(selection: Selection): void;
  selectFace(body: string, face: number): Promise<void>;
  setFilter(filter: SelectFilter): void;
  setMeasureMode(on: boolean): void;
  setSection(axis: SectionAxis, offset?: number): void;
  markSeen(id: string): void;
  markAllSeen(): void;
  toggleChanges(): Promise<void>;
  focusBody(body: string): void;
  dismissToast(): void;
}

export type Store = AppState & AppActions;

let rpc: RpcClient | null = null;
let refreshTimer: ReturnType<typeof setTimeout> | null = null;
let refreshing = false;
let refreshAgain = false;
const faceRows = new Map<string, { rev: number; rows: FaceRow[] }>();

function describe(error: unknown): string {
  if (error instanceof RpcError) {
    const hint = error.data?.hint ? ` — ${error.data.hint}` : "";
    return `${error.code}: ${error.detail}${hint}`;
  }
  return String(error);
}

export const useStore = create<Store>()((set, get) => {
  const call = async <T,>(method: string, params: Record<string, unknown> = {}) => {
    if (!rpc) throw new RpcError("E_DISCONNECTED", "not connected", null);
    return rpc.call<T>(method, params);
  };

  /** Run a command; failures become a toast, never an unhandled rejection. */
  const run = async (method: string, params: Record<string, unknown>): Promise<boolean> => {
    try {
      await call(method, params);
      return true;
    } catch (error) {
      set({ toast: describe(error) });
      return false;
    }
  };

  const fetchMeshes = async (tree: Tree) => {
    const bodies = tree.parts.flatMap((part) => part.bodies).filter((body) => body.valid);
    const known = get().meshes;
    const next: Record<string, ParsedMesh> = {};
    for (const body of bodies) {
      const cached = known[body.name];
      if (cached && cached.header.key === body.key) {
        next[body.name] = cached;
        continue;
      }
      const result = await call("scene.mesh", { body: body.name });
      if (result.frame) next[body.name] = parseMeshFrame(result.frame);
    }
    set({ meshes: next });
  };

  const refreshNow = async (): Promise<void> => {
    if (refreshing) {
      refreshAgain = true;
      return;
    }
    refreshing = true;
    try {
      do {
        refreshAgain = false;
        const started = performance.now();
        const treeResult = await call<Tree>("scene.tree", { data: true });
        const tree = treeResult.data as Tree;
        set({ tree });
        await fetchMeshes(tree);
        const decisions = await call<{ items: DecisionRow[] }>("decision.list", { status: "all", data: true });
        set({ decisions: decisions.data?.items ?? [], lastRefreshMs: performance.now() - started });
        faceRows.clear();
      } while (refreshAgain);
    } catch (error) {
      set({ toast: describe(error) });
    } finally {
      refreshing = false;
    }
  };

  const scheduleRefresh = (delayMs: number) => {
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      refreshTimer = null;
      void refreshNow();
    }, delayMs);
  };

  const loadFaces = async (body: string): Promise<FaceRow[]> => {
    const rev = get().header.rev;
    const cached = faceRows.get(body);
    if (cached && cached.rev === rev) return cached.rows;
    const result = await call<{ matches: FaceRow[] }>("scene.query", {
      selector: `${body}.face()`,
      limit: 500,
      data: true,
    });
    const rows = result.data?.matches ?? [];
    faceRows.set(body, { rev, rows });
    return rows;
  };

  return {
    connected: false,
    header: EMPTY_HEADER,
    tree: null,
    meshes: {},
    log: [],
    fresh: {},
    seenRev: 0,
    decisions: [],
    selection: { kind: "none" },
    filter: "face",
    measureMode: false,
    measureFaces: [],
    measureText: null,
    section: { axis: "off", offset: 0 },
    showChanges: false,
    changesText: [],
    toast: null,
    focusRequest: null,
    lastRefreshMs: 0,

    attach(client) {
      rpc = client;
      client.onStatus = (connected) => {
        set({ connected });
        if (connected) void get().reload();
      };
      client.onHeader = (header) => set({ header });
      client.onEvent = (event) => get().handleEvent(event);
    },

    /**
     * Re-read everything. Entries after `seenRev` are the AI's unseen changes. Computed from the
     * journal (not from events) so events that raced ahead of this response are not lost.
     */
    async reload(seenRev) {
      try {
        const journal = await call<{ entries: JournalEntry[] }>("changes.since", { rev: 0, data: true, limit: 1 });
        const seen = seenRev ?? journal.header?.rev ?? 0;
        const entries = (journal.data?.entries ?? []).slice(-LOG_LIMIT);
        set({ log: entries, fresh: applyEntries({}, entries.filter((e) => e.rev > seen)), seenRev: seen });
      } catch (error) {
        set({ toast: describe(error) });
      }
      await refreshNow();
    },

    handleEvent(event) {
      if (event.method === "event.header") {
        set({ header: event.params.header });
        // a new/answered decision changes the header counter: pick up the list
        void call<{ items: DecisionRow[] }>("decision.list", { status: "all", data: true }).then((r) =>
          set({ decisions: r.data?.items ?? [] }),
        );
        return;
      }
      if (event.method === "event.reset") {
        set({ header: event.params.header, selection: { kind: "none" }, measureFaces: [] });
        void get().reload(event.params.rev);
        return;
      }
      const { entries, header } = event.params;
      set((state) => ({
        header,
        log: [...state.log, ...entries].slice(-LOG_LIMIT),
        fresh: applyEntries(state.fresh, entries),
      }));
      scheduleRefresh(refreshDelay(entries));
    },

    async setParam(name, expr) {
      await run("param.set", { name, expr });
    },
    async setLock(id, locked) {
      await run(locked ? "session.lock" : "session.unlock", { id });
    },
    async stop() {
      await run("session.stop", {});
    },
    async resume() {
      await run("session.resume", {});
    },
    async say(text) {
      if (text.trim()) await run("session.say", { text: text.trim() });
    },
    async undo() {
      await run("session.undo_step", {});
    },
    async save() {
      await run("project.save", {});
    },
    async openProject(path) {
      await run("project.open", { path });
    },
    async answerDecision(id, option) {
      await run("decision.answer", { id, option });
    },

    select(selection) {
      set({ selection });
      if (selection.kind === "feature") get().markSeen(selection.id);
      if (selection.kind === "param") get().markSeen(`param:${selection.name}`);
    },

    async selectFace(body, face) {
      const base = { kind: "face" as const, body, face, handle: null, desc: null };
      if (!get().measureMode) set({ selection: base });
      try {
        const rows = await loadFaces(body);
        const row = rows[face];
        const full = { ...base, handle: row?.h ?? null, desc: row?.desc ?? null };
        const state = get();
        if (state.measureMode) {
          const faces = [...state.measureFaces, full].slice(-2);
          set({ measureFaces: faces, selection: full, measureText: null });
          const [a, b] = faces;
          if (a && b && a.handle && b.handle) {
            const measure = (x: string, y: string) => call("scene.measure", { a: x, b: y });
            try {
              set({ measureText: (await measure(a.handle, b.handle)).text });
            } catch {
              // handles die with every rev: re-fetch once and retry
              faceRows.clear();
              const fresh = await Promise.all([loadFaces(a.body), loadFaces(b.body)]);
              const ha = fresh[0]?.[a.face]?.h;
              const hb = fresh[1]?.[b.face]?.h;
              if (ha && hb) set({ measureText: (await measure(ha, hb)).text });
            }
          }
        } else if (get().selection.kind === "face") {
          set({ selection: full });
        }
      } catch (error) {
        set({ toast: describe(error) });
      }
    },

    setFilter(filter) {
      set({ filter });
    },
    setMeasureMode(on) {
      set({ measureMode: on, measureFaces: [], measureText: null });
    },
    setSection(axis, offset) {
      set((state) => ({ section: { axis, offset: offset ?? state.section.offset } }));
    },
    markSeen(id) {
      set((state) => ({ fresh: markSeen(state.fresh, id) }));
    },
    markAllSeen() {
      set((state) => ({ fresh: {}, seenRev: state.header.rev }));
    },

    async toggleChanges() {
      const open = !get().showChanges;
      set({ showChanges: open });
      if (!open) return;
      try {
        const result = await call("changes.since", { rev: get().seenRev });
        set({ changesText: result.text.split("\n") });
      } catch (error) {
        set({ toast: describe(error) });
      }
    },

    focusBody(body) {
      set({ focusRequest: { body, nonce: Date.now() } });
    },
    dismissToast() {
      set({ toast: null });
    },
  };
});
