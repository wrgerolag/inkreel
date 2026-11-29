import { useEffect, useRef, useState } from "react";
import { api, connectWS } from "./api";
import type { Plugin, Snapshot } from "./types";
import Sidebar from "./components/Sidebar";
import Stage from "./components/Stage";
import Gate from "./components/Gate";
import PluginView from "./components/PluginView";
import Trace from "./components/Trace";

const SAMPLE_NOVEL =
  "第一章 雪夜\n少年阿灯在雪巷里捡到一盏会呼吸的纸灯，灯里住着前朝守灯人。\n" +
  "第二章 灯灭之夜\n守灯人说，灯灭了，夜就再也没有尽头；他曾是这盏灯的守护者。\n" +
  "第三章 钟楼\n阿灯决定在天亮前把灯送回城北钟楼，守灯人默默跟在身后。";

export default function App() {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [pid, setPid] = useState<string>("");
  const [tab, setTab] = useState<"work" | "plugin">("work");
  const [plugins, setPlugins] = useState<Plugin[]>([]);
  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [traceOpen, setTraceOpen] = useState(false);
  const [viewIndex, setViewIndex] = useState<number | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  async function startProject(mode: string) {
    wsRef.current?.close();
    setBusy(true);
    setError(null);
    try {
      const s = await api.create(SAMPLE_NOVEL, mode);
      setPid(s.id);
      setSnap(s);
      setViewIndex(null);
      const ws = connectWS(s.id, setSnap);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => setConnected(false);
      wsRef.current = ws;
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    startProject("comic");
    api.plugins().then(setPlugins).catch(() => {});
    return () => wsRef.current?.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function act(fn: () => Promise<Snapshot | void>) {
    setBusy(true);
    setError(null);
    try {
      const s = await fn();
      if (s) setSnap(s);
      else if (pid) setSnap(await api.get(pid));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!snap) {
    return <div className="empty" style={{ padding: 40 }}>载入项目… {error}</div>;
  }

  const active = snap.steps[snap.cur];
  const viewed = snap.steps[viewIndex ?? snap.cur];
  const mode = snap.mode;
  const progress = Math.round(
    (snap.steps.filter((s) => s.state === "locked").length / snap.steps.length) * 100
  );

  return (
    <>
      <header>
        <div className="logo"><span className="dot">织</span>织影 InkReel</div>
        <div className="proj">项目 {snap.id} ·《雪夜灯客》</div>
        <div className="mode">
          <button className={mode === "video" ? "seg on" : "seg"} onClick={() => startProject("video")}>视频成片</button>
          <button className={mode === "comic" ? "seg on" : "seg"} onClick={() => startProject("comic")}>漫画成片</button>
        </div>
        <div className="tabs">
          <button className={tab === "work" ? "tab on" : "tab"} onClick={() => setTab("work")}>工作台</button>
          <button className={tab === "plugin" ? "tab on" : "tab"} onClick={() => setTab("plugin")}>插件 · 模型后端</button>
        </div>
        <div className="status">
          <span className={connected ? "pulse" : "pulse off"} />
          {connected ? "WebSocket 已连接" : "未连接"} · mock 引擎 · 本地模式 · 数据不出机
        </div>
      </header>

      <div className="body">
        <Sidebar steps={snap.steps} cur={viewIndex ?? snap.cur} mode={mode} onSelect={setViewIndex} />

        {tab === "plugin" ? (
          <PluginView plugins={plugins} />
        ) : (
          <main>
            <div className="step-head">
              <h2>步骤 {viewed.id} · {viewed.name}</h2>
              <div className="desc">{viewed.desc}</div>
              <div className="progress">
                <span>总进度 {progress}% · 当前版本 v{active.current_version || 0}</span>
                <div className="bar"><i style={{ width: `${progress}%` }} /></div>
              </div>
            </div>

            <div className="stage">
              <Stage step={viewed} preview={snap.preview} />
            </div>

            <Gate
              step={active}
              pendingPlan={snap.pending_plan}
              busy={busy}
              error={error}
              onRun={() => act(() => api.run(pid))}
              onFeedback={(text) => act(async () => { await api.feedback(pid, text); })}
              onConfirm={() => act(() => api.confirm(pid))}
              onLock={() => act(async () => { const s = await api.lock(pid); setViewIndex(null); return s; })}
              onRollback={(v) => act(() => api.rollback(pid, active.id, v))}
            />

            <Trace trace={snap.trace} open={traceOpen} onToggle={() => setTraceOpen((o) => !o)} />
          </main>
        )}
      </div>
    </>
  );
}
