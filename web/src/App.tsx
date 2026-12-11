import { Header, KpiCards, RunFinished } from "./panels/KpiStrip";
import { AlertBanner } from "./panels/AlertBanner";
import { CraneQueues } from "./panels/CraneQueues";
import { ExplainDrawer } from "./panels/ExplainDrawer";
import { OverridesBar, Toasts } from "./panels/Toasts";
import { HelpGuide, useHelp } from "./panels/HelpGuide";
import { YardCanvas } from "./yard/YardCanvas";
import { Icon } from "./lib/icons";
import { ActivityFeed, Ticker } from "./panels/ActivityFeed";
import { Report } from "./panels/Report";
import { NewRunDialog } from "./panels/NewRun";
import { useStore } from "./store/store";

function Sidebar() {
  const openHelp = useHelp((s) => s.open);
  return (
    <nav className="sidebar">
      <div className="logo"><Icon name="crane" size={20} /></div>
      <button className="side-btn active"><Icon name="yard" size={18} /><span className="tip">Yard overview</span></button>
      <button className="side-btn" onClick={() => useStore.getState().setUi({ reportOpen: true })}>
        <Icon name="score" size={18} /><span className="tip">Run report</span>
      </button>
      <div className="side-spacer" />
      <button className="side-btn" onClick={openHelp}><Icon name="help" size={18} /><span className="tip">How it works</span></button>
    </nav>
  );
}

function Legend() {
  return (
    <div className="legend">
      <span className="k"><i className="sw ramp" />stack height (empty → full)</span>
      <span className="k"><i className="sw c1" /><i className="sw c2" />cranes</span>
      <span className="k"><i className="sw" style={{ background: "var(--cyan)" }} />fridge power (bays 1–8)</span>
      <span className="k"><i className="sw res" />box on its way</span>
      <span className="k"><i className="sw closed" />closed</span>
      <span className="k">▼ where a crane's next jobs are</span>
    </div>
  );
}

function RightPanel() {
  const tab = useStore((s) => s.rightTab);
  const unread = useStore((s) => {
    let n = 0;
    for (let i = s.activity.length - 1; i >= 0 && s.activity[i].id > s.seenActivity; i--) n++;
    return n;
  });
  const set = (t: "queues" | "activity") => {
    const st = useStore.getState();
    st.setUi({ rightTab: t, ...(t === "activity" && st.activity.length ? { seenActivity: st.activity[st.activity.length - 1].id } : {}) });
  };
  return (
    <section className="card">
      <div className="card-head">
        <div className="seg">
          <button className={tab === "queues" ? "on" : ""} onClick={() => set("queues")}><Icon name="crane" size={14} />Crane queues</button>
          <button className={tab === "activity" ? "on" : ""} onClick={() => set("activity")}>
            <Icon name="list" size={14} />Activity{tab !== "activity" && unread > 0 && <span className="badge">{unread > 99 ? "99+" : unread}</span>}
          </button>
        </div>
      </div>
      {tab === "queues" ? <CraneQueues /> : <ActivityFeed />}
    </section>
  );
}

export default function App() {
  return (
    <div className="app">
      <Sidebar />
      <main className="content">
        <Header />
        <KpiCards />
        <RunFinished />
        <AlertBanner />
        <OverridesBar />
        <div className="main">
          <section className="card">
            <div className="card-head">
              <h2>Yard map</h2>
              <Ticker />
              <div className="how" style={{ marginLeft: "auto" }}>
                <span className="tag">Hover anything to inspect</span>
                <span className="tag"><kbd>Shift</kbd> drag to close bays</span>
              </div>
            </div>
            <YardCanvas />
            <Legend />
          </section>
          <RightPanel />
        </div>
      </main>
      <ExplainDrawer />
      <Toasts />
      <HelpGuide />
      <Report />
      <NewRunDialog />
    </div>
  );
}
