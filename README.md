<p align="center"><img src="frontend/public/icon-512.png" width="120" alt="GameGuide AI 图标"></p>

# GameGuide AI · 游戏攻略生成工具

GameGuide AI 是一个基于 [VideoDevour](https://github.com/datawhalechina/video-devour) 二次开发的个人本地工具：输入一条 Bilibili 视频链接或本地视频文件，在本机完成语音识别、截图筛选和步骤整理，生成可双击打开的图文攻略 HTML。不需要部署网站，也不需要一直运行服务器。

## 它能做什么

- 粘贴 Bilibili 视频链接自动下载（需要联网，未登录时清晰度可能受限），或直接选择本地视频文件（本地视频不需要下载视频本身）
- 本地离线识别讲解语音并保留时间戳（不依赖原视频自带字幕或弹幕）
- 按字幕时间窗从视频中截取真实截图，过滤黑屏和重复画面
- 用简单规则整理字幕步骤（合并短句、去除过渡语），不编造视频外内容
- 生成带章节目录、步骤截图和可跳转时间戳的攻略 HTML
- 可选生成单文件 HTML（图片内嵌，复制一个文件即可查看）

## 效果图

![巫师3攻略概览](docs/images/gameguide-demo-1.png)

![巫师3攻略步骤截图](docs/images/gameguide-demo-2.jpg)

> 上面两张攻略图来自这个原视频的讲解内容：[巫师3重制版全部可攻略女性角色 - Bilibili](https://www.bilibili.com/video/BV1mBWj69EKG/)

![GameGuide AI 软件界面](docs/images/gameguide-ui.png)

## 当前界面

- 游戏攻略：视频输入、生成设置、模型设置、外观设置、进度显示、结果打开
- 偏好设置：保留原项目设置页，用于填写可选的文本/视觉模型配置

模型配置可以留空，但要先确认语音识别模式：选「离线」且 4 个本地模型已下好时，Paraformer 语音识别、FFmpeg 截图、关键词规则分类全程不用联网也不用 Key；选「在线」（程序默认）时需要联网并填写云厂商 Key。填好 Key 并打开文本模型开关（`llm_enabled`）后，生成时会按统一规则分批调用模型归纳总目标/前置条件/大目标/小目标标题，并校验不漏、不重、不乱序（正文始终是字幕原文；校验不通过或调用失败会自动回退本地规则）。仓库默认地址 https://api.deepseek.com、模型 deepseek-chat，默认值是 DeepSeek，可在设置里改成其他 OpenAI 兼容模型。视觉模型本次未接入，开关只保存配置，不参与攻略生成。

## 技术栈

- 后端：Python 3.12+、FastAPI、uv
- 前端：React、Vite、Tailwind CSS
- 语音识别：FunASR Paraformer（本地运行）
- 视频处理：yt-dlp、FFmpeg

## 安装和运行（Windows）

需要：Python 3.12+、Node.js、FFmpeg 可用。

```powershell
winget install Gyan.FFmpeg
git clone https://github.com/islandddd/GameGuide-AI.git
cd GameGuide-AI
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

## 模型和 API 怎么配（新手版）

> **最简单的方法（推荐）**：把这个 README、或者下面这句话，直接丢给 AI（比如 ChatGPT、DeepSeek、Qwen、Claude、OpenCode），让它帮你操作配置和运行：
>
> “帮我配置 GameGuide AI：按 README 安装，本地视频用离线模式，需要下载语音模型就告诉我链接，DeepSeek Key 用我给你的，不给就留空也能用，配好后启动给我看。”

不用自己一步步配。AI 会按服务器上的真实情况一步步引导你。

### 原理（看不懂可以跳过）

- **选对模式就不用 Key**：本地视频不用下载视频本身；识别选「离线」且 4 个本地模型已下好时，不联网、不要 Key；选「在线」（程序默认）时要联网并填云厂商 Key。
- **B站链接**必须联网下载视频，没登录清晰度可能低一点。
- **DeepSeek 文本模型**（可选）：填好 Key 并打开开关后，给标题分章更好；不打开也能生成，失败自动回退本地规则，正文永远是原字幕。

### 本地语音模型（离线时才需要）

- 语音模型在 **ModelScope（魔搭）** 下载，约 2GB，放到 `models/iic/`，只下一次。
- 4 个文件夹名按代码为准：`speech_paraformer-large-vad-punc-spk_asr_nat-zh-cn`、`speech_fsmn_vad_zh-cn-16k-common-pytorch`、`punc_ct-transformer_cn-en-common-vocab471067-large`、`speech_campplus_sv_zh-cn_16k-common`。
- 手动下也行：去 ModelScope 搜上面名字下载，解压后放进 `models/iic/`。脚本 `scripts/install_offline_asr.sh` 的主模型名可能不同，以这 4 个为准。
- 先装依赖再谈下载：`uv sync`（已声明 `funasr`、`modelscope`）。Windows 在设置页切离线，第一次生成时会提示下载。

### DeepSeek 文本模型（可选）

- 页面右侧「模型设置」里填，**别把 Key 写进代码或发截图出去**。
- 默认：地址 `https://api.deepseek.com`，模型 `deepseek-chat`。其他 OpenAI 兼容厂家改地址和模型名即可。
- 视觉模型（看图）本次未接入，开关只保存，不参与生成。

### 设置存在哪

项目根目录 `settings.json`（已忽略，不会传 GitHub）。API Key、Cookie 只留在本机。

## 输出位置

攻略默认生成在 `output/GameGuide_AI_测试/` 下，也可在页面中填写自定义输出文件夹。普通版 HTML 需要同目录的 `images/` 文件夹一起移动；单文件版可单独复制。

## 当前限制

- 本地规则模式实测示例：一条约 6 分钟的视频可完整跑通（实测得到 108 步、4 章、108 张截图，具体结果随视频内容变化）；更长或 4K 视频建议先小范围测试
- 截图采用时间窗候选 + 亮度/相似度过滤，不做视觉理解，个别步骤可能需要人工复核
- Bilibili 未登录时下载清晰度可能受限
- 视觉模型（看图理解）本次未接入；DeepSeek 文本模型可选用，只影响标题与分章，失败自动回退本地规则

## 常见问题

- **第一次生成很慢**：离线识别第一次要下载 FunASR Paraformer 模型（约 2GB），下完就快了；也可以在设置里切「在线」识别，零下载。
- **B站视频下不到高清**：未登录时清晰度受限，在设置里填 Bilibili 的 SESSDATA 即可，只存本机 `settings.json`，不会上传到 GitHub。

## 二次开发说明

本项目不是 VideoDevour 官方项目。原项目代码、文档和许可证保留在仓库中，根目录 LICENSE 未替换。详见 [NOTICE.md](NOTICE.md)。

原项目说明备份在 `docs/UPSTREAM_README.md`。
