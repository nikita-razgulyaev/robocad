import { useEffect } from "react";
import { RpcClient } from "../protocol/client";
import { useStore } from "../state/store";
import { AiPanel } from "./AiPanel";
import { Browser } from "./Browser";
import { Inspector } from "./Inspector";
import { Timeline } from "./Timeline";
import { Toolbar } from "./Toolbar";
import { ViewportPanel } from "./ViewportPanel";

/** Token comes from the launcher URL (?token=...) and is remembered for reloads. */
function readToken(): string {
  const url = new URL(window.location.href);
  const fromUrl = url.searchParams.get("token");
  if (fromUrl) {
    sessionStorage.setItem("robocad.token", fromUrl);
    url.searchParams.delete("token");
    window.history.replaceState(null, "", url.toString());
    return fromUrl;
  }
  return sessionStorage.getItem("robocad.token") ?? "";
}

export function App() {
  const attach = useStore((s) => s.attach);
  const connected = useStore((s) => s.connected);
  const toast = useStore((s) => s.toast);
  const dismiss = useStore((s) => s.dismissToast);

  useEffect(() => {
    const token = readToken();
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const client = new RpcClient(`${scheme}://${window.location.host}/rpc?token=${encodeURIComponent(token)}`);
    attach(client);
    client.connect();
    return () => client.close();
  }, [attach]);

  return (
    <div className="h-full grid grid-rows-[auto_1fr_auto] grid-cols-[230px_1fr_320px]" data-testid="app" data-connected={connected}>
      <div className="col-span-3"><Toolbar /></div>
      <div className="row-start-2 col-start-1 border-r border-neutral-800 overflow-auto"><Browser /></div>
      <div className="row-start-2 col-start-2 min-h-0 relative"><ViewportPanel /></div>
      <div className="row-start-2 col-start-3 border-l border-neutral-800 flex flex-col min-h-0">
        <div className="flex-1 min-h-0 overflow-auto border-b border-neutral-800"><Inspector /></div>
        <div className="flex-[1.4] min-h-0"><AiPanel /></div>
      </div>
      <div className="col-span-3 border-t border-neutral-800"><Timeline /></div>
      {toast && (
        <button
          data-testid="toast"
          onClick={dismiss}
          className="absolute bottom-16 left-1/2 -translate-x-1/2 max-w-xl bg-red-900/90 border border-red-600 rounded px-3 py-2 text-left"
        >
          {toast}
        </button>
      )}
    </div>
  );
}
