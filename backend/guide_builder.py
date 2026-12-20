# -*- coding: utf-8 -*-
"""攻略生成核心：字幕整理 -> 时间窗选图 -> 图文HTML。由后台调用，逻辑与已验证脚本一致。"""
import base64
import html as _html
import json
import os
import re
import shutil
import subprocess


def safe_dirname(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()[:60] or "攻略"


FILLER_PREFIX = ("接下来", "然后呢", "那么接下来", "好，", "好。")


def _is_filler(text):
    t = (text or "").strip()
    return len(t) <= 4 and any(t.startswith(p) for p in FILLER_PREFIX)


def tidy_steps(transcript, tidy=True):
    if not tidy:
        return [dict(s) for s in transcript]
    steps = []
    i = 0
    while i < len(transcript):
        cur = dict(transcript[i])
        if _is_filler(cur["sentence"]):
            i += 1
            continue
        while (
            i + 1 < len(transcript)
            and not _is_filler(transcript[i]["sentence"])
            and cur["sentence"].rstrip().endswith(("，", ","))
            and len(cur["sentence"]) < 18
            and float(transcript[i + 1]["start_time"]) - float(cur.get("end_time", cur["start_time"])) < 1.5
            and not _is_filler(transcript[i + 1]["sentence"])
        ):
            cur["sentence"] = cur["sentence"].rstrip() + transcript[i + 1]["sentence"]
            cur["end_time"] = transcript[i + 1].get("end_time", cur["end_time"])
            i += 1
        steps.append(cur)
        i += 1
    return steps


def fmt(sec):
    m = int(sec // 60)
    ss = sec - m * 60
    return "%02d:%04.1f" % (m, ss)


def _clip(text, n):
    """标题统一截断：避免本地规则直接摘原字幕分句造成超长标题撑破页面"""
    t = (text or "").strip()
    return t if len(t) <= n else t[:n] + "…"


GUIDE_RULES = (
    "整理规则：大目标=一段完整阶段（前往/战斗/开箱取得等），按字幕顺序划分；"
    "小目标=一步字幕对应的动作，标题用动词+对象；"
    "只能使用字幕中出现过的地点、敌人、道具和结果，不得编造坐标、数值、奖励和打法；"
    "每步保留原文、起止时间和真实截图；模型失败时自动回退本地关键词规则。"
)


def _llm_titles(steps, title):
    """可选文本模型增强：分批归纳大目标/小目标。

    只读取字幕原文生成标题与分组，不改写正文。未启用、未填 Key 或调用失败时
    返回空，调用方自动回退本地关键词规则。Key 仅从本机 settings 读取，不写入 HTML。
    """
    try:
        from backend.algorithm.settings_store import load_settings
        s = load_settings()
    except Exception:
        return {"status": "off"}
    if not s.get("llm_enabled"):
        return {"status": "off"}
    api_key = (s.get("llm_api_key") or "").strip()
    api_url = (s.get("llm_api_url") or "https://api.deepseek.com").strip().rstrip("/")
    model = (s.get("llm_model_type") or "deepseek-chat").strip() or "deepseek-chat"
    if not api_key:
        return {"status": "off"}

    def call_chunk(chunk, offset):
        numbered = "\n".join(
            "%d. %s" % (offset + i + 1, str(st.get("sentence", ""))[:120])
            for i, st in enumerate(chunk)
        )
        prompt = (
            "你是游戏攻略编辑。按下面规则把带编号的字幕整理成人工攻略结构：\n"
            + GUIDE_RULES + "\n"
            "输出要求：大目标按阶段顺序分组，每个小目标对应一步；每一步编号必须且只能出现一次，"
            "不要漏步、不要重复、不要调换顺序，编号用字幕前面的全局编号。\n"
            "步骤标题不超过18字，用动词+对象，如传送到遗念壁、击败壮汉、开启箱子、获得燃葫芦；"
            "大目标名不超过18字；overall_goal不超过30字，只在字幕明确说明总目标时填写，否则留空；"
            "prerequisites只填字幕明确提到的前置（如从哪个土地庙传送），没有就留空数组；"
            "每个大目标的result只填该阶段在字幕中明确出现的结果或完成标志，没有就留空字符串。\n"
            "只输出JSON，不要解释：{\"overall_goal\":\"\",\"prerequisites\":[],\"titles\":[\"每步一个短标题，按编号顺序\"],\"chapters\":[{\"title\":\"大目标名\",\"result\":\"完成标志或空\",\"steps\":[全局编号]}]}\n"
            "视频标题：" + str(title)[:80] + "\n" + numbered
        )
        try:
            import urllib.request
            data = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            }).encode("utf-8")
            req = urllib.request.Request(
                api_url + "/chat/completions", data=data, method="POST",
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", content, re.S)
            if not m:
                return {}
            parsed = json.loads(m.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    titles = {}
    chapters = []
    overall_goal = ""
    prerequisites = []
    ok_chunks = 0
    for start in range(0, len(steps), 40):
        chunk = steps[start:start + 40]
        parsed = call_chunk(chunk, start)
        if not parsed:
            continue
        ok_chunks += 1
        raw_titles = parsed.get("titles") or []
        if isinstance(raw_titles, dict):
            for key, val in raw_titles.items():
                try:
                    idx = int(key)
                except Exception:
                    continue
                if not (isinstance(val, str) and val.strip()):
                    continue
                # 兼容模型返回全局编号或本批内编号两种写法
                if start + 1 <= idx <= start + len(chunk):
                    titles[idx] = val.strip()[:24]
                elif 1 <= idx <= len(chunk):
                    titles[start + idx] = val.strip()[:24]
        elif isinstance(raw_titles, list):
            for i, tval in enumerate(raw_titles[:len(chunk)]):
                if isinstance(tval, str) and tval.strip():
                    titles[start + i + 1] = tval.strip()[:24]
        # 总目标/前置不在第一批时常为空，允许后续批次补充；前置去重
        if not overall_goal:
            goal = str(parsed.get("overall_goal") or "").strip()
            if goal:
                overall_goal = goal[:60]
        for pre in parsed.get("prerequisites") or []:
            if isinstance(pre, str) and pre.strip():
                p = pre.strip()[:60]
                if p not in prerequisites:
                    prerequisites.append(p)
        for item in parsed.get("chapters") or []:
            if not isinstance(item, dict):
                continue
            nums = []
            for xval in item.get("steps") or []:
                try:
                    num = int(xval)
                except Exception:
                    continue
                if 1 <= num <= len(chunk) and num < start + 1:
                    num = start + num
                if start + 1 <= num <= start + len(chunk) and num not in nums:
                    nums.append(num)
            if not nums:
                continue
            chapters.append({
                "title": str(item.get("title") or "").strip()[:24],
                "steps": sorted(nums),
                "result": str(item.get("result") or item.get("goal") or "").strip()[:80],
            })
    return {
        "titles": titles,
        "chapters": chapters,
        "model": model,
        "overall_goal": overall_goal,
        "prerequisites": prerequisites[:5],
        "status": "ok" if ok_chunks else "failed",
    }


def build_guide(video_path, transcript_path, out_dir, title, source,
                single_file=False, tidy=True, dedup=True, shots_per_step=3):
    if not os.path.exists(video_path):
        raise FileNotFoundError("找不到视频文件: %s" % video_path)
    if not os.path.exists(transcript_path):
        raise FileNotFoundError("找不到字幕文件: %s" % transcript_path)
    ff = os.environ.get("VIDEO_DEVOUR_FFMPEG", "ffmpeg")
    imgdir = os.path.join(out_dir, "images")
    os.makedirs(imgdir, exist_ok=True)

    with open(transcript_path, encoding="utf-8") as f:
        data = json.load(f)
    tr = data["transcript"]
    steps = tidy_steps(tr, tidy=tidy)
    if not steps:
        raise ValueError("字幕为空，无法生成攻略")

    # 截图密度：1~5 张候选，均匀分布在字幕时间窗内（默认3，与已验证逻辑一致）
    n = max(1, min(5, int(shots_per_step or 3)))
    fracs = [0.2 + 0.6 * (k / (n - 1)) if n > 1 else 0.5 for k in range(n)]

    prev_arr = None
    for s in steps:
        start = float(s["start_time"])
        end = float(s.get("end_time", start + 1.0))
        candidates_ts = [start + (end - start) * f for f in fracs]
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
            is_last = cand_idx == len(candidates_ts) - 1
            if dedup and prev_arr is not None and arr is not None and not is_last:
                try:
                    diff = float(_np.mean(_np.abs(arr - prev_arr)))
                except Exception:
                    diff = 999.0
                if diff < 3.0:
                    continue
            shutil.copyfile(tmp_path, dst)
            chosen_path = dst
            chosen = arr
            break
        if chosen_path is None:
            ts = candidates_ts[len(candidates_ts) // 2]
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
        for cand_idx in range(len(candidates_ts)):
            tmp_path = os.path.join(imgdir, "_cand_%02d_%d.jpg" % (int(s["index"]), cand_idx))
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        prev_arr = chosen
        s["_img"] = "images/screenshot_%02d.jpg" % int(s["index"])

    def _data_uri(path):
        with open(path, "rb") as fh:
            return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")

    # 按语义阶段分章：不按时间硬切，只按字幕里实际出现的词分类，原文不改写
    PHASES = [
        ("loot", "开箱取得", ("获得", "开启", "箱子", "拾取", "拿到")),
        ("fight", "击败守卫", ("打倒", "击败", "消灭", "壮汉", "战斗")),
        ("route", "前往获取点", ("跳到", "跳下", "视角", "顺着", "沿着", "前进", "走到", "路线", "圆柱", "传送", "土地庙")),
    ]

    def phase_of(text):
        for key, _label, kws in PHASES:
            if any(k in text for k in kws):
                return key
        return None

    chapters = []
    cur_key = None
    cur = []
    for s in steps:
        ph = phase_of(s["sentence"]) or cur_key or "route"
        if cur and ph != cur_key:
            chapters.append((cur_key, cur))
            cur = [s]
            cur_key = ph
        else:
            cur.append(s)
            cur_key = ph
    if cur:
        chapters.append((cur_key, cur))
    # 单步的非里程碑章并入上一章，避免出现只有一步的碎章
    merged = []
    for key, ch in chapters:
        if merged and len(ch) == 1 and key == "route":
            merged[-1][1].extend(ch)
        else:
            merged.append([key, list(ch)])
    chapters = [(k, c) for k, c in merged]
    phase_label = {k: v for k, v, _ in PHASES}

    # 可选文本模型增强：校验编号覆盖/去重/顺序后重建大目标；不完整就整组回退本地规则
    llm = _llm_titles(steps, title)
    llm_titles = llm.get("titles", {}) if isinstance(llm, dict) else {}
    llm_chapters = llm.get("chapters", []) if isinstance(llm, dict) else []
    llm_overall_goal = str(llm.get("overall_goal") or "").strip() if isinstance(llm, dict) else ""
    llm_prerequisites = [str(x) for x in (llm.get("prerequisites") or []) if str(x).strip()] if isinstance(llm, dict) else []
    llm_model = str(llm.get("model") or "") if isinstance(llm, dict) else ""
    llm_used = False
    llm_status = str(llm.get("status") or "") if isinstance(llm, dict) else ""
    llm_results = {}  # ci -> result
    if llm_chapters:
        rebuilt = []
        used = []
        ok = True
        for item in llm_chapters:
            nums = []
            for xval in item.get("steps") or []:
                try:
                    n = int(xval)
                except Exception:
                    ok = False
                    break
                # 编号必须落在 1..总步数内，越界或非数字一律视为模型输出不可信
                if not 1 <= n <= len(steps):
                    ok = False
                    break
                if n not in nums:
                    nums.append(n)
            if not ok:
                break
            if not nums:
                continue
            nums = sorted(nums)
            grp = [steps[n - 1] for n in nums]
            used.extend(nums)
            rebuilt.append((str(item.get("title") or "").strip()[:24], grp, str(item.get("result") or "").strip()[:80]))
        # 必须恰好覆盖 1..N 且按字幕顺序排列：不缺、不重、不越界、不乱序
        covered_ok = ok and bool(rebuilt) and used == list(range(1, len(steps) + 1))
        if covered_ok:
            chapters = [(t, g) for t, g, _r in rebuilt]
            llm_results = {i + 1: r for i, (_t, _g, r) in enumerate(rebuilt) if r}
            phase_label = {}
            llm_used = True
        elif llm_titles:
            # 覆盖不全时只借用标题，不采用分组，避免步骤丢失或乱序
            llm_results = {}

    def step_label(text):
        parts = re.split(r"[，。！；]", text)
        parts = [p.strip() for p in parts if p.strip()]
        if not parts:
            return text
        label = parts[0]
        if len(label) < 6 and len(parts) > 1:
            label = parts[0] + "，" + parts[1]
        return label

    def local_title(text):
        # 本地规则标题：原字幕第一分句，超长截断，避免撑破页面
        return _clip(step_label(text), 18)

    toc_items = []
    body_parts = []
    chapter_meta = []
    global_no = 0
    for ci, (ckey, ch) in enumerate(chapters, 1):
        ch_anchor = "chapter-%d" % ci
        # 章标题：模型章节名优先；否则用阶段标签 + 该章首句字幕片段（都取自字幕原文）
        excerpt = _clip(step_label(ch[0]["sentence"]), 14)
        if ckey in ("route", "fight", "loot") or not ckey:
            ch_title = "%s · %s" % (phase_label.get(ckey, "攻略步骤"), excerpt)
        else:
            # 模型章节名（已限制长度），不再拼接首句，避免重复与超长
            ch_title = _clip(ckey, 18)
        ch_range = "%s – %s" % (fmt(float(ch[0]["start_time"])), fmt(float(ch[-1].get("end_time", ch[-1]["start_time"]))))
        chapter_meta.append((ci, ch_title, ch_range, len(ch)))
        ch_result_html = ""
        if llm_results.get(ci):
            ch_result_html = "<p class=\"ch__result\">完成标志：%s</p>" % _html.escape(llm_results[ci])
        sub_items = []
        for j, s in enumerate(ch, 1):
            g_no = sum(len(c) for _k, c in chapters[:ci - 1]) + j
            sub_items.append(
                "<li><a href=\"#step-%d\">%d.%d %s</a></li>"
                % (g_no, ci, j, _html.escape(_clip(llm_titles.get(g_no) or local_title(s["sentence"]), 20)))
            )
        toc_items.append(
            "<li><a href=\"#%s\">第%d章 %s</a><ul>%s</ul></li>"
            % (ch_anchor, ci, _html.escape(ch_title), "".join(sub_items))
        )
        body_parts.append(
            "<section class=\"ch\" id=\"%s\" data-kind=\"%s\"><h2><span class=\"ch__no\">%d</span>%s<span class=\"ch__range\">%s</span></h2>%s"
            % (ch_anchor, _html.escape(ckey), ci, _html.escape(ch_title), _html.escape(ch_range), ch_result_html)
        )
        for j, s in enumerate(ch, 1):
            global_no += 1
            start_t = float(s["start_time"])
            end_t = float(s.get("end_time", start_t))
            t = fmt(start_t)
            t_range = "%s – %s" % (fmt(start_t), fmt(end_t))
            if source:
                link = source + ("&t=" if "?" in source else "?t=") + str(int(start_t))
                jump_html = ("<a class=\"step__jump\" href=\"%s\" target=\"_blank\" rel=\"noreferrer\">▶ %s 回到原视频</a>"
                             % (_html.escape(link), _html.escape(t)))
            else:
                # 本地视频没有原视频链接，只显示时间，避免出现点不开的死链
                jump_html = "<span class=\"step__jump\">本地视频 %s</span>" % _html.escape(t)
            img_src = s["_img"]
            step_title = _clip(llm_titles.get(global_no) or local_title(s["sentence"]), 20)
            body_parts.append(
                "<article id=\"step-%d\" class=\"step\"><h3 class=\"step__label\"><span class=\"step__no\">%d.%d</span>%s</h3>"
                "<p class=\"step__meta\"><time datetime=\"PT%.1fS\">%s</time>%s</p>"
                "<p class=\"step__raw\">原文：%s</p>"
                "<figure class=\"step__shot\"><a href=\"%s\" target=\"_blank\" rel=\"noreferrer\"><img src=\"%s\" alt=\"步骤 %d.%d 截图\"></a><figcaption>截图 %s</figcaption></figure></article>"
                % (global_no, ci, j, _html.escape(step_title),
                   start_t, _html.escape(t_range), jump_html,
                   _html.escape(s["sentence"]),
                   _html.escape(img_src), _html.escape(img_src), ci, j, _html.escape(t))
            )
        body_parts.append("</section>")
    body = "".join(body_parts)
    toc = "".join(toc_items)
    total_range = "%s – %s" % (fmt(float(steps[0]["start_time"])), fmt(float(steps[-1].get("end_time", steps[-1]["start_time"]))))
    if source:
        source_html = ('<a href="%s" target="_blank" rel="noreferrer">%s</a>'
                       % (_html.escape(source), _html.escape(source)))
    else:
        source_html = "本地视频文件"
    overview_items = "".join(
        "<li>第%d章 %s<span class=\"ov__meta\">%s · %d 步</span></li>"
        % (no, _html.escape(t), _html.escape(rng), cnt)
        for no, t, rng, cnt in chapter_meta
    )
    if llm_used:
        guide_source = "DeepSeek 文本模型按规则归纳（%s）+ 本地截图/时间戳" % (llm_model or "deepseek-chat")
    elif llm_titles:
        guide_source = "DeepSeek 文本模型标题 + 本地规则分组（模型分组未通过完整覆盖校验）"
    elif llm_status == "failed":
        guide_source = "本地规则（关键词分章 + 原字幕标题）；文本模型调用失败，已自动回退本地规则"
    else:
        guide_source = "本地规则（关键词分章 + 原字幕标题），未启用文本模型"
    goal_html = ""
    if llm_used and llm_overall_goal:
        goal_html = "<p><strong>总目标：</strong>%s</p>" % _html.escape(llm_overall_goal)
    prereq_html = ""
    if llm_used and llm_prerequisites:
        prereq_html = "<p><strong>前置条件：</strong>%s</p>" % _html.escape("；".join(llm_prerequisites))
    page = (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>" + _html.escape(title) + " - 攻略</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:880px;margin:24px auto;padding:0 20px;line-height:1.75;background:#111;color:#e8eaed}"
        "h1,h2,h3,p{overflow-wrap:anywhere;word-break:break-word}"
        "a{color:#8ab4ff}nav.toc{background:#14171d;border:1px solid #262b34;border-radius:10px;padding:12px 18px;margin:16px 0}"
        "nav.toc li{margin:4px 0}nav.toc ul{padding-left:1.2em}.ch{margin:32px 0}"
        ".ch h2{display:flex;flex-wrap:wrap;gap:.6em;align-items:baseline;border-bottom:2px solid #2563eb;padding-bottom:8px}"
        ".ch__no{font-weight:700;font-size:1.5rem;color:#2563eb}.ch__range{margin-left:auto;font-size:.78rem;color:#8b95a5}"
        ".step{background:#161a21;border:1px solid #262b34;border-left:3px solid #2563eb;border-radius:10px;padding:16px 18px;margin:12px 0}"
        ".ch[data-kind=fight] .step{border-left-color:#ef6b4a}.ch[data-kind=loot] .step{border-left-color:#e0b23a}"
        ".step__label{margin:0;color:#c7dcff}.step__no{color:#2563eb;font-weight:700;margin-right:8px}"
        ".step__meta{display:flex;gap:14px;flex-wrap:wrap;font-size:.82rem;color:#9aa4b2}"
        ".step__shot{margin:8px 0 0}.step__shot img{width:100%;max-width:640px;border-radius:8px;cursor:zoom-in}"
        ".step__shot figcaption{font-size:.75rem;color:#7d8797;margin-top:4px}"
        ".overview{background:#172554;border:1px solid #2563eb;border-radius:10px;padding:14px 16px;margin:16px 0}"
        ".overview .ov__list{margin:6px 0 0;padding-left:1.2em}.overview li{margin:3px 0}"
        ".ov__meta{color:#9aa4b2;font-size:.8rem;margin-left:8px}"
        ".ch__result{font-size:.88rem;color:#a7f3d0;margin:6px 0 10px}.step__raw{font-size:.85rem;color:#9aa4b2;margin:4px 0 0}"
        "@media print{nav.toc{display:none}.step{break-inside:avoid}}"
        "</style></head><body>"
        "<h1>" + _html.escape(title) + "</h1>"
        "<p>来源：" + source_html + " · 共 " + str(len(steps)) + " 步 / " + str(len(chapters)) + " 章 · "
        + _html.escape(total_range) + "</p>"
        "<div class=\"overview\"><strong>攻略概览</strong>"
        + goal_html + prereq_html +
        "<p>按讲解内容分成 " + str(len(chapters)) + " 个大目标，共 " + str(len(steps)) + " 步；"
        "每步保留原文、起止时间戳和真实截图，截图取自对应讲解画面。</p>"
        "<p class=\"ov__source\">整理来源：%s。</p><ol class=\"ov__list\">" % _html.escape(guide_source) + overview_items + "</ol></div>"
        "<nav class=\"toc\"><strong>章节目录</strong><ol>" + toc + "</ol></nav>"
        + body +
        "<h2>注意事项</h2><p>路线以视频画面为准；"
        "若地点名称与当前版本不一致，请以游戏内地图为准。本页由本地离线识别生成，未添加视频外内容。</p>"
        "</body></html>"
    )

    missing = [s["_img"] for s in steps if not os.path.exists(os.path.join(out_dir, s["_img"]))]
    if missing:
        raise RuntimeError("图片生成失败，缺失: %s（请检查视频路径和ffmpeg）" % ", ".join(missing[:5]))

    html_path = os.path.join(out_dir, "攻略.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(page)
    single_path = None
    if single_file:
        single_page = page
        for s in steps:
            full = os.path.join(out_dir, s["_img"])
            if os.path.exists(full):
                single_page = single_page.replace(_html.escape(s["_img"]), _data_uri(full))
        single_path = os.path.join(out_dir, "攻略_单文件.html")
        with open(single_path, "w", encoding="utf-8") as f:
            f.write(single_page)
    return {"html_path": html_path, "single_path": single_path, "steps": len(steps), "out_dir": out_dir}
