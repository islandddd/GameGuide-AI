# GameGuide AI · 游戏攻略生成工具

GameGuide AI 是一个基于 [VideoDevour](https://github.com/datawhalechina/video-devour) 二次开发的个人本地工具：输入一条 Bilibili 视频链接或本地视频文件，在本机完成语音识别、截图筛选和步骤整理，生成可双击打开的图文攻略 HTML。不需要部署网站，也不需要一直运行服务器。

## 它能做什么

- 粘贴 Bilibili 视频链接自动下载，或直接选择本地视频文件
- 本地离线识别讲解语音并保留时间戳（不依赖原视频自带字幕或弹幕）
- 按字幕时间窗从视频中截取真实截图，过滤黑屏和重复画面
- 用简单规则整理字幕步骤（合并短句、去除过渡语），不编造视频外内容
- 生成带章节目录、步骤截图和可跳转时间戳的攻略 HTML
- 可选生成单文件 HTML（图片内嵌，复制一个文件即可查看）

## 效果图

![巫师3攻略概览](docs/images/gameguide-demo-1.png)

![巫师3攻略步骤截图](docs/images/gameguide-demo-2.jpg)

> 上面两张效果图来自这个原视频的讲解内容：[巫师3重制版全部可攻略女性角色 - Bilibili](https://www.bilibili.com/video/BV1mBWj69EKG/)

## 当前界面

- 游戏攻略：视频输入、生成设置、模型设置、外观设置、进度显示、结果打开
- 偏好设置：保留原项目设置页，用于填写可选的文本/视觉模型配置

模型配置可以留空。留空时使用本地离线流程：Paraformer 语音识别、FFmpeg 截图、关键词规则分类，不需要网络也不需要 Key。填好 Key 并启用 DeepSeek 文本模型后，生成时会按统一规则分批归纳总目标/前置条件/大目标/小目标标题（正文始终是字幕原文；编号校验不通过或调用失败会自动回退本地规则），地址默认 https://api.deepseek.com，模型默认 deepseek-chat。视觉模型本次未接入，开关只保存配置，不参与攻略生成。

## 技术栈

- 后端：Python 3.12+、FastAPI、uv
- 前端：React、Vite、Tailwind CSS
- 语音识别：FunASR Paraformer（本地运行）
- 视频处理：yt-dlp、FFmpeg

## 安装和运行（Windows）

需要：Python 3.12+、Node.js、FFmpeg 可用。

```powershell
winget install Gyan.FFmpeg
cd D:\video-devour
uv sync
```

开发模式启动：

```powershell
uv run python backend/api/main.py
cd frontend
npm install
npm run dev
```

本机已验证可用的双击方式：直接双击项目根目录的 `启动攻略工具.bat`，它会启动后端（8000 端口）并打开攻略页面。关闭黑色窗口即停止。

## 输出位置

攻略默认生成在 `output/GameGuide_AI_测试/` 下，也可在页面中填写自定义输出文件夹。普通版 HTML 需要同目录的 `images/` 文件夹一起移动；单文件版可单独复制。

## 当前限制

- 已验证：一条约 6 分钟的视频可完整跑通（108 步、4 章、108 张截图）；更长或 4K 视频建议先小范围测试
- 截图采用时间窗候选 + 亮度/相似度过滤，不做视觉理解，个别步骤可能需要人工复核
- Bilibili 未登录时下载清晰度可能受限
- 视觉模型（看图理解）本次未接入；DeepSeek 文本模型可选用，只影响标题与分章，失败自动回退本地规则

## 二次开发说明

本项目不是 VideoDevour 官方项目。原项目代码、文档和许可证保留在仓库中，根目录 LICENSE 未替换。详见 [NOTICE.md](NOTICE.md)。

原项目说明备份在 `docs/UPSTREAM_README.md`。
