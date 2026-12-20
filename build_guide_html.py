# -*- coding: utf-8 -*-
import argparse, base64, json, os, re, subprocess, html, shutil

parser = argparse.ArgumentParser(description="根据字幕JSON生成图文攻略HTML")
parser.add_argument("--video", default=r"test_input\BV1L34eemEkG_p9.mp4", help="视频文件路径")
parser.add_argument("--transcript", default="output/GameGuide_AI_测试/asr_transcript.json", help="字幕JSON路径")
parser.add_argument("--out", default="output/GameGuide_AI_测试", help="输出文件夹")
parser.add_argument("--title", default="【黑神话悟空】饮酒葫芦收集 p09 燃葫芦")
parser.add_argument("--source", default="https://www.bilibili.com/video/BV1L34eemEkG/?p=9")
parser.add_argument("--single-file", action="store_true", help="同时生成图片内嵌的单文件HTML")
parser.add_argument("--start", type=float, default=None, help="分段起始秒(可选)")
parser.add_argument("--end", type=float, default=None, help="分段结束秒(可选)")
args = parser.parse_args()

ff = os.environ.get("VIDEO_DEVOUR_FFMPEG", "ffmpeg")
video_path = args.video
out = args.out
imgdir = os.path.join(out, "images")
os.makedirs(imgdir, exist_ok=True)

