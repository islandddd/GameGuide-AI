# 第三方声明

本项目 GameGuide AI 是在 [VideoDevour](https://github.com/datawhalechina/video-devour) 基础上的个人二次开发，不隶属于 VideoDevour 官方。

## VideoDevour

- 上游项目：https://github.com/datawhalechina/video-devour
- 许可证：MIT License，版权声明见仓库根目录 `LICENSE`（Copyright (c) 2025 bald0wang）
- 保留方式：原 LICENSE、原项目代码和原说明文档（备份为 `docs/UPSTREAM_README.md`）均保留，未删除、未替换。

## 主要直接依赖

依赖版本以 `pyproject.toml`、`requirements.txt` 和 `uv.lock` 为准，包括 FastAPI、React、Vite、yt-dlp、FunASR 相关库、Pillow、NumPy 等。各依赖遵循其自身开源许可证。前端图标使用 lucide-react（ISC 许可证）与 react-icons 中的 Feather 图标（MIT 许可证）。

## 本地运行说明

- 语音识别模型由本地运行环境按需下载，不包含在源码中。
- API Key、Cookie 和本地设置保存在本机 `settings.json`，已通过 `.gitignore` 排除，不应提交到 GitHub。
- 视频、截图和生成输出属于运行时文件，已加入忽略规则。
