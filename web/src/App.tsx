import { Header, KpiCards, RunFinished } from "./panels/KpiStrip";
import { AlertBanner } from "./panels/AlertBanner";
import { CraneQueues } from "./panels/CraneQueues";
import { ExplainDrawer } from "./panels/ExplainDrawer";
import { OverridesBar, Toasts } from "./panels/Toasts";
import { HelpGuide, useHelp } from "./panels/HelpGuide";
import { YardCanvas } from "./yard/YardCanvas";
import { Icon } from "./lib/icons";

function Sidebar() {
  const openHelp = useHelp((s) => s.open);
  return (
    <nav className="sidebar">
      <div className="logo"><Icon name="crane" size={20} /></div>
      <button className="side-btn active"><Icon name="yard" size={18} /><span className="tip">Yard overview</span></button>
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
              <span className="sub">3 blocks × 40 bays × 6 rows · live</span>
              <div className="how" style={{ marginLeft: "auto" }}>
                <span className="tag">Click a crane for details</span>
                <span className="tag"><kbd>Shift</kbd> drag to close bays</span>
              </div>
            </div>
            <YardCanvas />
            <Legend />
          </section>
          <CraneQueues />
        </div>
      </main>
      <ExplainDrawer />
      <Toasts />
      <HelpGuide />
    </div>
  );
}