def safe_dirname(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()[:60] or "攻略"

with open(args.transcript, encoding="utf-8") as f:
    data = json.load(f)

tr = data["transcript"]
# 分段过滤(保留原视频时间戳不变)
if args.start is not None or args.end is not None:
    lo = args.start if args.start is not None else 0.0
    hi = args.end if args.end is not None else float("inf")
    tr = [s for s in tr if float(s.get("end_time", s["start_time"])) > lo and float(s["start_time"]) < hi]
# 规则整理字幕：过滤明显过渡短句；时间相近(<1.5s)且以逗号结尾的短句与下一句合并。
# 只拼接原文，不改写、不添加视频外内容，时间戳取合并后第一句开始、最后一句结束。
FILLER_PREFIX = ("接下来", "然后呢", "那么接下来", "好，", "好。")
def _is_filler(text):
    t = (text or "").strip()
    return len(t) <= 4 and any(t.startswith(p) for p in FILLER_PREFIX)

steps = []
i = 0
while i < len(tr):
    cur = dict(tr[i])
    if _is_filler(cur["sentence"]):
        i += 1
        continue
    # 合并：当前句以逗号结尾且下一句开始时间距当前结束 <1.5s、且当前句较短
    while (
        i + 1 < len(tr)
        and _is_filler(tr[i]["sentence"]) is False
        and cur["sentence"].rstrip().endswith(("，", ","))
        and len(cur["sentence"]) < 18
        and float(tr[i + 1]["start_time"]) - float(cur.get("end_time", cur["start_time"])) < 1.5
        and not _is_filler(tr[i + 1]["sentence"])
    ):
        cur["sentence"] = cur["sentence"].rstrip() + tr[i + 1]["sentence"]
        cur["end_time"] = tr[i + 1].get("end_time", cur["end_time"])
        i += 1
    steps.append(cur)
    i += 1

prev_arr = None
for s in steps:
    start = float(s["start_time"])
    end = float(s.get("end_time", start + 1.0))
    # 在字幕时间窗内取 3 个候选点，优先用中点，过滤黑屏和与上一步几乎相同的画面
    candidates_ts = [start + (end - start) * f for f in (0.2, 0.5, 0.8)]
    chosen = None
    chosen_path = None
    for cand_idx, ts in enumerate(candidates_ts):
        tmp_path = os.path.join(imgdir, "_cand_%02d_%d.jpg" % (int(s["index"]), cand_idx))
        subprocess.run([ff, "-y", "-ss", str(ts), "-i", video_path,
                        "-frames:v", "1", "-an", "-q:v", "2", tmp_path], capture_output=True)
        if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            continue
        try:
            from PIL import Image
            import numpy as _np
            im = Image.open(tmp_path).convert("L").resize((32, 18))
            arr = _np.asarray(im, dtype=float)
            mean_bright = float(arr.mean())
        except Exception:
            mean_bright = 128.0
            arr = None
        if mean_bright < 12.0:
            continue
        dst = os.path.join(imgdir, "screenshot_%02d.jpg" % int(s["index"]))
        # 与上一步截图过于相似则跳过（除非已是最后一个候选）
        is_last = cand_idx == len(candidates_ts) - 1
        if prev_arr is not None and arr is not None and not is_last:
            try:
                diff = float(_np.mean(_np.abs(arr - prev_arr)))
            except Exception:
                diff = 999.0
            if diff < 3.0:
                continue
        import shutil
        shutil.copyfile(tmp_path, dst)
        chosen_path = dst
        chosen = arr
        break
    if chosen_path is None:
        # 兜底：中点截图
        ts = candidates_ts[1]
        dst = os.path.join(imgdir, "screenshot_%02d.jpg" % int(s["index"]))
        subprocess.run([ff, "-y", "-ss", str(ts), "-i", video_path,
                        "-frames:v", "1", "-an", "-q:v", "2", dst], capture_output=True)
        chosen_path = dst
        try:
            from PIL import Image
            import numpy as _np
            chosen = _np.asarray(Image.open(dst).convert("L").resize((32, 18)), dtype=float)
        except Exception:
            chosen = None
    # 清理临时候选文件（保留最终图）
    for cand_idx in range(len(candidates_ts)):
        tmp_path = os.path.join(imgdir, "_cand_%02d_%d.jpg" % (int(s["index"]), cand_idx))
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    prev_arr = chosen
    s["_img"] = "images/screenshot_%02d.jpg" % int(s["index"])

def fmt(sec):
    m = int(sec // 60)
    ss = sec - m * 60
    return "%02d:%04.1f" % (m, ss)

title = args.title
source = args.source

def _data_uri(path):
    with open(path, "rb") as fh:
        return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")

toc_items = []
rows = []
for i, s in enumerate(steps, 1):
    t = fmt(float(s["start_time"]))
    link = source + ("&t=" if "?" in source else "?t=") + str(int(float(s["start_time"])))
    anchor = "step-%d" % i
    short = html.escape(s["sentence"][:28])
    toc_items.append("<li><a href=\"#%s\">步骤%d：%s（%s）</a></li>" % (anchor, i, short, t))
    img_src = s["_img"]
    if args.single_file:
        img_src = _data_uri(os.path.join(out, s["_img"]))
    esc_sent = html.escape(s["sentence"])
    esc_link = html.escape(link)
    esc_t = html.escape(t)
    rows.append(
        "<tr id=\"%s\"><td>%d</td><td>%s</td><td><a href=\"%s\" target=\"_blank\" rel=\"noreferrer\">%s</a></td>"
        "<td><a href=\"%s\" target=\"_blank\" rel=\"noreferrer\"><img src=\"%s\" alt=\"截图%d\"></a></td></tr>"
        % (anchor, i, esc_sent, esc_link, esc_t, html.escape(img_src), html.escape(img_src), i)
    )

body = "".join(rows)
toc = "".join(toc_items)
segment_note = ""
if args.start is not None or args.end is not None:
    segment_note = "（本段：%s–%s，时间戳为原视频时间）" % (args.start, args.end)
page = (
    "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
    "<title>" + html.escape(title) + " - 攻略</title>"
    "<style>body{font-family:system-ui,sans-serif;max-width:960px;margin:24px auto;"
    "padding:0 16px;line-height:1.7;background:#111;color:#eee}"
    "a{color:#8ab4ff}table{width:100%;border-collapse:collapse}"
    "td,th{border:1px solid #333;padding:8px;vertical-align:top}"
    "img{max-width:360px;width:100%;height:auto;border-radius:6px;cursor:zoom-in}"
    "th{background:#1e3a5f;color:#fff}nav.toc{background:#1a1a1a;border:1px solid #333;"
    "border-radius:8px;padding:12px 16px;margin:16px 0}nav.toc li{margin:4px 0}</style></head><body>"
    "<h1>" + html.escape(title) + "</h1>"
    "<p>来源：<a href=\"" + html.escape(source) + "\" target=\"_blank\" rel=\"noreferrer\">" + html.escape(source) + "</a></p>"
    "<nav class=\"toc\"><strong>章节目录</strong><ol>" + toc + "</ol></nav>"
    "<h2>攻略步骤</h2><p>按视频讲解顺序整理，时间戳为原视频时间" + segment_note + "，"
    "截图取自对应字幕时间窗内筛选画面。点击截图可在新窗口放大，点击时间戳跳回原视频对应位置。</p>"
    "<table><tr><th>步骤</th><th>操作</th><th>时间戳</th><th>视频截图</th></tr>"
    + body +
    "</table><h2>注意事项</h2><p>路线以视频画面为准；"
    "若地点名称与当前版本不一致，请以游戏内地图为准。</p>"
    "</body></html>"
)

# 失败保护：任一步缺图就明确报错，不写坏HTML
missing = [s["_img"] for s in steps if not os.path.exists(os.path.join(out, s["_img"]))]
if missing:
    raise SystemExit("图片生成失败，缺失: %s（请检查视频路径和ffmpeg）" % ", ".join(missing[:5]))

with open(os.path.join(out, "攻略.html"), "w", encoding="utf-8") as f:
    f.write(page)
if args.single_file:
    with open(os.path.join(out, "攻略_单文件.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print("SINGLE_FILE: True")
else:
    print("SINGLE_FILE: False")

# 独立文件夹副本（按标题命名，便于整包复制）；仅在未指定自定义out时默认同步当前结果
try:
    titled_dir = os.path.join(os.path.dirname(out.rstrip("/\\")) or ".", safe_dirname(title))
    if os.path.abspath(titled_dir) != os.path.abspath(out):
        os.makedirs(os.path.join(titled_dir, "images"), exist_ok=True)
        shutil.copy2(os.path.join(out, "攻略.html"), os.path.join(titled_dir, "攻略.html"))
        for s in steps:
            src_p = os.path.join(out, s["_img"])
            if os.path.exists(src_p):
                shutil.copy2(src_p, os.path.join(titled_dir, s["_img"]))
        print("TITLED_DIR:", titled_dir)
except Exception as e:
    print("TITLED_COPY_WARN:", e)

print("STEPS:", len(steps))
for s in steps:
    print(s["index"], os.path.exists(os.path.join(out, s["_img"])), s["_img"])
print("HTML:", os.path.exists(os.path.join(out, "攻略.html")))
