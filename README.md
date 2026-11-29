# 织影 InkReel

小说 / 漫画转中长视频与漫画的本地创作工具。采用「稳定内核 + 插件适配器」架构：内核不写死模型名，通过能力路由（llm / image / tts / typeset / video）调用插件；开发阶段默认使用 mock 插件，无需 GPU 或外部模型即可跑通完整流程。

## 能力

- 文本 / EPUB / 漫画页图片多种导入，步骤审批门（锁定 → 预览 → 批准 / 修订 / 回滚）
- 故事分析、分镜、画面生成、排版、配音与视频导出的完整流水线
- WebSocket 实时推送运行进度，Web UI 与 API 同源部署
- 分层配置：默认值 < `pipeline.yml` 项目配置 < 本次运行覆盖
- 项目级快照与产物持久化（SQLite + 文件系统）

## 目录结构

```
inkreel/              Python 内核：配置、状态机、编排器、会话、存储、API
  adapters/           插件契约基类
  api/                FastAPI 应用与 WebSocket
  core/               领域模型、能力路由、流水线与审批门
  plugins/            mock / ollama / comfyui / sdcpp / ffmpeg / gpt_sovits 适配器
prompts/              提示词模板
web/                  React + TypeScript + Vite 前端
tests/                单元测试与端到端测试
video-tool-design/    总体设计、技术选型与页面原型
pipeline.yml          项目配置（schema v2）
workflows/            工作流定义
```

## 快速开始

需要 Python 3.12+；前端开发需要 Node.js 与 pnpm。

```bash
# 安装 Python 依赖（含 API 与测试）
pip install -e ".[api,dev]"

# 运行测试
pytest

# 启动后端 API（默认 http://127.0.0.1:8000/docs）
uvicorn inkreel.api.app:app --reload

# 前端开发服务器（代理 /api 与 /ws 到 8000 端口）
cd web
pnpm install
pnpm dev

# 或构建前端，由后端直接托管静态页面
pnpm build
```

后端在 `web/dist` 存在时会自动挂载前端，因此构建后访问 `http://127.0.0.1:8000` 即可使用完整界面。

## 配置

`pipeline.yml` 定义能力需求、插件清单、执行预设、审批门策略、画布比例与产物目录。默认 `execution.preset: development`，仅启用 mock 插件；切换到 `local` 前需在 `plugins` 中登记真实引擎，并在 `plugin_options` 中填写本地地址或模型路径（凭据不要写入仓库）。

详细设计见 `video-tool-design/总体设计方案v2-集成漫画与图片生成.md`。
