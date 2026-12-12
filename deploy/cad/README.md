# 部署 Sculta MCP 服务

Gateway 提供管理页面和 MCP 接口。Worker 在关闭网络访问的容器内运行 Sculta。两者通过命名卷共享任务状态和模型文件。

## 配置服务

在仓库的 `deploy/cad` 目录复制 [.env.example](.env.example) 为 `.env`，填写 `BIND_ADDRESS`、`HTTP_PORT` 和 `PUBLIC_URL`。`PUBLIC_URL` 是浏览器和 Agent 访问的完整 HTTP(S) 源地址，端口默认为 8088。

```sh
docker compose pull gateway worker
docker compose up -d --no-build gateway worker
docker compose ps
```

两项服务健康后，在 `PUBLIC_URL` 下打开 `/admin`，设置管理密码并为各 Agent 创建独立口令。客户端连接 `/mcp`，`/healthz` 返回执行端状态。

已有部署沿用 Compose 项目名、`.env`、`state` 和 `artifacts` 数据卷。将 `CAD_VERSION` 设为 `2.0.0` 并一起更新 Gateway 和 Worker。使用旧 `compose.slim.yml` 的部署需要换成此版本的 Compose。已有旧版 Python 脚本需重新生成 Sculta-Pipe，已归档的 FCStd 可继续下载。镜像已在本机导入时可使用 [独立 Compose](compose.standalone.yml) 启动。

## 任务和数据

`state` 卷保留账号、队列和任务记录，`artifacts` 卷保留源脚本和模型文件。Worker 每次执行一个任务，默认超时 180 秒，成功产物默认保留最近 10 个任务。Sculta 启用封闭网格检查，由 Worker 导出 STEP、STL 和 3MF。
