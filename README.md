# 造物 Sculta 建模服务

Agent 通过 Streamable HTTP MCP 提交 Sculta-Pipe。Gateway 管理队列，Worker 执行建模并导出 STEP、STL、3MF 和 Sculta 源文件。Mobile 处理图文需求和尺寸确认。

| 服务 | GHCR 镜像 · linux/amd64 | 部署说明 |
| --- | --- | --- |
| CAD 网关 | `ghcr.io/gatanozoa/sculta-agent-gateway:2.0.0` | [部署 Gateway 和 Worker](deploy/cad/README.md) |
| CAD 执行器 | `ghcr.io/gatanozoa/sculta-agent-worker:2.0.0` | 与 Gateway 在同一个 Compose 项目中启动 |
| 移动工作台 | `ghcr.io/gatanozoa/sculta-mobile:0.11.0-ios.1` | [连接 CAD 服务并启动工作台](deploy/mobile/README.md) |

首次启动时通过 `/admin` 创建独立的 Agent 口令。Agent 连接 `/mcp`，健康检查地址为 `/healthz`。

## 模型脚本

使用毫米并把最终实体赋给 `result`。

```text
units("mm")
result = box(60, 30, 5, z0=0) | cut(cyl(3, 7, segs=64, z0=-1))
```

`submit_model` 接收 `script`、`description` 和 `request_id`。用 `get_job` 查询状态，成功后调用 `get_artifacts` 获取下载地址。相同请求重试沿用原 `request_id`。脚本中的文件导入已关闭，格式导出由 Worker 执行。

每次执行一个任务，各 Agent 访问自己的记录。默认保留最近十个成功任务的产物，保留数可在管理页调整。历史 FreeCAD 文件沿用原归档下载。旧 FreeCAD Python 任务需要按原需求生成 Sculta-Pipe 后提交。

## Sculta 源码与构建

Worker 中的 Sculta CLI 0.4.6 使用 GPL-3.0-or-later 许可证。[对应源码与 Cargo.lock](https://github.com/Gatanozoa/sculta/tree/739a894047181249f900253cc953dec98a517fd4)和[构建脚本](FreeCAD-Agent-Service/Dockerfile)可公开获取。镜像内的 `/usr/share/licenses/sculta/` 包含许可证和[源码获取说明](FreeCAD-Agent-Service/SCULTA-SOURCE.md)。

## 版本发布

`sculta` 分支的[发布流程](.github/workflows/sculta.yml)在 GitHub Actions 构建并验证三个镜像，仅发布表中的固定版本。若包需要鉴权，请先使用有 `read:packages` 权限的账号登录 `ghcr.io`。Mobile 的应用版本为 0.11.0，iOS 界面镜像标签为 `0.11.0-ios.1`。
