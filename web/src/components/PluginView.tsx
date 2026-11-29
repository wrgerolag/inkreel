import type { Plugin } from "../types";

const capName: Record<string, string> = {
  llm: "剧本 / 分镜 / 修订计划 LLM",
  "image.anime": "动漫画面主引擎",
  video: "视频片段引擎",
  tts: "配音 TTS",
  typeset: "对白排版引擎",
  vlm: "漫画理解 VLM",
  depth: "深度视差",
};

export default function PluginView({ plugins }: { plugins: Plugin[] }) {
  return (
    <main>
      <div className="step-head">
        <h2>插件 · 模型后端</h2>
        <div className="desc">
          借鉴 DeepSeek Harness「Everything is a plugin」：引擎经能力路由解析，模型名只在配置/插件 manifest。
          当前注册以下插件（mock）；硬件升级后注册真引擎插件即可替换，内核零改动。
        </div>
      </div>
      <div className="stage">
        {plugins.map((p) => (
          <div className="plug" key={p.id}>
            <div>
              <div className="pn">{capName[p.capability] ?? p.capability}</div>
              <div className="pd">{p.id} · v{p.version} · 能力 {p.capability} · 显存 {p.vram_gb}GB</div>
            </div>
            <span className="lic">{p.license}</span>
          </div>
        ))}
        <p className="empty">
          完整模型矩阵与集成口径 Top 5 见《总体设计方案 v2》第 5 节；模型均不随工具自动下载。
        </p>
      </div>
    </main>
  );
}
