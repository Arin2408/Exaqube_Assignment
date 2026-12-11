import { KpiStrip } from "./panels/KpiStrip";
import { AlertBanner } from "./panels/AlertBanner";
import { CraneQueues } from "./panels/CraneQueues";
import { ExplainDrawer } from "./panels/ExplainDrawer";
import { OverridesBar, Toasts } from "./panels/Toasts";
import { YardCanvas } from "./yard/YardCanvas";

function Legend() {
  return (
    <div className="legend">
      <span><i className="sw" style={{ background: "#161d26" }} />empty</span>
      <span><i className="sw" style={{ background: "#28537c" }} />2 high</span>
      <span><i className="sw" style={{ background: "#5aa8e6" }} />5 high (full)</span>
      <span><i className="sw dot" />slot reserved</span>
      <span><i className="sw" style={{ background: "#2fc6c6" }} />reefer bays 1–8</span>
      <span><i className="sw hatch" />closed</span>
      <span>▔ committed range · ▼ queued job bay</span>
      <span className="risk-key"><i className="r ok" />on time <i className="r warn" />&lt;10 min slack <i className="r bad" />late</span>
    </div>
  );
}

export default function App() {
  return (
    <div className="app">
      <KpiStrip />
      <AlertBanner />
      <OverridesBar />
      <div className="main">
        <div className="left">
          <YardCanvas />
          <Legend />
        </div>
        <CraneQueues />
      </div>
      <ExplainDrawer />
      <Toasts />
    </div>
  );
}
