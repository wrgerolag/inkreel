import { useState } from "react";
import type { Plan, StepView } from "../types";

interface Props {
  step: StepView;
  pendingPlan: Plan | null;
  busy: boolean;
  error: string | null;
  onRun: () => void;
  onFeedback: (text: string) => void;
  onConfirm: () => void;
  onLock: () => void;
  onRollback: (version: number) => void;
}

export default function Gate({
  step, pendingPlan, busy, error, onRun, onFeedback, onConfirm, onLock, onRollback,
}: Props) {
  const [text, setText] = useState("");
  const [version, setVersion] = useState(1);
  const state = step.state;
  const done = state === "locked";

  return (
    <div className={done ? "gate done" : "gate"}>
      <h3>
        {done
          ? "✓ 已锁定 — 该步骤已通过审批门"
          : state === "draft"
            ? "○ 待生成 — 点击生成后将在审批门暂停"
            : state === "generating"
              ? "▶ 生成中…"
              : state === "revising"
                ? "✎ 修订计划已生成 — 确认后执行"
                : "⏸ 审批门 — 已暂停，等待你的预览与建议"}
      </h3>
      <p>
        {done
          ? "产物已按版本归档，可随时回退；侧栏点击下一步继续。"
          : "直接用自然语言给建议，我会先给出修订计划，确认后再执行，不浪费算力。"}
      </p>

      {state === "draft" && (
        <div className="acts">
          <button className="btn primary" disabled={busy} onClick={onRun}>生成本步骤</button>
        </div>
      )}

      {state === "preview" && (
        <>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="例如：女主发型改成银白色长直发，重抽第 3 张；场景整体再暗一点"
          />
          <div className="acts">
            <button
              className="btn primary"
              disabled={busy || !text.trim()}
              onClick={() => { onFeedback(text.trim()); setText(""); }}
            >
              按建议修订
            </button>
            <button className="btn ok" disabled={busy} onClick={onLock}>锁定并进入下一步</button>
            {step.version_count > 1 && (
              <>
                <select
                  className="ver-select"
                  value={version}
                  onChange={(e) => setVersion(Number(e.target.value))}
                >
                  {Array.from({ length: step.version_count }, (_, i) => i + 1).map((v) => (
                    <option key={v} value={v}>版本 v{v}</option>
                  ))}
                </select>
                <button className="btn ghost" disabled={busy} onClick={() => onRollback(version)}>回滚到此版本</button>
              </>
            )}
          </div>
        </>
      )}

      {state === "revising" && pendingPlan && (
        <>
          <div className="plan">
            <b>修订计划（待确认）</b>
            <ul>
              {pendingPlan.changes.map((c, i) => <li key={i}>{c}</li>)}
            </ul>
          </div>
          <div className="acts">
            <button className="btn ok" disabled={busy} onClick={onConfirm}>✓ 确认执行修订计划</button>
          </div>
        </>
      )}

      {error && <div className="err">{error}</div>}
    </div>
  );
}
