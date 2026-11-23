# 无签名本地重建交付记录

日期：2026-11-23。

## 结果与版本身份

1.8/1.9 的原始源码及完整发布包未能找回。此交付是基于最早留存源码 `v2.1.0`（`4149abf52d522308bfeac9a6ab9e6d34a2e20d96`）重建的本地版本，明确不是原版 1.8/1.9，也不是新的正式版本。

- 本地源码分支：`local/no-sign-rollback-20261123`。
- 版本：`2.1.0+local.nosign.20261123`。
- 实际程序：`G:/create program-codex/MediaFlow-local-nosign-20261123/MediaFlow.exe`。
- 实际构建：`20261123T071043Z-c9ddb58718b3`。
- 构建方式：PyInstaller 6.22.3、PySide6 6.11.2，One-folder；携带整个目录使用。
- 桌面入口：`通用下载器（无签名本地版）.lnk`，已重新读取并核对目标。

## 移除与保留

移除应用更新器、Ed25519/RSA 验签、更新源及公钥资源、发布签名脚本、更新界面、启动检查和发布工作流。四个旧更新 CLI 在 GUI 初始化之前明确返回退出码 2。未保留接受不可信软件更新的旁路。

新 EXE 的 PYZ 实际包含 378 个模块；独立检查未发现 `core.update_*`、`ui.update_dialog`、cryptography、cffi、pycparser 或频道资源。实际 EXE 的 Authenticode 状态为 `NotSigned`。第三方厂商原始工具及 DLL 未改写。

保留 Direct/HLS/DASH、媒体真实性评分、浏览器集成、媒体地址时效提示、HTTPS/TLS 校验、任务加密、完整文件哈希、媒体库、批量导入、音轨字幕与任务恢复。应用数据继续使用 `DATA_VERSION=2.1.0`，没有因本地版本后缀更换配置和 BrowserProfile 路径。

原分支 `fix/storage-duplicate-content-confirmation` 的 `9a5711425ad7e5428d8a59485e59625bd5224fa5` 保留不变。没有推送、合并、发布或修改远端正式资产。

## 实际验证

| 范围 | 实际结果 |
| --- | --- |
| 入口、真实主窗口、配置、品牌兼容及媒体 UI | 32 项通过，0 失败/错误/跳过，1.234 秒 |
| 扫描、清理、历史、批量导入/存储、轨道恢复及媒体库验证 | 120 项通过，0 失败/错误/跳过，28.526 秒 |
| Python 语法 | 98 个运行时/Spec 文件通过 |
| PowerShell 构建脚本解析及 Git 差异检查 | 通过 |
| 目录构建及实际 EXE 身份检查 | 通过；发布树 3133 文件完成摘要记录 |
| 打包 EXE 本地 Direct | 下载成功，675050 字节，完整解码退出码 0 |
| 打包 EXE 本地 HLS | 下载成功，675050 字节，完整解码退出码 0 |
| 打包 EXE 本地 DASH | 下载成功，675034 字节，完整解码退出码 0 |
| 打包 EXE 下载验收整体 | 28.593 秒，681 次 UI 心跳，最大心跳间隔 1.957 秒 |
| 默认用户数据下实际窗口启动 | 4.184 秒出现，5 次连续响应检查正常，程序留给用户使用 |

没有将上述分组数量拼接为完整项目全量回归结果，也没有重新下载各真实网站样本。

最初扩展测试有 3 项品牌路径失败：旧测试用展示版本 `APP_VERSION` 推导数据目录。调整为显式 `DATA_VERSION` 后保留原有完整断言，并在上述 32 项轮中通过。首次结果保留在历史调查目录，不删除。

## 数据保护与观察边界

配置、历史、批次和队列分别备份到本轮调查目录，数据库完整性检查通过。构建和验收的临时目录、PyInstaller 缓存和测试配置均在 G 盘。没有导出、复制或移动 BrowserProfile。

旧的 `dist-mediaflow-packaging-20261031` 实例在 15:00 被其原启动入口重新打开，导致原数据文件在重建期间正常更新。确认该实例身份后正常关闭，再备份最新 5 个文件，并在新 GUI 启动前逐一校验与原件一致。没有用早期备份覆盖用户最新数据。

没有证明原测试版卡死由签名功能造成。本次验证只证明所交付本地重建 EXE 成功启动、响应并完成三种本地协议下载；未对真实网站登录及全部历史功能宣称新验收通过。

## 证据

本轮独立目录：`.release-runs/local-no-sign-rebuild-20261123/`。

主要文件：`build.log`、`build-result.json`、`runtime-regression.log`、`retained-features-regression.log`、`local-build-verification.json`、`packaged-protocols-summary.json`、`packaged-protocols/result.json`、`actual-gui-startup.json`、`latest-user-data-backup.json`。

没有调用 SignPath、使用生产签名凭据或进行任何软件发布。
