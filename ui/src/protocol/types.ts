/** Wire types shared with the Python core (docs/ai-protocol.md). */

export interface Header {
  rev: number;
  stop: boolean;
  msgs: number;
  warn: number;
  dec: number;
}

export interface RpcErrorData {
  code: string;
  detail: string;
  candidates?: { h: string; desc: string }[];
  hint?: string;
  retry_ok?: boolean;
}

export class RpcError extends Error {
  constructor(
    public readonly code: string,
    public readonly detail: string,
    public readonly data: RpcErrorData | null,
  ) {
    super(`${code}: ${detail}`);
  }
}

export interface RpcResult<T = unknown> {
  text: string;
  data?: T;
  header: Header | null;
  /** binary frame that preceded the response (scene.mesh) */
  frame: ArrayBuffer | null;
}

export interface JournalEntry {
  rev: number;
  actor: string;
  step: string | null;
  command: string;
  changes: string[];
  affected: string[];
}

export interface ParamRow {
  name: string;
  expr: string;
  value: number | null;
  locked: boolean;
  comment: string;
}

export interface FeatureRow {
  id: string;
  type: string;
  name: string | null;
  state: "ok" | "error" | "suspended" | "suppressed" | "unbuilt";
  error: { code: string; detail: string } | null;
  warnings: string[];
  locked: boolean;
  suppressed: boolean;
  line: string;
  body: string | null;
}

export interface BodyRow {
  id: string;
  name: string;
  feature: string;
  key: string | null;
  volume: number | null;
  bbox: [number[], number[]];
  locked: boolean;
  valid: boolean;
}

export interface PartRow {
  id: string;
  name: string;
  features: FeatureRow[];
  bodies: BodyRow[];
}

export interface Tree {
  rev: number;
  name: string;
  params: ParamRow[];
  parts: PartRow[];
  names: string[];
  warnings: string[];
  param_error: string | null;
}

export interface DecisionOption {
  id: string;
  label: string;
  pros: string;
  cons: string;
  recommended: boolean;
}

export interface DecisionRow {
  id: string;
  topic: string;
  context: string[];
  options: DecisionOption[];
  default: string | null;
  status: "pending" | "answered";
  answer: string | null;
  asked_by: string;
}

export type ServerEvent =
  | { method: "event.changed"; params: { rev: number; header: Header; entries: JournalEntry[] } }
  | { method: "event.header"; params: { header: Header } }
  | { method: "event.reset"; params: { rev: number; header: Header } };
