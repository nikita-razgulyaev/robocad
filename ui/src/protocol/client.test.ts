import { describe, expect, it } from "vitest";
import { RpcClient, type SocketLike } from "./client";
import { RpcError } from "./types";

class FakeSocket implements SocketLike {
  binaryType = "blob";
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  send(data: string) {
    this.sent.push(JSON.parse(data));
  }
  close() {
    this.onclose?.();
  }
  push(data: unknown) {
    this.onmessage?.({ data });
  }
}

function setup() {
  const socket = new FakeSocket();
  const client = new RpcClient("ws://x/rpc", "human", () => socket);
  client.connect();
  return { socket, client };
}

describe("RpcClient", () => {
  it("sends JSON-RPC with the actor and resolves with text and header", async () => {
    const { socket, client } = setup();
    const headers: unknown[] = [];
    client.onHeader = (h) => headers.push(h);
    const pending = client.call("param.set", { name: "w", expr: "3" });
    const request = socket.sent[0] as { id: number; method: string; params: { _meta: { actor: string } } };
    expect(request.method).toBe("param.set");
    expect(request.params._meta.actor).toBe("human");
    const hdr = { rev: 3, stop: false, msgs: 0, warn: 0, dec: 0 };
    socket.push(JSON.stringify({ jsonrpc: "2.0", id: request.id, result: { text: "ok", _hdr: hdr } }));
    expect((await pending).text).toBe("ok");
    expect(headers).toEqual([hdr]);
  });

  it("attaches the binary frame that precedes a scene.mesh response", async () => {
    const { socket, client } = setup();
    expect(socket.binaryType).toBe("arraybuffer");
    const pending = client.call("scene.mesh", { body: "Plate" });
    const frame = new Uint8Array([9, 8, 7]).buffer;
    socket.push(frame);
    socket.push(JSON.stringify({ jsonrpc: "2.0", id: 1, result: { text: "mesh", _hdr: null } }));
    expect((await pending).frame).toBe(frame);
    // a later non-mesh response never inherits an old frame
    const other = client.call("scene.tree");
    socket.push(JSON.stringify({ jsonrpc: "2.0", id: 2, result: { text: "tree" } }));
    expect((await other).frame).toBeNull();
  });

  it("turns errors into RpcError with code, hint and the response header", async () => {
    const { socket, client } = setup();
    const headers: { stop: boolean }[] = [];
    client.onHeader = (h) => headers.push(h);
    const pending = client.call("feature.hole", {});
    socket.push(
      JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        error: {
          code: -32000,
          message: "Stopped by the owner",
          data: { code: "E_STOPPED", detail: "stopped", hint: "wait", retry_ok: false },
          _hdr: { rev: 1, stop: true, msgs: 0, warn: 0, dec: 0 },
        },
      }),
    );
    await expect(pending).rejects.toMatchObject({ code: "E_STOPPED", detail: "stopped" });
    expect(headers[0]?.stop).toBe(true);
  });

  it("forwards notifications and rejects pending calls on disconnect", async () => {
    const { socket, client } = setup();
    const events: string[] = [];
    client.onEvent = (e) => events.push(e.method);
    socket.push(JSON.stringify({ jsonrpc: "2.0", method: "event.header", params: { header: {} } }));
    expect(events).toEqual(["event.header"]);
    const pending = client.call("session.status");
    socket.close();
    await expect(pending).rejects.toBeInstanceOf(RpcError);
    await expect(client.call("x")).rejects.toMatchObject({ code: "E_DISCONNECTED" });
  });
});
