import type { Header, RpcResult, ServerEvent } from "./types";
import { RpcError } from "./types";

type Pending = {
  method: string;
  resolve: (value: RpcResult) => void;
  reject: (error: RpcError) => void;
};

/** Minimal socket surface so tests can inject a fake. */
export interface SocketLike {
  binaryType: string;
  send(data: string): void;
  close(): void;
  onopen: (() => void) | null;
  onclose: (() => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
}

export type SocketFactory = (url: string) => SocketLike;

/**
 * JSON-RPC over WebSocket. The core sends a mesh as a binary message that precedes the JSON
 * response of `scene.mesh`; it is attached to that response. Notifications go to `onEvent`.
 */
export class RpcClient {
  private socket: SocketLike | null = null;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private lastFrame: ArrayBuffer | null = null;
  onEvent: (event: ServerEvent) => void = () => {};
  onStatus: (connected: boolean) => void = () => {};
  /** every response header (rev/stop/msgs/warn/dec) is reported here, including errors */
  onHeader: (header: Header) => void = () => {};

  constructor(
    private readonly url: string,
    private readonly actor: string = "human",
    private readonly factory: SocketFactory = (u) => new WebSocket(u) as unknown as SocketLike,
  ) {}

  connect(): void {
    const socket = this.factory(this.url);
    socket.binaryType = "arraybuffer";
    socket.onopen = () => this.onStatus(true);
    socket.onclose = () => {
      this.socket = null;
      this.onStatus(false);
      for (const [, p] of this.pending) p.reject(new RpcError("E_DISCONNECTED", "connection lost", null));
      this.pending.clear();
    };
    socket.onmessage = (event) => this.receive(event.data);
    this.socket = socket;
  }

  close(): void {
    this.socket?.close();
  }

  call<T = unknown>(method: string, params: Record<string, unknown> = {}): Promise<RpcResult<T>> {
    const socket = this.socket;
    if (!socket) return Promise.reject(new RpcError("E_DISCONNECTED", "not connected", null));
    const id = this.nextId++;
    const body = { jsonrpc: "2.0", id, method, params: { ...params, _meta: { actor: this.actor } } };
    return new Promise<RpcResult<T>>((resolve, reject) => {
      this.pending.set(id, { method, resolve: resolve as (v: RpcResult) => void, reject });
      socket.send(JSON.stringify(body));
    });
  }

  private receive(data: unknown): void {
    if (data instanceof ArrayBuffer) {
      this.lastFrame = data;
      return;
    }
    const message = JSON.parse(String(data)) as {
      id?: number;
      method?: string;
      params?: unknown;
      result?: { text: string; data?: unknown; _hdr?: Header };
      error?: { code: number; message: string; data?: { code: string; detail: string }; _hdr?: Header };
    };
    if (message.id === undefined || message.id === null) {
      if (message.method) this.onEvent({ method: message.method, params: message.params } as ServerEvent);
      return;
    }
    const pending = this.pending.get(message.id);
    if (!pending) return;
    this.pending.delete(message.id);
    if (message.error) {
      if (message.error._hdr) this.onHeader(message.error._hdr);
      const data = message.error.data as RpcError["data"];
      pending.reject(new RpcError(data?.code ?? String(message.error.code), data?.detail ?? message.error.message, data));
      return;
    }
    const result = message.result as { text: string; data?: unknown; _hdr?: Header };
    if (result._hdr) this.onHeader(result._hdr);
    const frame = pending.method === "scene.mesh" ? this.lastFrame : null;
    this.lastFrame = null;
    pending.resolve({ text: result.text, data: result.data, header: result._hdr ?? null, frame });
  }
}
