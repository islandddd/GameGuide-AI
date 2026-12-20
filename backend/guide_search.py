# -*- coding: utf-8 -*-
"""攻略联网资料搜索（可选能力）。

设计原则：
- 零新依赖、零收费 API：用项目已有的 requests 调 Bing 网页搜索，再抓少量页面正文。
- 只作补充证据（B 类）：外部资料只能进提示词的 external_note/external_sources，
  不能替代视频字幕，页面上与视频内容明确区分。
- 失败自动退回：搜索/抓取/解析任一步失败都返回空列表，攻略生成继续走纯字幕模式，
  不影响本地规则与 DeepSeek 主流程。
- 关键词必须带游戏名或任务名，避免搜到其他游戏的同名任务；结果为空直接返回空。
"""
import re
import urllib.parse

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
_TIMEOUT = 15
_MAX_RESULTS = 6
_MAX_TEXT_PER_SOURCE = 900


def _clean_text(html):
    html = re.sub(r"<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>",
                  " ", html or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _bing_search(query):
    """Bing 网页搜索：返回 [(标题, URL), ...]，失败返回空列表。"""
    if requests is None or not query.strip():
        return []
    url = "https://www.bing.com/search?q=" + urllib.parse.quote(query) + "&setlang=zh-CN"
    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, timeout=_TIMEOUT)
        resp.raise_for_status()
        html = resp.text or ""
    except Exception:
        return []
    items = re.findall(r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, flags=re.S)
    out = []
    seen = set()
    for href, title in items:
        href = (href or "").strip()
        title = re.sub(r"<[^>]+>", "", title or "").strip()
        if not href.startswith("http") or not title or href in seen:
            continue
        seen.add(href)
        out.append((title, href))
        if len(out) >= _MAX_RESULTS:
            break
    return out


def _fetch_page_text(url):
    """抓取单个页面正文，失败返回空字符串。"""
    if requests is None or not url.startswith("http"):
        return ""
    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, timeout=_TIMEOUT)
        resp.raise_for_status()
        return _clean_text(resp.text or "")
    except Exception:
        return ""


def search_game_materials(game_name, quest_name, extra_keywords=None, limit_sources=3):
    """根据游戏名+任务名搜索攻略资料，返回 external_materials 列表。

    每项为 {"title": ..., "url": ..., "text": ...}，与 guide_builder 的
    external_materials 约定一致。无结果/失败返回 []（调用方退回纯字幕模式）。
    """
    game = (game_name or "").strip()
    quest = (quest_name or "").strip()
    if not game and not quest:
        return []
    queries = []
    if game and quest:
        queries.append("%s %s 攻略" % (game, quest))
        queries.append("%s %s walkthrough" % (game, quest))
    elif quest:
        queries.append("%s 攻略" % quest)
    if extra_keywords:
        queries.append(str(extra_keywords).strip())
    # 去重保序
    uniq = []
    for q in queries:
        if q and q not in uniq:
            uniq.append(q)

    candidates = []
    seen_urls = set()
    for q in uniq:
        for title, url in _bing_search(q):
            if url in seen_urls:
                continue
            seen_urls.add(url)
            # 关键词校验：标题或 URL 至少命中游戏名/任务名之一，避免串到别的游戏
            hay = (title + " " + url)
            if game and game not in hay and quest and quest not in hay:
                continue
            if not game and not quest:
                continue
            candidates.append((title, url))
            if len(candidates) >= limit_sources * 2:
                break
        if len(candidates) >= limit_sources:
            break

    materials = []
    for title, url in candidates[:limit_sources * 2]:
        text = _fetch_page_text(url)
        if not text:
            continue
        # 正文无游戏/任务名时视为不相关，丢弃（防同名任务串扰）
        if game and quest and game not in text[:2000] and quest not in text[:2000]:
            continue
        materials.append({
            "title": title[:60],
            "url": url[:300],
            "text": text[:_MAX_TEXT_PER_SOURCE],
        })
        if len(materials) >= limit_sources:
            break
    return materials
