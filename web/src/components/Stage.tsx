import type { Preview, StepView } from "../types";

export default function Stage({ step, preview }: { step: StepView; preview: Preview }) {
  const kind = step.kind;

  if (kind === "chapters") {
    if (!preview.chapters.length) return <div className="empty">尚未解析章节（载入小说文本后生成）</div>;
    return (
      <div className="doc">
        <h4>导入解析 · {preview.chapters.length} 章（确定性解析，无引擎依赖）</h4>
        {preview.chapters.map((c) => (
          <div className="shot-row" key={c.id}>
            <div className="shot-no">{c.index + 1}</div>
            <div className="shot-info">
              <b>{c.title}</b>
              <div className="tagline">{c.chars} 字 · {c.id}</div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "analysis") {
    if (!preview.events.length && !preview.character_book.length)
      return <div className="empty">尚未生成故事分析</div>;
    return (
      <div className="doc">
        <h4>事件表 · {preview.events.length} 行</h4>
        {preview.events.map((e, i) => (
          <div className="shot-row" key={i}>
            <div className="shot-no">{i + 1}</div>
            <div className="shot-info">
              <b>{e.summary}</b>
              <div className="tagline">
                {e.chapter_id || "—"} · 角色：{e.characters.join("、") || "—"} · {e.thread || "—"} · {e.emotion || "—"} · 预估 {e.est_duration}s
              </div>
            </div>
          </div>
        ))}
        <h4 style={{ marginTop: 16 }}>全局角色簿 · {preview.character_book.length} 人（跨卷一致性锚点）</h4>
        {preview.character_book.map((c) => (
          <div className="shot-row" key={c.name}>
            <div className="shot-info">
              <b>{c.name}</b>
              <div className="tagline">外貌：{c.appearance || "—"} · 关系：{c.relations || "—"} · 伏笔：{c.notes || "—"}</div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "script") {
    return (
      <div className="doc">
        <h4>剧本（LLM 生成，可在审批门给建议修订）</h4>
        {preview.script ?? "尚未生成"}
      </div>
    );
  }

  if (kind === "board") {
    if (!preview.shots.length) return <div className="empty">尚未生成分镜/分格表</div>;
    return (
      <>
        {preview.shots.map((sh, i) => (
          <div className="shot-row" key={sh.id}>
            <div className="shot-no">{i + 1}</div>
            <div className="shot-info">
              <b>{sh.description}</b>
              <div className="tagline">
                {sh.dialogue.length ? `对白：${sh.dialogue.join(" / ")}` : "无对白"} · 时长 {sh.duration}s（0=分格）
              </div>
            </div>
            <div className="shot-dur">{sh.id}</div>
          </div>
        ))}
        <div className="empty">分格 = duration 为 0 的镜头，一次分镜两分支复用。</div>
      </>
    );
  }

  if (kind === "panels" || kind === "frames" || kind === "typeset") {
    if (!preview.panels.length) return <div className="empty">尚未生成画面</div>;
    return (
      <div className="grid">
        {preview.panels.map((p, i) => (
          <div className="card" key={p.id}>
            <div className="thumb">
              <img src={p.url} alt={preview.shots[i]?.description ?? p.id} />
            </div>
            <div className="meta">
              <div className="t">{kind === "typeset" ? `排版页 ${i + 1}` : `分格 ${i + 1}`}</div>
              <div className="s">{preview.shots[i]?.description ?? p.id}</div>
              {kind === "typeset" && preview.shots[i]?.dialogue.length ? (
                <div>
                  {preview.shots[i].dialogue.map((d, j) => (
                    <span className={j ? "bubble tail" : "bubble"} key={j}>{d}</span>
                  ))}
                </div>
              ) : null}
              <div className="s">sha256 {p.sha256.slice(0, 12)}</div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "export") {
    return (
      <div className="doc">
        <h4>页面合成与导出</h4>
        {preview.export ? (
          <>
            已合成导出产物（{preview.panels.length} 格）。
            <br />
            <a href={preview.export.url} download="inkreel-export.bin">下载导出产物</a>
            <div className="s" style={{ color: "var(--muted)", fontSize: 12, marginTop: 8 }}>
              sha256 {preview.export.sha256.slice(0, 16)} · 互通桥：可移交视频分支 L1 动态化
            </div>
          </>
        ) : (
          "尚未导出"
        )}
      </div>
    );
  }

  if (kind === "clips" || kind === "final") {
    return (
      <div className="doc">
        <h4>{kind === "clips" ? "视频片段（L0~L3）" : "配音与合成"}</h4>
        {preview.final ? (
          <a href={preview.final.url} download="inkreel-final.bin">下载成片产物（mock）</a>
        ) : (
          "mock 阶段以假片段示意；真引擎接入后此处为逐镜头播放器与时间轴。"
        )}
      </div>
    );
  }

  return <div className="empty">暂无预览物</div>;
}
