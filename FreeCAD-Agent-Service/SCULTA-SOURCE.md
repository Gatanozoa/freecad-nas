# Sculta CLI 0.4.6

Worker 执行的 `/usr/local/bin/sculta` 来自以下固定版本，按 GPL-3.0-or-later 分发。许可全文见 [LICENSE](https://github.com/Gatanozoa/sculta/blob/739a894047181249f900253cc953dec98a517fd4/LICENSE) 和镜像中的 `/usr/share/licenses/sculta/LICENSE`。

- [对应源码、构建配置与依赖锁文件](https://github.com/Gatanozoa/sculta/tree/739a894047181249f900253cc953dec98a517fd4)
- [下载源码压缩包](https://github.com/Gatanozoa/sculta/archive/739a894047181249f900253cc953dec98a517fd4.tar.gz)
- [Worker 构建脚本](https://github.com/Gatanozoa/freecad-nas/blob/sculta/FreeCAD-Agent-Service/Dockerfile)。要获取本镜像使用的脚本，请将链接中的分支名 `sculta` 换为镜像标签 `org.opencontainers.image.revision` 中的提交号。

该构建直接编译固定版本的 sculta-cli。复现时在 Linux amd64 的 `rust:1.83-alpine` 环境执行以下命令。

```sh
apk add --no-cache git musl-dev
git init sculta
cd sculta
git fetch --depth=1 https://github.com/Gatanozoa/sculta.git 739a894047181249f900253cc953dec98a517fd4
git checkout --detach FETCH_HEAD
target=$(rustc -vV | sed -n 's/^host: //p')
RUSTFLAGS="-C target-feature=+crt-static" cargo build --locked --profile static-release --target "$target" -p sculta-cli
```
