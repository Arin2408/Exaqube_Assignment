// The console's only live data source: GET /state once, then frames over WS /live.
import { useStore } from "../store/store";
import { fetchState } from "./rest";
import type { AlertView, Frame } from "../types/protocol";

let ws: WebSocket | null = null;
let backoff = 250;

async function resync() {
  try {
    useStore.getState().hydrate(await fetchState());
  } catch (e) {
    console.warn("state fetch failed", e);
  }
}

export function startLive() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/live`);
  ws.onopen = async () => {
    backoff = 250;
    useStore.getState().setConnected(true);
    await resync(); // after opening, so no frame falls between snapshot and stream
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    const st = useStore.getState();
    switch (msg.type) {
      case "frame":
        st.applyFrame(msg as Frame);
        break;
      case "alert":
        st.upsertAlert(msg.alert as AlertView);
        break;
      case "resync":
        resync();
        break;
      case "new_run":
        st.resetForNewRun();
        resync();
        st.toast({ kind: "ok", title: "New run started", lines: [`Scenario ${msg.run?.scenario}, seed ${msg.run?.seed}, ${msg.run?.speed}× speed`] });
        break;
      case "run_complete":
        st.toast({ kind: "ok", title: "Run finished", lines: [`Final score ${msg.results?.cost}. Open the run report from the green bar.`] });
        break;
    }
  };
  ws.onclose = () => {
    useStore.getState().setConnected(false);
    setTimeout(startLive, backoff);
    backoff = Math.min(4000, backoff * 2);
  };
}
