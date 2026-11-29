import type { StepView } from "../types";

const badge: Record<string, [string, string]> = {
  locked: ["b-locked", "✓ 已锁定"],
  preview: ["b-preview", "⏸ 等待建议"],
  revising: ["b-revising", "✎ 待确认"],
  generating: ["b-generating", "▶ 生成中"],
  draft: ["b-draft", "○ 未开始"],
};

export default function Sidebar({
  steps, cur, mode, onSelect,
}: {
  steps: StepView[];
  cur: number;
  mode: string;
  onSelect: (i: number) => void;
}) {
  return (
    <aside>
      <div className="side-title">流水线 PIPELINE · <b>{mode === "video" ? "视频分支" : "漫画分支"}</b></div>
      <div>
        {steps.map((s, i) => {
          const [cls, txt] = badge[s.state] ?? badge.draft;
          return (
            <div key={s.id} className={i === cur ? "step on" : "step"} onClick={() => onSelect(i)}>
              <span className="num">{s.id}</span>
              <span className="name">{s.name}</span>
              <span className={`badge ${cls}`}>{txt}</span>
            </div>
          );
        })}
      </div>
      <div className="side-foot">
        <div>稳定内核 + 插件适配器 · mock 驱动</div>
        <div className="ver">M2 · 共享前段 · 数据不出机</div>
      </div>
    </aside>
  );
}
