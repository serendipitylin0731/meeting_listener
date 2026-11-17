# 项目专用 FFmpeg 工具

打包时运行 `python -m scripts.fetch_media x86_64` 和 `python -m scripts.fetch_media aarch64`；脚本从 FFmpeg-Builds 项目下载预构建的 FFmpeg 8.1 GPL 版本（`autobuild-2026-11-16-15-29`），核对锁定 SHA-256 后仅提取 `ffmpeg` 和 `ffprobe`。应用按 CPU 架构优先使用本目录中的对应工具；本目录没有匹配构建时才使用系统 PATH。

构建与源码信息：https://github.com/FFmpeg-Builds/FFmpeg-Builds 。FFmpeg 源码：https://ffmpeg.org/download.html 。本二进制构建按 GPL 许可分发；分发这些二进制时，应同时遵守其适用许可证、源码和第三方组件要求。下载使用固定版本和 SHA-256。两个二进制将大部分编解码依赖静态链接，但仍依赖目标系统 glibc（最低 2.28）。
