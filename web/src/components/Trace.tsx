import type { TraceEvent } from "../types";

export default function Trace({
  trace, open, onToggle,
}: {
  trace: TraceEvent[];
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <div className={open ? "trace open" : "trace"}>
      <div className="trace-head" onClick={onToggle}>
        {open ? "▾" : "▸"} 轨迹 Trajectory（append-only，可回放）— 点击展开/收起 · {trace.length} 条
      </div>
      <div className="trace-log">
        {[...trace].reverse().map((e, i) => (
          <div key={i}>
            {e.ts.slice(11, 19)} <b>{e.step}</b> {e.event}
          </div>
        ))}
      </div>
    </div>
  );
}
