# 造物移动建模工作台

独立于 Sculta 执行服务的移动网页：用户提交图文需求，NAS 调用兼容 Chat Completions 的云端模型生成脚本，通过 Sculta MCP 排队建模，最后将模型独立归档。

## 部署

app 和 orchestrator 共用 `ghcr.io/gatanozoa/sculta-mobile:0.11.0-ios.1` 镜像，支持 Linux amd64。按[部署指南](../deploy/mobile/README.md)配置 Sculta MCP 地址、Agent 口令及用于加密模型配置的 Fernet 密钥，再启动工作台。

## 交互

- 创建页作为首页，通过对话输入尺寸、结构和修改要求。
- “＋”添加JPEG、PNG、WebP参考图，最多4张、每张10MB，不支持直接导入PDF/CAD文件。
- 下拉选择模型；API地址、模型名、Key统一在设置页配置。Key在NAS加密保存，不回显到页面。
- 固定零件快捷测试不调用收费模型。
- 展示实际处理阶段、排队、失败及取消状态；成功后显示实际STL缩略图，点击进入三维/三视图弹窗。
- 建模归档后可下载 STL、STEP、3MF 和 Sculta 源文件。连续修改生成独立版本，刷新后可恢复对话。
- 任务详情保留生成脚本、错误原因、用量和项目删除入口。

三视图是网格正交投影，用于结构核对，不是加工图。尺寸与可打印性需人工复核。模型修改基于上一版本脚本重新执行；已归档模型不受CAD执行服务最近十个产物保留策略影响。

## 尺寸确认与界面诊断

可以先在会话里讨论用途、结构和取舍。方案明确后，助手会根据照片和文字整理建议尺寸、单位和来源，发出尺寸确认卡。

打开「预览与确认尺寸」即可拖动滑块。轨道标出参考值和当前值。草模按尺寸卡中的结构方案组合外形、孔槽和台阶，拖动时实时更新。点击「确认尺寸并建模」后，Sculta 使用同一结构方案和确认值生成完整模型，并处理卡片注明的螺纹牙型等细节。只有脚本方案时，尺寸卡仍可展示带参考值的局部尺寸。

在设置的「连接与存储」中可查看客户端和服务端版本，或检查界面更新。移动键盘遮挡输入栏时，可在会话页复现后打开「键盘与窗口诊断」查看窗口变化记录。

## 数据与运行

两个容器共享 `mobile-data` 持久卷。app 提供网页/API；orchestrator调用模型、提交MCP、独立归档模型。仅单个orchestrator处理任务；与其他Agent共用CAD服务的全局队列。

HTTPS用于保护登录、Key提交、图片和模型传输；Fernet磁盘加密不能代替传输加密。备份时应同时保存 `mobile-data` 卷及其对应的 `MASTER_KEY`。

## 开发测试

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p 'test_*.py' -v
python -m pip install playwright==1.64.1
python -m playwright install chromium
python tests/browser_chat.py
python tests/browser_provider_settings.py
python tests/browser_failed_details.py
```

浏览器测试使用隔离临时数据和本地网格，不调用NAS或收费模型。设置 `BROWSER_CHANNEL=msedge` 可使用已安装的Edge。

前端离线随镜像提供Three.js 0.180.0，许可证在 `mobile/web/vendor/LICENSE`；`tests/assets.py` 从官方npm发行包校验SHA-512后更新资源。

### Open Intelligent UI

尺寸卡片在浏览器内按需加载随镜像提供的 Open Intelligent UI Web 0.5.0。

重建 `mobile/web/vendor/iui.js` 时，在临时目录安装 `@open-intelligent-ui/web@0.5.0`、`@open-intelligent-ui/core@0.5.0`、`@ui-sdk/web@0.1.0-beta.13`、`@ui-sdk/core@0.1.0-beta.13` 和 `esbuild@0.28.2`。入口文件 entry.js 内容为 `export {mount} from "@open-intelligent-ui/web"`。运行 `esbuild entry.js --bundle --format=esm --minify --legal-comments=eof --outfile=iui.js`，将产物与对应许可证放入 vendor 目录。
