# Oink 本机构建版：开发与更新

源码：`oink-development/oink`。日常分支：`my-edition`。`main` 只跟随上游，不做个人修改。`upstream` 的推送地址设为 `DISABLED`，防止误推。

## 同步与合并

先提交日常工作，确保 `git status --short` 为空。如果暂时不想提交，可自行使用带说明的 `git stash push -u`，之后再恢复。

```sh
git fetch upstream
git switch main
git merge --ff-only upstream/main
git push origin main
git switch my-edition
git merge main
```

遇到冲突时：逐个审阅 `git status` 列出的冲突文件，保留自己的修改并吸收上游变化；处理后 `git add <文件>`、`git commit`。需要取消此次合并时用 `git merge --abort`。不要对个人历史强制推送，也不要对 main 使用硬重置来掩盖分叉。

特别审阅 `rust-toolchain.toml`、`.node-version`、`package.json`、两个锁文件、`packaging/identity.json`、`packaging/update-trust.json`、macOS 原生打包代码及本地脚本。确保 Mac 自动更新仍为禁用，独立数据目录仍为 Oink Local；如果上游版本变化，同步 `inhouse_version` 到当前 `version`。上游新增组件或改变 Bundle 布局时，应同步本地脚本的装配逻辑。

## 测试与打包

在源码目录运行：

```sh
/opt/homebrew/bin/python3.14 scripts/package-local-macos.py
```

该入口要求工作区干净，从 HEAD 导出源码快照到仓库外，检查上游锁定的 Node/npm/Rust，使用上游 `build-support/build.py` 构建所有 Rust 产品目标和内嵌前端，运行前端测试，编译 File Provider、Finder Sync、粘贴助手和音频插件并运行音频原生测试，执行深度签名验证、许可证清单验证、后端私有状态启动/IPC smoke，最后生成压缩 DMG 和 SHA256SUMS。它不上传符号，不安装应用，不修改系统安全设置。

工具链保存在仓库外的 `../toolchains`，Cargo/npm 缓存保存在 `../cache`，每次完整源码快照、构建记录、符号、应用和 DMG 保存在 `../artifacts/<时间>-<提交>/`。第一次缺少 cargo-about 0.9.2 时脚本会安装到独立 Cargo 目录。CMake、Xcode 和锁定版本的 Node/npm 需已可用。

通过上述检查后，正常退出正在运行的本机构建版，使用 Finder 将新应用复制到应用程序。已有同名应用时先检查版本和签名，备份旧应用，不覆盖官方 Oink.app。不要通过应用内“安装更新”安装自己临时签名的 DMG，该入口验证官方签名。

安装后正常打开应用，再确认桌面界面、后端进程和 UI IPC 订阅；有第二台设备时重新测试键鼠、剪贴板、拖放和音频。确认之后 `git push origin my-edition`。

## 数据、权限与签名边界

本地版 Bundle ID 为 `com.hachiwii.oink.local`，数据位于 `~/Library/Application Support/Oink Local`，日志位于 `~/Library/Logs/Oink Local`，缓存位于 `~/Library/Caches/com.hachiwii.oink.local`。不会迁移或删除官方版数据。

当前上游官方打包入口要求维护者团队 `893V37X2CW` 的 Developer ID。该本地入口使用 ad-hoc 签名，无 Apple 团队身份、可信时间戳或公证。它适合本机个人开发，不能视作经过官方签名/公证的分发包。重新编译会改变临时签名身份，系统可能要求重新授权辅助功能等权限。只对本机构建版授予实际需要的权限。

Finder Sync 和 File Provider 已从源码编译并包含于应用，但本地签名没有可信团队 App Group 权限，因此这些集成不受支持；不得将其当作已工作的跨设备文件拖放能力。File Provider 上游还硬编码官方安装路径 `/Applications/Oink.app`，本地版使用独立名称，不能沿用该注册流程。

虚拟麦克风插件已从源码构建并完成离线测试，但自带安装流程明确要求官方团队签名，因此不安装系统 HAL 插件、不重启 Core Audio。普通系统音频捕获和播放与虚拟麦克风是不同路径，其实际跨设备可用性仍需双机测试。

辅助功能用于跨设备输入控制；输入监控用于读取本机输入事件（以实际系统提示为准）；局域网权限用于发现、配对和连接设备；音频捕获权限用于共享系统音频。未获授权前不能声称相关功能可用。

## 自动更新

上游默认更新源为 `https://updates.oink.hachiwii.com`，公钥和签名校验信任官方发布。未经调整的二次开发版本可能通过该渠道被官方版本替换。本分支将 `packaging/update-trust.json` 的 `mac.enabled` 设为 false，编译时关闭 Mac 更新信任配置，应用包也不设置 Sparkle 更新源。以后通过 fetch/merge、重新测试、重新打包和手工替换本地版应用升级。合并上游时必须检查此设置没有被恢复。
