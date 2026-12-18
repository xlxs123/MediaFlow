# MediaFlow 无签名图文版

Windows x64 桌面媒体下载与本地媒体管理工具，使用 Python、PySide6 和 WebView2。本分支对应 `2.1.0+local.imagepost.20261123`，包含抖音静态图文转 MP4；软件签名与在线软件更新功能已移除。

- [当前无签名图文版下载](https://github.com/xlxs123/MediaFlow-Releases/releases/tag/v2.1.0-local.imagepost.20261123)
- [当前版本源码](https://github.com/xlxs123/MediaFlow/tree/v2.1.0-local.imagepost.20261123)
- [公开源码仓库](https://github.com/xlxs123/MediaFlow)

这是独立预发布版，未替换历史 v2.1.0 正式资产和旧稳定更新频道。仓库 `main` 的历史签名版本与本分支不同；需要本版时请使用上面的精确版本链接。

## 使用

下载 `MediaFlow-2.1.0-local-imagepost.20261123-windows-x64.zip`，解压**整个目录**后运行 `MediaFlow.exe`。移动时保留 `_internal`、`tools`、`licenses` 等所有文件。GitHub 的 “Source code” ZIP 是源码，不是 Windows 可运行程序。

在“自动查找媒体”打开具体作品并确认候选；批量链接通过原任务队列管理。图文候选可设置每图展示时间（默认 3 秒，0.5–30 秒），按图片顺序合成 MP4，并加入可用配乐；无配乐时生成静音视频。这是新合成的视频，不冒充原站原生视频。详见 [图文说明](DOUYIN_IMAGEPOST.md)。

保留 Direct HTTP、HLS、DASH、Bilibili 音视频合并、浏览器媒体发现、批量导入、任务恢复、音轨字幕、命名分类、媒体库历史及空间管理。网站是否可用取决于实际媒体结构和合法会话；不绕过 DRM、登录或访问限制。

本版没有“更新与版本管理”、软件更新验签或云签名入口。发布页的 SHA-256 用于完整性核对，不是发布者数字签名。第三方厂商组件的原有签名保持原样。

应用数据仍使用 `%APPDATA%/MediaFlow/2.1.0`。旧程序与本版不要同时使用同一数据目录；切换前正常关闭程序并备份设置、历史和队列。本版不自动覆盖或迁移用户媒体、登录状态。

## 开发与构建

验收环境使用 Windows x64、Python 3.14、PySide6 6.11.2 和 PyInstaller 6.22.3，依赖见 `requirements.txt`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m unittest tests.test_douyin_image_post tests.test_image_post_download tests.test_image_post_integration
```

`build.ps1` 是离线本地构建脚本，不再接受旧版 `-SkipTests` 参数，不联网下载工具、不签名、不发布，也不覆盖现有输出目录。构建前需准备 `tools` 下的固定工具、原生 WebView2 宿主及回收站辅助程序，并用 `-ResourceDirectory` 指向含 `licenses` 的完整资源目录；可从本版完整便携包准备这些依赖。

```powershell
.\build.ps1 -OutputDirectory '..\MediaFlow-custom' `
  -EvidenceDirectory '.release-runs\my-build' `
  -ResourceDirectory '<已解压的完整便携包目录>'
```

当前脚本将输出/缓存限制在项目工作区范围，默认面向现有 G 盘工作区；换盘开发时需先调整脚本中相应路径约束。它不是无需准备资源即可联网构建的通用安装器。

## 验证与文档

图文定点 20 项、相关兼容 90 项分别通过，两组有重叠，不相加。已验收的打包 EXE 通过本地图片/配乐合成、Direct/HLS/DASH 下载及完整解码；两条真实抖音样本的源码 WebView2 验证单独记录，不能当作所有网站或最终 EXE 的公网全量验收。

详见 [图文交付记录](DOUYIN_IMAGEPOST_DELIVERY.md)、[无签名重建说明](LOCAL_ROLLBACK.md)、[工具](MEDIAFLOW_TOOLS.md)、[批量任务](MEDIAFLOW_BATCH_IMPORT.md)、[媒体库](MEDIAFLOW_LIBRARY.md) 和 [空间管理](MEDIAFLOW_STORAGE.md)。

应用自编源码保留 [MIT License](LICENSE)。Qt、FFmpeg、yt-dlp 等各自适用其许可证，整个二进制包不声称仅适用 MIT；详见 [第三方声明](THIRD_PARTY_NOTICES.md) 和包内 `licenses`。
