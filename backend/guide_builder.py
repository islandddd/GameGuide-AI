# -*- coding: utf-8 -*-
"""攻略生成核心：字幕整理 -> 时间窗选图 -> 图文HTML。由后台调用，逻辑与已验证脚本一致。"""
import base64
import html as _html
import json
import os
import re
import shutil
import subprocess
import time


def safe_dirname(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()[:60] or "攻略"


FILLER_PREFIX = ("接下来", "然后呢", "那么接下来", "好，", "好。")

# 本地攻略（不调模型）：只根据字幕原文做事件切分、标题提炼与正文摘录。
# 问候/口头语/无意义闲聊过滤；标题不直接套用首句；正文只摘字幕里明确出现的
# 人物、地点、物品、任务与交易信息，不编造。
_GREETING = ("你好", "您好", "hi", "hello", "嗨", "哈喽")
_FILLER_WORDS = ("你啊", "你好", "好吧", "事情是这样的", "是这样的", "听着", "嗯", "啊", "哦", "好", "行吧", "可以", "没问题")
_DIALOGUE_KWS = ("对话", "交谈", "聊聊", "谈谈", "问问", "打听", "询问", "老板", "商人", "npc", "NPC")
_FIGHT_KWS = ("击败", "打倒", "消灭", "战斗", "怪物", "敌人", "守卫", "攻击", "boss", "Boss", "BOSS", "精英", "小怪", "开打", "迎战")
_LOOT_KWS = ("获得", "开启", "打开", "箱子", "宝箱", "拾取", "拿到", "捡到", "掉落", "奖励", "loot")
_ROUTE_KWS = ("来到", "前往", "赶往", "返回", "回到", "去往", "移动到", "传送到", "爬上", "跳下", "下到", "上去", "下去", "顺着", "沿着", "穿过", "经过", "抵达", "到达")
_ACCEPT_KWS = ("接取任务", "接受任务", "任务更新", "新的任务", "委托", "接任务", "领取任务", "接受委托")
_TURNIN_KWS = ("完成任务", "交付任务", "回来交差", "任务完成", "交任务", "提交任务", "回报")
_TRADE_KWS = ("购买", "出售", "卖掉", "买下", "交易", "商店", "商人", "摊位", "价格", "铜币", "金币", "多少钱", "贵", "便宜", "打折", "赊账")
_PUZZLE_KWS = ("机关", "拉杆", "开关", "转动", "移动方块", "推箱子", "解开", "谜题", "钥匙", "开门", "锁住", "旋转")
_GOAL_KWS = ("目标", "寻找", "找到", "调查", "追踪", "跟随", "护送", "拯救", "营救", "收集", "拿到", "破坏", "击败目标")
_NOTE_KWS = ("注意", "小心", "别", "不要", "千万别", "容易", "难点", "关键", "必须", "一定要", "先", "后", "之前", "之后", "条件", "前提", "需要", "要求", "等级", "前置")
_KEY_KWS = _DIALOGUE_KWS + _FIGHT_KWS + _LOOT_KWS + _ROUTE_KWS + _ACCEPT_KWS + _TRADE_KWS + _PUZZLE_KWS + _GOAL_KWS

# 事件类型 -> 标题与正文模板（只填字幕里实际出现过的实体）
_EVENT_TITLES = {
    "accept": "接取任务，{who}",
    "turnin": "交付任务，{who}",
    "trade": "与{who}交易，{what}",
    "dialogue": "与{who}交谈，{what}",
    "fight": "迎战，{what}",
    "loot": "获取{what}",
    "puzzle": "操作机关，{what}",
    "route": "前往{where}",
    "goal": "{what}",
    "explore": "探索，{what}",
}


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


# DeepSeek 攻略提示词（系统 + 用户双提示）。
# 设计原则：模型只做基于证据的整理。证据只有两类：
# A 视频字幕（标题/编号/时间戳）；B 输入中明确给出的【外部资料】段落（当前无，
# 联网搜索模块上线后由程序填入）。没有 B 时严禁用记忆中的游戏知识补内容。
# 每个事件的起止时间与截图由程序按 steps 编号对应字幕时间窗生成，模型不输出。
GUIDE_SYSTEM = (
    "你是游戏图文攻略编辑，擅长把口语化的视频字幕整理成条理清晰的游戏攻略。"
    "你的工作不是创作，而是根据证据整理：把视频字幕按完整游戏事件归纳成攻略点。"
    "必须全程使用简体中文输出（专有名词、技术术语可保留英文原文），只输出 JSON 正文，不要任何解释。\n"
    "硬性规则：\n"
    "1. 证据分工：A. 视频字幕（标题、字幕编号、时间戳）可用于全部字段；B. 本次输入中明确给出的【外部资料】段落"
    "只允许出现在 external_note 和 external_sources，严禁写入 title/happened/note/result。"
    "没有外部资料段落时，只能用 A，严禁用记忆中的游戏知识、攻略网站内容、数值、坐标、打法、奖励、前置条件来补充字幕没有的信息。\n"
    "2. 字幕来自自动语音识别，可能含口语化表达、重复、错别字或不通顺句子，请理解意图后归纳，不要照抄原话，也不要凭空补充原文没有的内容；"
    "但游戏名、任务名、NPC 名、物品名等专名不凭记忆纠正或补全，拿不准就保留原文或留空。\n"
    "3. 视频内容与外部资料不一致时，以视频为准，并在 external_note 里标注差异；外部资料有视频未展示的步骤或条件时，"
    "只能写进 external_note 并注明“外部资料补充（来源编号）”，网址只能抄输入中给出的链接，禁止自造网址。\n"
    "4. 不确定的信息宁可留空：没有明确依据就不要为了填满字段而推测；游戏名/任务名无法确认就留空并把候选写进 game_candidates；"
    "总目标、前置条件没有明确依据就留空。把推测写成事实是严重错误。\n"
    "5. 你是文本模型，看不到截图：不要描述画面，不要输出视频时间戳和图片信息（如 00:12、3 分钟后）；"
    "但字幕明确说的游戏内时间条件（如“等 3 秒机关复位”“夜晚再来”）可以写入 note。每个事件的起止时间和代表截图由程序按 steps 编号生成。\n"
    "6. 标题必须包含攻略信息（动作+对象，人物/地点/任务择要），禁止寒暄问候、开场介绍、流程连接类无信息标题，"
    "禁止直接抄字幕第一句（如“你好”“事情是这样的”），也禁止用“向某人问好/打招呼/寒暄”绕过；标题不得重复。\n"
    "7. 只输出一个 JSON 对象，不要输出代码块标记、任何解释或多余文字。"
)

GUIDE_RULES = (
    "请根据以下视频字幕，整理成游戏攻略结构。\n"
    "【输入说明】字幕来自自动语音识别（ASR），可能含口语化表达、重复、错别字或不通顺句子；"
    "每句字幕带全局编号和起止时间，请按时间顺序理解意图后归纳，不要照抄原话，也不要凭空补充原文没有的内容。"
    "时间戳只供你判断事件长短和字幕间隔，不要写进输出。\n\n"
    "【识别游戏与任务】每批独立判断：有明确依据才填，没有就留空，不得为填满字段而推测，程序会汇总各批结果：\n"
    "识别依据优先级：视频标题/文件名/用户补充信息明确写出的 > 字幕明确写出的。文件名和用户补充信息只用于识别游戏/任务，不得据此补写事件事实。\n"
    "- game_name：游戏名称。game_confirmed=true 仅限标题/文件名/用户输入或字幕直接写明完整游戏名或明确版本/DLC 名；"
    "凭专有名词（如地名、人名）推断的游戏只能写入 game_candidates（最多 3 个），且 game_confirmed=false，不要猜。"
    "game_candidates 只能填输入证据里真实出现过的游戏名，禁止自造游戏名或拼写变体。\n"
    "- game_version：版本或 DLC 名称，仅当标题/文件名/字幕明确出现（资料片名、版本名）时才填，否则留空。\n"
    "- quest_name：本期视频主要推进或完成的那一个任务。正式任务名仅当标题/文件名/字幕明确提到任务名时填写，并把 quest_confirmed 填 true；"
    "只能概括任务内容时可以填概括名，但 quest_confirmed 必须 false（只是概括，不是正式任务名）；分不清主任务、或只是支线名时留空，不要把支线名填进 quest_name。\n"
    "- npcs：本批字幕中实际出现或被提及的主要 NPC 称呼/姓名（用字幕原文写法，不凭记忆纠错或合并近似名称），最多 5 个，没有就空数组。\n"
    "- overall_goal：本段视频要完成的总目标，仅当字幕有明确全局表述（如“本期要通关这个任务”）或多批一致时才填；局部小目标不要填进 overall_goal。\n"
    "- prerequisites：与当前主任务明确关联、且字幕明说的前置条件（等级、已完成的前置任务、地点、物品等），仅字幕明确提到才填，最多 3 条；"
    "没有就空数组。绝不能用记忆补前置条件。\n\n"
    "【事件划分】一个攻略点 = 一个完整游戏事件，不要按字幕间隔机械切分。chapters 数组中每个对象就是一个完整游戏事件，不是一个批次或大章节：\n"
    "- 同一事件内的连续字幕合并为一个点：接取任务、与某个 NPC 的一轮完整对话、了解任务条件、前往一个地点的一段赶路/探索、"
    "一场战斗、一次交易、一次物品获取、一个机关操作，各算一个点。\n"
    "- 判定顺序：先看是否强节点（任务接取、交付、战斗、关键物品获取、当前目标变更），是则独立成点，前面的纯问候编号并入该事件；"
    "不是强节点再看有无独立攻略价值，无价值并入相邻事件。明显不同的事件才拆开：换对话对象、换地点、从对话进入战斗/交易/交任务、获得关键物品、当前目标变化时才开新点。\n"
    "- 统一拆分条件：只换话题、同一场战斗换招式、同段赶路换方向都不要拆；长对话中途玩家做关键选择且结果明显不同时可拆成两个点。长事件可在 happened 内分阶段概括，"
    "但只要出现新对象、新地点、新目标或关键选择就必须拆开，不要把不同事件硬塞进一点。\n"
    "- 短事件合并：只有几秒且只是问候、口头语、路过闲聊、界面提示、没有独立攻略价值的片段，并入相邻事件，不要单独成点；每批只处理本批编号，不引用别批内容，批边界事件在本批内正常成事件，标题不要以“继续/接着”开头。\n"
    "- 问候、重复对话、无意义闲聊不写进标题和正文，但它们的编号仍必须归入相邻事件（见覆盖要求），不能丢编号。整批没有攻略内容时，也必须把全部编号放进一个兜底事件（如标题“开场与闲聊”、type“剧情”、happened“本批为开场问候，无攻略信息”），不得漏编号、不得空 chapters。\n"
    "- 点数由事件本身决定：不要为凑数量合并不同事件，也不要为凑数量拆分同一事件。所有事件标题不得与同批其他标题重复；每个事件对应一段连续字幕，不得重排时间顺序。\n\n"
    "【每个事件的字段】\n"
    "- title：动作+对象，人物/地点/任务择要写清，如“与饺子摊老板交谈”“返回诺维格瑞交付任务”，不要用字幕原句当标题，必须包含攻略信息，禁止寒暄问候类标题。\n"
    "- type：只能从 剧情、任务、对话、战斗、探索、交易、物品、解谜 中选一个，按事件主要目的单一归类：任务接取/交付/推进=任务，信息交流交谈=对话，过场讲述=剧情，关键物品获取=物品，其余按战斗、探索、交易、解谜。\n"
    "- happened（仅依据字幕）：这一事件发生了什么，1~2 句（做了什么、见了谁、在哪里）。不要逐句复述字幕；事件结束时的状态变化写进 result，不要在 happened 里重复同一结果。\n"
    "- note（仅依据字幕）：要注意什么，仅当字幕明确给出任务要求、关键人物/地点/物品、交易条件、选择或易踩的坑时才写，1 句；没有就留空字符串，不要凑字。\n"
    "- result（仅依据字幕）：事件结束时明确的状态变化（获得某物品、抵达某地、任务更新、失败等），没有就留空。\n"
    "- external_note（仅当输入包含外部资料且相关时填写）：注明“外部资料补充（来源编号）”或与视频的差异；没有外部资料、或资料无关时必须留空字符串，不要写“无”。禁止凭记忆编造外部资料。\n"
    "- steps：本事件包含的全部字幕全局编号。steps 必须是升序的 JSON 数字数组，使用输入行首全局编号原样填写，不得重编、不得用批内序号顶替全局编号，禁止范围字符串、字符串数字和空数组，每个事件的 steps 必须连续。\n\n"
    "【编号覆盖】所有字幕编号必须且只能出现一次，不漏、不重、不调换顺序，使用字幕前面的全局编号。\n"
    "external_sources：仅当输入包含【外部资料】时，把 external_note 实际引用过的来源按 {\"title\":\"资料标题\",\"url\":\"原始网址\"} 抄进来（URL 原样抄，没有 URL 就留空字符串）；"
    "没有外部资料就留空数组，禁止自造网址。\n"
    "只输出JSON，不要解释：{\"game_name\":\"\",\"game_confirmed\":false,\"game_candidates\":[],\"game_version\":\"\",\"quest_name\":\"\",\"quest_confirmed\":false,"
    "\"overall_goal\":\"\",\"prerequisites\":[],\"npcs\":[],\"external_sources\":[],"
    "\"chapters\":[{\"title\":\"\",\"type\":\"剧情\",\"happened\":\"\",\"note\":\"\",\"result\":\"\",\"external_note\":\"\",\"steps\":[全局编号]}]}"
)


def _llm_titles(steps, title, external_materials=None, filename=None, user_note=""):
    """可选文本模型增强：分批按事件归纳游戏/任务信息与攻略结构。

    证据分工：A 视频字幕（标题+全局编号+时间戳+原文）可用于全部字段；
    B external_materials 为程序联网搜索填入的可选外部资料（当前第一步不填，
    传 None 时提示词明确禁止模型用记忆补资料，且外部资料只许进 external_note）；
    filename/user_note 仅用于识别游戏/任务名，不得据此补写事件事实。
    未启用、未填 Key 或调用失败时返回空，调用方自动回退本地规则。
    Key 仅从本机 settings 读取，不写入 HTML。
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

    # 外部资料段落（可选）：由联网搜索模块填入，每条须带来源编号、标题和网址（可为空）。
    # 无此段落时提示词会明确要求模型只用视频证据，严禁用记忆补内容。
    # 同时收集白名单 URL：模型自造的网址不在白名单内，汇总时丢弃。
    ext_block = ""
    allowed_ext_urls = set()
    if external_materials:
        lines = []
        for idx, m in enumerate(external_materials[:6], 1):
            if not isinstance(m, dict):
                continue
            m_title = str(m.get("title") or "").strip()
            m_url = str(m.get("url") or "").strip()
            m_text = str(m.get("text") or m.get("excerpt") or "").strip()[:800]
            if not m_text:
                continue
            if m_url:
                allowed_ext_urls.add(m_url)
            lines.append("来源%d 【%s】%s\n%s" % (idx, m_title or "资料", m_url or "（无网址）", m_text))
        if lines:
            ext_block = (
                "\n【外部资料】（B 类证据，仅用于解释/补充/核实，只能写进 external_note 并引用来源编号）：\n"
                + "\n".join(lines) + "\n"
                "与视频不一致时以视频为准并在 external_note 标注差异；资料里的步骤只能作为"
                "“外部资料补充（来源编号）”写进 external_note，禁止写进 title/happened/note/result，不得伪装成视频内容。\n"
            )

    def _extract_json(raw):
        """提取 JSON 对象：先剥代码围栏，再取首个平衡的花括号块（借鉴 quiz.py）。"""
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.MULTILINE).strip()
        start = raw.find("{")
        if start < 0:
            return {}
        depth = 0
        for i in range(start, len(raw)):
            if raw[i] == "{":
                depth += 1
            elif raw[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(raw[start:i + 1])
                    except Exception:
                        return {}
                    return parsed if isinstance(parsed, dict) else {}
        return {}

    def call_chunk(chunk, offset, repair_hint=""):
        numbered = "\n".join(
            "%d. [%s - %s] %s" % (
                offset + i + 1,
                fmt(float(st.get("start_time", 0) or 0)),
                fmt(float(st.get("end_time", st.get("start_time", 0)) or 0)),
                str(st.get("sentence", ""))[:120],
            )
            for i, st in enumerate(chunk)
        )
        # P0-4：识别证据补齐文件名与用户补充信息（无则明确为空），仅用于识别游戏/任务
        fn_line = ("文件名：" + str(filename)[:120] + "\n") if str(filename or "").strip() else "文件名：（无）\n"
        un_line = ("用户补充信息：" + str(user_note)[:200] + "\n") if str(user_note or "").strip() else "用户补充信息：（无）\n"
        # 注意：不要把修复提示写成条件表达式直接链在整串后面，否则无提示时
        # 条件式会吞掉前半段（标题+规则只剩字幕），模型无规则可用必然失败。
        user_prompt = (
            "视频标题：" + str(title)[:80] + "\n"
            + fn_line + un_line
            + ext_block
            + GUIDE_RULES + "\n\n"
        )
        if repair_hint:
            user_prompt += "【上次输出问题，必须修复】" + repair_hint + "\n"
        user_prompt += "字幕如下：\n---\n" + numbered + "\n---"
        # 温度读设置（原项目默认 0.4），攻略整理属归纳任务，用更稳的 0.2 打底
        try:
            temp = float(s.get("llm_temperature") or 0.2)
        except Exception:
            temp = 0.2
        if temp > 0.6:
            temp = 0.2
        # 限流/超时指数退避重试（借鉴 llm_handler 的 _call_with_retry 策略）
        for attempt in range(3):
            try:
                import urllib.request
                data = json.dumps({
                    "model": model,
                    "messages": [
                        {"role": "system", "content": GUIDE_SYSTEM},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": temp,
                }).encode("utf-8")
                req = urllib.request.Request(
                    api_url + "/chat/completions", data=data, method="POST",
                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
                )
                with urllib.request.urlopen(req, timeout=120) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                content = payload["choices"][0]["message"]["content"]
                return _extract_json(content)
            except Exception as e:
                last_err = e
                msg = str(e).lower()
                retryable = any(kw in msg for kw in ("rate", "429", "timeout", "timed out",
                                                     "throttl", "overloaded", "500", "502", "503"))
                if not retryable or attempt == 2:
                    break
                time.sleep(2 * (2 ** attempt))
        return {}

    def _clean_str(v, n):
        t = str(v or "").strip()[:n]
        return t

    def _valid_event_type(v):
        t = _clean_str(v, 10)
        return t if t in ("剧情", "任务", "对话", "战斗", "探索", "交易", "物品", "解谜") else ""

    titles = {}
    chapters = []
    overall_goal = ""
    prerequisites = []
    game_votes = {}
    game_votes_confirmed = {}
    quest_votes = {}
    quest_votes_confirmed = {}
    quest_summary_name = ""
    game_version = ""
    game_candidates = []
    npcs = []
    external_sources = []
    goal_votes = {}
    pre_votes = {}
    ok_chunks = 0
    failed_chunks = 0

    def _chunk_coverage(parsed, chunk, offset):
        """检查一批输出是否恰好覆盖本批全局编号（升序、连续、不重）。"""
        if not isinstance(parsed, dict):
            return False, []
        covered = []
        for item in parsed.get("chapters") or []:
            if not isinstance(item, dict):
                continue
            for xval in item.get("steps") or []:
                try:
                    num = int(xval)
                except Exception:
                    continue
                if offset + 1 <= num <= offset + len(chunk):
                    covered.append(num)
                elif 1 <= num <= len(chunk):
                    covered.append(offset + num)
        want = list(range(offset + 1, offset + len(chunk) + 1))
        if sorted(covered) == want:
            return True, []
        missing = [n for n in want if n not in covered]
        dupes = [n for n in sorted(set(covered)) if covered.count(n) > 1]
        return False, (missing[:20], dupes[:20])

    for start in range(0, len(steps), 80):
        chunk = steps[start:start + 80]
        parsed = call_chunk(chunk, start)
        covered_ok, cov_detail = _chunk_coverage(parsed, chunk, start)
        if parsed and not covered_ok:
            # 定向修复：把缺失/重复编号清单告诉模型，让它只修格式再输出一次（P0-6）
            miss, dup = cov_detail
            hint = "上次输出未完整覆盖本批编号。"
            if miss:
                hint += "缺失编号：" + ",".join(str(x) for x in miss) + "。"
            if dup:
                hint += "重复编号：" + ",".join(str(x) for x in dup) + "。"
            hint += "请重新输出完整 JSON，确保 steps 使用行首全局编号、升序数字数组、每个编号恰好一次。"
            fixed = call_chunk(chunk, start, repair_hint=hint)
            fixed_ok, _d = _chunk_coverage(fixed, chunk, start)
            if fixed and fixed_ok:
                parsed, covered_ok = fixed, True
        if not parsed:
            # 单批失败只重试一次，避免整段因一批超时而整体回退
            parsed = call_chunk(chunk, start)
        if not parsed:
            failed_chunks += 1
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
        # 游戏识别汇总（P0-3）：确认名须跨批一致才算已确认；单批确认降级为候选待确认。
        # 正式任务名只在 quest_confirmed=true 的批次中投票（P0-1），概括名只留作概要。
        gname = _clean_str(parsed.get("game_name"), 40)
        if gname:
            game_votes[gname] = game_votes.get(gname, 0) + 1
            if parsed.get("game_confirmed") is True:
                game_votes_confirmed[gname] = game_votes_confirmed.get(gname, 0) + 1
        for cand in parsed.get("game_candidates") or []:
            c = _clean_str(cand, 40)
            if c and c not in game_candidates:
                game_candidates.append(c)
        if not game_version:
            gv = _clean_str(parsed.get("game_version"), 40)
            if gv:
                game_version = gv
        qname = _clean_str(parsed.get("quest_name"), 60)
        if qname:
            if parsed.get("quest_confirmed") is True:
                quest_votes_confirmed[qname] = quest_votes_confirmed.get(qname, 0) + 1
            else:
                quest_votes[qname] = quest_votes.get(qname, 0) + 1
        for npc in parsed.get("npcs") or []:
            n = _clean_str(npc, 30)
            if n and n not in npcs and len(npcs) < 12:
                npcs.append(n)
        for src in parsed.get("external_sources") or []:
            if not isinstance(src, dict):
                continue
            surl = _clean_str(src.get("url"), 300)
            stitle = _clean_str(src.get("title"), 60)
            # 白名单校验（P0-2）：自造 URL（不在程序输入的来源列表里）直接丢弃；无 URL 的来源不进列表
            if surl and allowed_ext_urls and surl not in allowed_ext_urls:
                continue
            if surl and all(surl != x.get("url") for x in external_sources):
                external_sources.append({"title": stitle, "url": surl})
        # 总目标与前置汇总（P0-7）：先计票，循环后按一致性规则定稿，不再取首个非空
        goal = str(parsed.get("overall_goal") or "").strip()
        if goal:
            goal_votes[goal[:60]] = goal_votes.get(goal[:60], 0) + 1
        for pre in parsed.get("prerequisites") or []:
            if isinstance(pre, str) and pre.strip():
                p = pre.strip()[:60]
                pre_votes[p] = pre_votes.get(p, 0) + 1
        for item in parsed.get("chapters") or []:
            if not isinstance(item, dict):
                continue
            nums = []
            for xval in item.get("steps") or []:
                try:
                    num = int(xval)
                except Exception:
                    continue
                # 编号兼容：全局编号优先，其次本批内编号；避免边界处误判
                if start + 1 <= num <= start + len(chunk):
                    if num not in nums:
                        nums.append(num)
                elif 1 <= num <= len(chunk):
                    gnum = start + num
                    if gnum not in nums:
                        nums.append(gnum)
            if not nums:
                continue
            # 新提示词字段 happened/note 拆分；兼容旧模型输出的 summary 单字段
            happened = _clean_str(item.get("happened") or item.get("desc") or "", 400)
            note = _clean_str(item.get("note") or "", 200)
            legacy = _clean_str(item.get("summary") or item.get("body") or "", 400)
            if not happened and legacy:
                happened = legacy
                legacy = ""
            summary_parts = []
            if happened:
                summary_parts.append(happened)
            if note:
                summary_parts.append("需要注意：" + note)
            summary = "。".join(summary_parts)[:400]
            # external_note 占位文本过滤：模型写“无/无补充/没有”等视为无内容（P1-3）
            ext_note = _clean_str(item.get("external_note"), 300)
            if ext_note in ("无", "无补充", "没有", "无外部资料", "无资料", "没有外部资料", "暂无"):
                ext_note = ""
            chapters.append({
                "title": str(item.get("title") or "").strip()[:24],
                "type": _valid_event_type(item.get("type")),
                "happened": happened,
                "note": note,
                "steps": sorted(nums),
                "result": str(item.get("result") or item.get("goal") or "").strip()[:80],
                "summary": summary,
                "external_note": ext_note,
            })

    def _top_vote(votes):
        if not votes:
            return ""
        return max(votes.items(), key=lambda kv: kv[1])[0]

    # 一致性定稿（P0-3/P0-1/P0-7）：
    # - 游戏：确认批次全部一致才记已确认；只有一批确认或确认名之间不一致时降级为候选
    # - 任务正式名：仅确认批次过半一致才采用；不一致/不过半留空标待确认，概括名只作概要
    # - 总目标：只采信跨批一致项；仅一批视频时采信该批明确全局表述
    # - 前置条件：只保留至少在两批出现的一致项（或仅一批视频时保留该批明说项）
    total_confirmed_batches = sum(game_votes_confirmed.values())
    confirmed_names = [n for n, c in game_votes_confirmed.items() if c > 0]
    game_name = ""
    game_confirmed_final = False
    if confirmed_names and len(confirmed_names) == 1 and total_confirmed_batches >= 1:
        top_name = confirmed_names[0]
        top_votes = game_votes_confirmed[top_name]
        if total_confirmed_batches == 1 and len(steps) > 80:
            # 多批视频只有单批确认：降级候选，不当已确认（防单批误判被放大）
            if top_name not in game_candidates:
                game_candidates.append(top_name)
        elif top_votes >= 2 or total_confirmed_batches == 1:
            game_name = top_name
            game_confirmed_final = True
        else:
            if top_name not in game_candidates:
                game_candidates.append(top_name)
    elif len(confirmed_names) > 1:
        for n in confirmed_names:
            if n not in game_candidates:
                game_candidates.append(n)

    total_q_confirmed = sum(quest_votes_confirmed.values())
    quest_name_final = ""
    quest_confirmed_final = False
    if total_q_confirmed > 0:
        top_q = _top_vote(quest_votes_confirmed)
        if quest_votes_confirmed.get(top_q, 0) * 2 > total_q_confirmed:
            quest_name_final = top_q
            quest_confirmed_final = True
    quest_summary_name = "" if quest_confirmed_final else _top_vote(quest_votes)

    total_chunks = max(1, ok_chunks)
    if goal_votes:
        top_goal, top_goal_votes = max(goal_votes.items(), key=lambda kv: kv[1])
        if top_goal_votes >= 2 or total_chunks == 1:
            overall_goal = top_goal
    prerequisites = [p for p, c in pre_votes.items() if c >= 2 or total_chunks == 1]
    return {
        "titles": titles,
        "chapters": chapters,
        "model": model,
        "overall_goal": overall_goal,
        "prerequisites": prerequisites[:5],
        "game_name": game_name,
        "game_confirmed": bool(game_confirmed_final),
        "game_version": game_version,
        "game_candidates": game_candidates[:3],
        "quest_name": quest_name_final,
        "quest_confirmed": bool(quest_confirmed_final),
        "quest_summary": quest_summary_name,
        "npcs": npcs[:12],
        "external_sources": external_sources[:6],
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

    # 攻略点 = 一段完整事件。本地版按事件类型切分并提炼标题/正文；
    # 文本模型（若启用）仍走下方分组校验，失败则回退下面的本地逻辑。
    # 联网资料搜索（可选，guide_web_search 开关，默认关）：开启时先用视频标题/
    # 文件名做关键词检索，搜不到自动退回纯字幕模式；外部资料只许进 external_note。
    external_materials = None
    web_search_enabled = False
    try:
        from backend.algorithm.settings_store import load_settings as _ls_ws
        _ws = _ls_ws()
        web_search_enabled = bool(_ws.get("guide_web_search")) and bool(_ws.get("llm_enabled"))
    except Exception:
        web_search_enabled = False
    if web_search_enabled:
        try:
            from backend.guide_search import search_game_materials
            _kw = "%s 攻略" % str(title or "").strip()
            _mats = search_game_materials("", "", extra_keywords=_kw, limit_sources=3)
            if _mats:
                external_materials = _mats
        except Exception:
            external_materials = None
    llm = _llm_titles(steps, title, external_materials=external_materials,
                      filename=os.path.basename(str(video_path or "")))
    llm_titles = llm.get("titles", {}) if isinstance(llm, dict) else {}
    llm_chapters = llm.get("chapters", []) if isinstance(llm, dict) else []
    llm_overall_goal = str(llm.get("overall_goal") or "").strip() if isinstance(llm, dict) else ""
    llm_prerequisites = [str(x) for x in (llm.get("prerequisites") or []) if str(x).strip()] if isinstance(llm, dict) else []
    llm_model = str(llm.get("model") or "") if isinstance(llm, dict) else ""
    llm_game_name = str(llm.get("game_name") or "").strip() if isinstance(llm, dict) else ""
    llm_game_version = str(llm.get("game_version") or "").strip() if isinstance(llm, dict) else ""
    llm_game_candidates = [str(x) for x in (llm.get("game_candidates") or []) if str(x).strip()] if isinstance(llm, dict) else []
    llm_quest_name = str(llm.get("quest_name") or "").strip() if isinstance(llm, dict) else ""
    llm_quest_confirmed = bool(llm.get("quest_confirmed")) if isinstance(llm, dict) else False
    llm_quest_summary = str(llm.get("quest_summary") or "").strip() if isinstance(llm, dict) else ""
    llm_npcs = [str(x) for x in (llm.get("npcs") or []) if str(x).strip()] if isinstance(llm, dict) else []
    llm_external_sources = [x for x in (llm.get("external_sources") or []) if isinstance(x, dict)] if isinstance(llm, dict) else []
    llm_used = False
    llm_status = str(llm.get("status") or "") if isinstance(llm, dict) else ""

    EVENT_KEYWORDS = (
        ("accept", "接取任务", _ACCEPT_KWS),
        ("turnin", "交付任务", _TURNIN_KWS),
        ("trade", "交易", _TRADE_KWS),
        ("fight", "战斗", _FIGHT_KWS),
        ("loot", "开箱取得", _LOOT_KWS),
        ("puzzle", "解谜机关", _PUZZLE_KWS),
        ("dialogue", "对话", _DIALOGUE_KWS),
        ("route", "赶路探索", _ROUTE_KWS),
        ("goal", "任务目标", _GOAL_KWS),
    )

    def event_kind(text):
        for key, _label, kws in EVENT_KEYWORDS:
            if any(k in text for k in kws):
                return key
        return None

    def _is_greeting_only(text):
        t = (text or "").strip("，。！？、；：,.!? ")
        if not t:
            return True
        if len(t) <= 6 and any(t.startswith(g) for g in _GREETING):
            return True
        return t in _FILLER_WORDS or len(t) <= 2

    def local_points():
        # 事件切分（纯本地规则）：先按事件类型与明显间隔切段，
        # 再把过长段按内部话题变化拆开，最后合并过短段。
        raw_pts = []
        cur = []
        cur_kind = None
        prev_end = None
        for s in steps:
            start = float(s["start_time"])
            gap = (start - prev_end) if prev_end is not None else 0.0
            kind_now = event_kind(s["sentence"])
            if cur and gap > 6.0:
                raw_pts.append((cur_kind or "explore", cur))
                cur = [s]
                cur_kind = kind_now
            elif cur and kind_now and cur_kind and kind_now != cur_kind:
                raw_pts.append((cur_kind or "explore", cur))
                cur = [s]
                cur_kind = kind_now
            else:
                cur.append(s)
                cur_kind = kind_now or cur_kind
            prev_end = float(s.get("end_time", start))
        if cur:
            raw_pts.append((cur_kind or "explore", cur))

        # 问候/口头语孤段过滤：整段只有问候且无关键信息时并入相邻段（优先后段，
        # 避免把下一事件的开头并进上一事件）；无相邻段时才保留。
        kept = []
        pending = []
        for key, ch in raw_pts:
            joined = "".join(str(x.get("sentence", "")) for x in ch)
            is_pure_greeting = len(ch) <= 2 and not any(k in joined for k in _KEY_KWS)
            if is_pure_greeting and kept:
                # 并入上一段尾部，不丢字幕时间范围
                kept[-1][1].extend(ch)
                continue
            if is_pure_greeting and not kept:
                pending.extend(ch)
                continue
            if pending:
                ch = pending + list(ch)
                pending = []
            kept.append([key, list(ch)])
        if pending:
            if kept:
                kept[-1][1].extend(pending)
            else:
                kept.append(["explore", pending])

        # 长段拆分：单段超过约 3 分钟且内部出现类型切换/明显间隔时再切，
        # 避免一个点横跨数分钟却讲了两件事。
        split_pts = []
        for key, ch in kept:
            if len(ch) < 12:
                split_pts.append((key, ch))
                continue
            start0 = float(ch[0]["start_time"])
            end0 = float(ch[-1].get("end_time", ch[-1]["start_time"]))
            if end0 - start0 <= 180:
                split_pts.append((key, ch))
                continue
            sub = [ch[0]]
            sub_kind = key
            prev_t = float(ch[0].get("end_time", ch[0]["start_time"]))
            for s in ch[1:]:
                st = float(s["start_time"])
                k2 = event_kind(s["sentence"]) or sub_kind
                dur = float(sub[-1].get("end_time", sub[-1]["start_time"])) - float(sub[0]["start_time"])
                if (st - prev_t > 6.0 or (k2 != sub_kind and dur > 45)) and len(sub) >= 3:
                    split_pts.append((sub_kind, sub))
                    sub = [s]
                    sub_kind = k2
                else:
                    sub.append(s)
                    if k2:
                        sub_kind = k2
                prev_t = float(s.get("end_time", st))
            if sub:
                split_pts.append((sub_kind or key, sub))

        # 过短段并入相邻同类事件；强事件（accept/turnin/loot/fight）短段不轻易吞并，
        # 避免重要节点消失；普通短段并入上一段。
        merged = []
        strong = ("accept", "turnin", "loot", "fight")
        for key, ch in split_pts:
            if merged and len(ch) <= 2 and key not in strong:
                if merged[-1][0] == key or len(merged[-1][1]) >= 3:
                    merged[-1][1].extend(ch)
                    continue
            merged.append([key, list(ch)])
        return [(k, c) for k, c in merged if c]

    points = local_points()
    point_meta = {}  # idx(1-based) -> {title, summary, result}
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
            rebuilt.append((
                str(item.get("title") or "").strip()[:24],
                grp,
                str(item.get("result") or "").strip()[:80],
                str(item.get("summary") or "").strip()[:400],
                str(item.get("type") or "").strip(),
                str(item.get("external_note") or "").strip()[:300],
            ))
        # 必须恰好覆盖 1..N 且按字幕顺序排列：不缺、不重、不乱序
        covered_ok = ok and bool(rebuilt) and used == list(range(1, len(steps) + 1))
        if covered_ok:
            points = [(t, g) for t, g, _r, _s, _ty, _en in rebuilt]
            for i, (_t, _g, r, sm, ty, en) in enumerate(rebuilt, 1):
                point_meta[i] = {"title": _t, "result": r, "summary": sm,
                                 "type": ty, "external_note": en}
            llm_used = True
        elif llm_titles:
            # 覆盖不全时不采用模型分组，本地事件合并仍比逐句成点更符合预期
            point_meta = {}

    # 每个攻略点取一张代表截图：点时间窗内均匀取候选帧，避开黑帧与近重复帧
    n = max(1, min(5, int(shots_per_step or 3)))
    fracs = [0.2 + 0.6 * (k / (n - 1)) if n > 1 else 0.5 for k in range(n)]
    prev_arr = None
    point_imgs = []
    for _kind, grp in points:
        start = float(grp[0]["start_time"])
        end = float(grp[-1].get("end_time", grp[-1]["start_time"]))
        candidates_ts = [start + (end - start) * f for f in fracs]
        chosen_path = None
        chosen = None
        for cand_idx, ts in enumerate(candidates_ts):
            tmp_path = os.path.join(imgdir, "_pcand_%02d_%d.jpg" % (len(point_imgs) + 1, cand_idx))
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
            dst = os.path.join(imgdir, "point_%02d.jpg" % (len(point_imgs) + 1))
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
            dst = os.path.join(imgdir, "point_%02d.jpg" % (len(point_imgs) + 1))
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
            tmp_path = os.path.join(imgdir, "_pcand_%02d_%d.jpg" % (len(point_imgs) + 1, cand_idx))
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        prev_arr = chosen
        point_imgs.append("images/point_%02d.jpg" % (len(point_imgs) + 1))

    def _data_uri(path):
        with open(path, "rb") as fh:
            return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")

    def step_label(text):
        parts = re.split(r"[，。！；]", text)
        parts = [p.strip() for p in parts if p.strip()]
        if not parts:
            return (text or "").strip()
        label = parts[0]
        if len(label) < 6 and len(parts) > 1:
            label = parts[0] + "，" + parts[1]
        return label

    def _clean_core(text):
        t = (text or "").strip()
        # 去掉纯问候/口头语前缀（只剥开头命中且后面还有正文的情况）
        for g in sorted(_FILLER_WORDS + _GREETING, key=len, reverse=True):
            if t.startswith(g):
                rest = t[len(g):].lstrip("，。！？、；：,.!? ")
                if len(rest) >= 2:
                    return rest
                break
        return t

    def _sentences_of(grp):
        out = []
        for x in grp:
            txt = str(x.get("sentence", "")).strip()
            if txt:
                out.append(txt)
        return out

    def _best_clause(grp, kinds=None, prefer_long=True):
        """从一段字幕里挑一条信息量最大的分句（跳过问候/口头语）。

        kinds 给定时只在含对应类型关键词的分句里挑；挑不到返回空串。
        只摘原文，不改写实体。"""
        cands = []
        for txt in _sentences_of(grp):
            if _is_greeting_only(txt):
                continue
            for part in re.split(r"[，。！；？]", txt):
                p = part.strip()
                if len(p) < 4 or _is_greeting_only(p):
                    continue
                # 纯口头语分句跳过：去掉问候前缀后不足2字视为无信息
                if len(_clean_core(p)) < 2:
                    continue
                score = len(p)
                if any(k in p for k in _KEY_KWS):
                    score += 20
                if any(k in p for k in _NOTE_KWS):
                    score += 5
                cands.append((score, p))
        if kinds:
            filtered = [(sc, p) for sc, p in cands
                        if event_kind(p) in kinds or any(k in p for k in _KEY_KWS)]
            if filtered:
                cands = filtered
        if not cands:
            return ""
        cands.sort(key=lambda kv: kv[0], reverse=prefer_long)
        return _clean_core(cands[0][1])

    def _entity_who(grp):
        joined = " ".join(_sentences_of(grp))
        for w in ("老板", "商人", "店主", "守卫", "队长", "村长", "铁匠", "药剂师", "女巫", "猎人", "向导"):
            if w in joined:
                return w
        m = re.search(r"(与|找|向)([一-龥]{2,6}?)(交谈|对话|说话|交易|询问)", joined)
        if m:
            return m.group(2)
        return ""

    def _entity_where(grp):
        joined = " ".join(_sentences_of(grp))
        for pat in (r"(来到|前往|赶往|返回|回到|抵达|到达)([一-龥]{2,10}?(?:城|镇|村|港|谷|林|山|原|地|宫|塔|洞|桥|路|门|店|酒馆|市场))",
                    r"([一-龥]{2,10}?(?:城|镇|村|港|谷|森林|山洞|宫殿|高塔|桥梁|酒馆|市场))"):
            m = re.search(pat, joined)
            if m:
                return m.group(m.lastindex)
        return ""

    def local_title_for(kind, grp):
        """本地标题：按事件类型模板填充，只用本段出现过的实体。

        抽不到实体时用类型名 + 信息量最大的分句，仍跳过问候句；
        绝不直接套用首句问候。"""
        who = _entity_who(grp)
        where = _entity_where(grp)
        core = _best_clause(grp)
        tpl = _EVENT_TITLES.get(kind, "探索，{what}")
        title = tpl.format(who=who or "相关人物", where=where or "目的地", what=core or "相关事件")
        # 实体缺失时模板里的占位词会显得生硬，退回自然说法（先处理含逗号的复合模板）
        if not core:
            # 无核心分句时直接用类型名兜底，避免残留 {what}
            _kind_names = {"accept": "接取任务", "turnin": "交付任务", "trade": "进行交易", "dialogue": "与人交谈",
                           "fight": "迎战敌人", "loot": "获取物品", "puzzle": "操作机关", "route": "赶往目的地",
                           "goal": "推进任务目标", "explore": "继续探索"}
            title = _kind_names.get(kind, "继续探索")
        elif not who and "{who}" in tpl:
            title = tpl.replace("与{who}交谈，", "交谈，").replace("与{who}交易，", "交易，").replace("接取任务，{who}", "接取任务").replace("交付任务，{who}", "交付任务")
            title = title.replace("{who}", "").replace("{what}", core)
        elif not where and "{where}" in tpl:
            title = "赶往目的地"
        title = title.replace("{what}", core or "相关事件").replace("{who}", who or "相关人物").replace("{where}", where or "目的地")
        title = re.sub(r"，{2,}", "，", title).strip("，")
        if len(title) < 4 and core:
            title = core
        return _clip(title, 20)

    def local_title(text):
        # 兼容旧调用：单句无段上下文时，跳过问候后取核心分句
        t = (text or "").strip()
        if _is_greeting_only(t):
            return "继续探索"
        return _clip(_clean_core(step_label(t)), 18)

    def local_summary_for(kind, grp):
        """本地正文：发生了什么 + 需要注意，只摘原文分句，不编造。"""
        # 发生了什么：首个含关键信息的分句 + 段尾结果分句（若不同）
        body_first = _best_clause(grp, prefer_long=False)
        joined = " ".join(_sentences_of(grp))
        tail_keys = ("获得", "拿到", "完成", "抵达", "到达", "开启", "交付", "接取", "买到", "卖掉")
        tail = ""
        for txt in reversed(_sentences_of(grp)):
            if any(k in txt for k in tail_keys) and not _is_greeting_only(txt):
                cand = _clean_core(step_label(txt))
                if cand and cand not in body_first:
                    tail = cand
                break
        happened = body_first
        if tail and tail not in happened:
            happened = (happened + "。" + tail).strip("。") if happened else tail
        # 需要注意：含注意类关键词的分句取一条（优先交易/任务/条件类）
        note = ""
        note_pri = ("注意", "小心", "千万别", "不要", "必须", "一定要", "条件", "前提", "需要", "要求", "价格", "交易条件", "选择", "结果")
        for txt in _sentences_of(grp):
            if any(k in txt for k in note_pri) and not _is_greeting_only(txt):
                cand = _clean_core(step_label(txt))
                if cand and cand not in happened:
                    note = cand
                    break
        if not note:
            for kw in _NOTE_KWS:
                if kw in joined:
                    for txt in _sentences_of(grp):
                        if kw in txt and not _is_greeting_only(txt):
                            cand = _clean_core(step_label(txt))
                            if cand and cand not in happened:
                                note = cand
                                break
                    if note:
                        break
        parts = []
        if happened:
            parts.append(happened.rstrip("。"))
        if note:
            parts.append("需要注意：" + note.rstrip("。"))
        if not parts:
            parts.append("本段以画面推进为主，字幕未给出明确任务信息。")
        return "。".join(parts)[:300]

    def local_summary(grp):
        return local_summary_for("explore", grp)

    toc_items = []
    body_parts = []
    point_total = len(points)
    total_range = "%s – %s" % (fmt(float(steps[0]["start_time"])), fmt(float(steps[-1].get("end_time", steps[-1]["start_time"]))))
    if source:
        source_html = ('<a href="%s" target="_blank" rel="noreferrer">%s</a>'
                       % (_html.escape(source), _html.escape(source)))
    else:
        source_html = "本地视频文件"
    overview_items = "".join(
        "<li>%s<span class=\"ov__meta\">%s · %d 句字幕</span></li>"
        % (_html.escape((point_meta.get(i) or {}).get("title") or local_title_for(_k, grp)),
           _html.escape("%s – %s" % (fmt(float(grp[0]["start_time"])), fmt(float(grp[-1].get("end_time", grp[-1]["start_time"]))))),
           len(grp))
        for i, (_k, grp) in enumerate(points, 1)
    )
    if llm_used:
        _mode = "联网资料辅助整理" if external_materials else "纯字幕整理"
        guide_source = "DeepSeek 文本模型按事件合并归纳（%s，%s）+ 本地截图/时间戳" % (llm_model or "deepseek-chat", _mode)
    elif llm_status == "failed":
        guide_source = "本地事件合并（间隔/关键词分段）；文本模型调用失败，已自动回退本地规则"
    else:
        guide_source = "本地事件合并（间隔/关键词分段），未启用文本模型"
    # 游戏/任务识别（仅分组通过校验时展示；未确认明确标记待确认，不把概括名/候选当已确认事实）
    meta_rows = []
    if llm_used:
        if llm_game_name:
            ver = (" · %s" % llm_game_version) if llm_game_version else ""
            meta_rows.append("<p><strong>游戏：</strong>%s%s</p>" % (_html.escape(llm_game_name), _html.escape(ver)))
        elif llm_game_candidates:
            cand_label = "、".join(llm_game_candidates)
            meta_rows.append("<p><strong>游戏：</strong>待确认（候选：%s）</p>" % _html.escape(cand_label))
        else:
            meta_rows.append("<p><strong>游戏：</strong>待确认</p>")
        if llm_quest_name and llm_quest_confirmed:
            meta_rows.append("<p><strong>任务名称：</strong>%s</p>" % _html.escape(llm_quest_name))
        elif llm_quest_summary:
            meta_rows.append("<p><strong>任务概要（概括，非正式任务名）：</strong>%s</p>" % _html.escape(llm_quest_summary))
        if llm_npcs:
            meta_rows.append("<p><strong>相关 NPC：</strong>%s</p>" % _html.escape("、".join(llm_npcs[:8])))
    goal_html = ""
    if llm_used and llm_overall_goal:
        goal_html = "<p><strong>总目标：</strong>%s</p>" % _html.escape(llm_overall_goal)
    prereq_html = ""
    if llm_used and llm_prerequisites:
        # 正式任务名未确认时，前置条件只能作待确认参考，不能展示为确定前置
        pre_suffix = "" if llm_quest_confirmed else "（待确认）"
        prereq_html = "<p><strong>前置条件：</strong>%s%s</p>" % (_html.escape("；".join(llm_prerequisites)), _html.escape(pre_suffix))
    ext_src_html = ""
    if llm_used and llm_external_sources:
        items = "".join(
            '<li><a href="%s" target="_blank" rel="noreferrer">%s</a></li>'
            % (_html.escape(str(s.get("url") or "")), _html.escape(str(s.get("title") or s.get("url") or "资料来源")))
            for s in llm_external_sources[:6] if str(s.get("url") or "").strip()
        )
        if items:
            ext_src_html = "<p><strong>外部资料来源：</strong></p><ul>%s</ul>" % items
    for idx, (ckey, grp) in enumerate(points, 1):
        meta = point_meta.get(idx) or {}
        p_title = _clip(meta.get("title") or local_title_for(ckey, grp), 20)
        summary = meta.get("summary") or local_summary_for(ckey, grp)
        result = meta.get("result") or ""
        ev_type = (meta.get("type") or "").strip()
        ext_note = (meta.get("external_note") or "").strip()
        p_start = float(grp[0]["start_time"])
        p_end = float(grp[-1].get("end_time", grp[-1]["start_time"]))
        p_range = "%s – %s" % (fmt(p_start), fmt(p_end))
        if source:
            link = source + ("&t=" if "?" in source else "?t=") + str(int(p_start))
            jump_html = ("<a class=\"step__jump\" href=\"%s\" target=\"_blank\" rel=\"noreferrer\">▶ %s 回到原视频</a>"
                         % (_html.escape(link), _html.escape(fmt(p_start))))
        else:
            jump_html = "<span class=\"step__jump\">本地视频 %s</span>" % _html.escape(fmt(p_start))
        img_src = point_imgs[idx - 1]
        result_html = ("<p class=\"ch__result\">结果：%s</p>" % _html.escape(result)) if result else ""
        # 事件类型徽标：有类型才显示，与本地 kind 区分（中文类型优先）
        type_html = ('<span class="step__type">%s</span>' % _html.escape(ev_type)) if ev_type else ""
        # 外部资料补充：单独成块，与视频实际内容明显区分（只在联网资料模式出现）
        ext_html = (
            '<p class="step__external"><strong>外部资料补充：</strong>%s</p>' % _html.escape(ext_note)
            if ext_note else ""
        )
        toc_items.append(
            "<li><a href=\"#point-%d\">%d. %s</a></li>" % (idx, idx, _html.escape(p_title))
        )
        body_parts.append(
            "<article class=\"step point\" id=\"point-%d\" data-kind=\"%s\">"
            "<h3 class=\"step__label\"><span class=\"step__no\">%d</span>%s%s</h3>"
            "<p class=\"step__meta\"><time datetime=\"PT%.1fS\">%s</time>%s</p>"
            "<p class=\"step__summary\">%s</p>%s%s"
            "<figure class=\"step__shot\"><a href=\"%s\" target=\"_blank\" rel=\"noreferrer\"><img src=\"%s\" alt=\"攻略点 %d 截图\"></a><figcaption>截图 %s</figcaption></figure></article>"
            % (idx, _html.escape(ckey), idx, _html.escape(p_title), type_html,
               p_start, _html.escape(p_range), jump_html,
               _html.escape(summary), result_html, ext_html,
               _html.escape(img_src), _html.escape(img_src), idx, _html.escape(fmt(p_start)))
        )
    body = "".join(body_parts)
    toc = "".join(toc_items)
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
        ".step__summary{margin:8px 0}.point{scroll-margin-top:12px}"
        ".step__type{display:inline-block;margin-left:8px;padding:1px 8px;border:1px solid #2563eb;border-radius:999px;"
        "font-size:.72rem;color:#8ab4ff;background:#1e3a5f}"
        ".step__external{background:#2a2113;border:1px dashed #b5892e;border-radius:8px;padding:8px 12px;"
        "font-size:.88rem;color:#f0d9a0;margin:8px 0}"
        ".ov__src{font-size:.88rem;color:#c7dcff}"
        "@media print{nav.toc{display:none}.step{break-inside:avoid}}"
        "</style></head><body>"
        "<h1>" + _html.escape(title) + "</h1>"
        "<p>来源：" + source_html + " · 共 " + str(point_total) + " 个点"
        "（由 " + str(len(steps)) + " 句字幕按事件合并）· "
        + _html.escape(total_range) + "</p>"
        "<div class=\"overview\"><strong>攻略概览</strong>"
        + "".join(meta_rows) + goal_html + prereq_html
        + ("<p class=\"ov__src\">外部资料辅助：以下补充来自联网资料，仅供解释/核实，不代表视频实际内容。</p>" if ext_src_html else "")
        + ext_src_html +
        "<p>按事件合并成 " + str(point_total) + " 个点：一场对话 / 一场战斗 / 一段赶路算一个点；"
        "每点只写发生了什么和要注意什么，并配一张该段代表截图和起止时间。</p>"
        "<p class=\"ov__source\">整理来源：%s。</p><ol class=\"ov__list\">" % _html.escape(guide_source) + overview_items + "</ol></div>"
        "<nav class=\"toc\"><strong>目录</strong><ol>" + toc + "</ol></nav>"
        + body +
        "<h2>注意事项</h2><p>路线以视频画面为准；"
        "若地点名称与当前版本不一致，请以游戏内地图为准。本页由本地离线识别生成，未添加视频外内容。</p>"
        "</body></html>"
    )

    missing = [p for p in point_imgs if not os.path.exists(os.path.join(out_dir, p))]
    if missing:
        raise RuntimeError("图片生成失败，缺失: %s（请检查视频路径和ffmpeg）" % ", ".join(missing[:5]))

    html_path = os.path.join(out_dir, "攻略.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(page)
    single_path = None
    if single_file:
        single_page = page
        for rel in point_imgs:
            full = os.path.join(out_dir, rel)
            if os.path.exists(full):
                single_page = single_page.replace(_html.escape(rel), _data_uri(full))
        single_path = os.path.join(out_dir, "攻略_单文件.html")
        with open(single_path, "w", encoding="utf-8") as f:
            f.write(single_page)
    return {"html_path": html_path, "single_path": single_path, "steps": point_total, "out_dir": out_dir}
