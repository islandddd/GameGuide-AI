import { useEffect, useState } from "react";
import axios from "axios";
import { Play, FolderOpen, FileText, RefreshCw } from "lucide-react";
import { getSettings, updateSettings } from "../api/settingsService";

const api = axios.create({ baseURL: "/api", timeout: 120000 });
api.interceptors.response.use(
  (r) => r.data,
  (e) => Promise.reject(new Error(e.response?.data?.detail || e.message || "请求失败"))
);

const THEMES = ["深色", "浅色", "午夜蓝", "森林绿"];

export default function GuidePage() {
  const [url, setUrl] = useState("");
  const [file, setFile] = useState(null);
  const [taskId, setTaskId] = useState("");
  const [task, setTask] = useState(null);
  const [error, setError] = useState("");
  const [settings, setSettings] = useState({});
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    getSettings().then(setSettings).catch(() => {});
    try {
      const saved = localStorage.getItem("guide_task_id");
      if (saved) setTaskId(saved);
    } catch {}
  }, []);

  useEffect(() => {
    if (!taskId) return;
    try { localStorage.setItem("guide_task_id", taskId); } catch {}
    let alive = true;
    const poll = async () => {
      try {
        const t = await api.get(`/guide/task/${taskId}`);
        if (!alive) return;
        setTask(t);
        if (t.stage === "完成" || t.stage === "失败") {
          try { localStorage.removeItem("guide_task_id"); } catch {}
          clearInterval(timer);
        }
      } catch (e) {
        if (!alive) return;
        setError(e.message);
        clearInterval(timer);
      }
    };
    poll();
    const timer = setInterval(poll, 1500);
    return () => { alive = false; clearInterval(timer); };
  }, [taskId]);

  const patch = (updates) => setSettings((s) => ({ ...s, ...updates }));

  const saveSettings = async () => {
    setSaving(true);
    setMsg("");
    try {
      const updates = {
        llm_enabled: !!settings.llm_enabled,
        vlm_enabled: !!settings.vlm_enabled,
        llm_api_key: settings.llm_api_key || "",
        llm_api_url: settings.llm_api_url || "",
        llm_model_type: settings.llm_model_type || "",
        vlm_api_key: settings.vlm_api_key || "",
        vlm_api_url: settings.vlm_api_url || "",
        vlm_model_type: settings.vlm_model_type || "",
        appearance_bg_color: settings.appearance_bg_color || "#111827",
        appearance_bg_image: settings.appearance_bg_image || "",
        appearance_opacity: Number(settings.appearance_opacity ?? 0.92),
        appearance_theme: settings.appearance_theme || "深色",
        guide_shots_per_step: Number(settings.guide_shots_per_step || 3),
        guide_filter_duplicates: !!settings.guide_filter_duplicates,
        guide_tidy_subtitles: !!settings.guide_tidy_subtitles,
        guide_single_file: !!settings.guide_single_file,
        guide_output_dir: settings.guide_output_dir || "",
      };
      const r = await updateSettings(updates);
      if (r?.settings) setSettings(r.settings);
      setMsg("设置已保存（本机保存，Key 不会出现在生成的 HTML 中）");
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const resetAppearance = () => {
    patch({
      appearance_bg_color: "#111827",
      appearance_bg_image: "",
      appearance_opacity: 0.92,
      appearance_theme: "深色",
    });
    setMsg("已恢复默认外观（点保存后生效）");
  };

  const start = async () => {
    setError("");
    setTask(null);
    try {
      let data;
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        if (settings.guide_output_dir) fd.append("output_dir", settings.guide_output_dir);
        fd.append("shots_per_step", String(settings.guide_shots_per_step || 3));
        fd.append("filter_duplicates", settings.guide_filter_duplicates ? "true" : "false");
        fd.append("tidy_subtitles", settings.guide_tidy_subtitles ? "true" : "false");
        fd.append("single_file", settings.guide_single_file ? "true" : "false");
        data = await api.post("/guide/upload", fd, {
          headers: { "Content-Type": "multipart/form-data" },
          timeout: 600000,
        });
      } else if (url.trim()) {
        data = await api.post("/guide/link", {
          url: url.trim(),
          output_dir: settings.guide_output_dir || undefined,
          shots_per_step: Number(settings.guide_shots_per_step || 3),
          filter_duplicates: !!settings.guide_filter_duplicates,
          tidy_subtitles: !!settings.guide_tidy_subtitles,
          single_file: !!settings.guide_single_file,
        });
      } else {
        throw new Error("请先粘贴视频链接，或选择一个本地视频文件");
      }
      setTaskId(data.task_id);
    } catch (e) {
      setError(e.message);
    }
  };

  const openFile = (path) => {
    if (!path) {
      setError("没有可打开的文件路径，请检查输出目录");
      return;
    }
    window.open(`/api/guide/open?path=${encodeURIComponent(path)}`, "_blank", "noopener,noreferrer");
  };

  const openFolder = async (path) => {
    if (!path) {
      setError("输出文件夹未知");
      return;
    }
    try {
      await api.get("/guide/open", { params: { path } });
    } catch (e) {
      setError(e.message || "打开文件夹失败");
    }
  };

  const result = task?.result || null;
  const progress = task?.progress || 0;
  const deepseekOn = !!settings.llm_enabled;
  const deepseekReady = deepseekOn && !!String(settings.llm_api_key || "").trim();
  const deepseekText = !deepseekOn
    ? "未启用：生成时走本地关键词规则，不联网、不调用模型"
    : deepseekReady
      ? "已启用：生成时按统一规则分批归纳大目标/小目标，编号校验不通过或调用失败会自动回退本地规则"
      : "已启用开关但本机还没填 API Key：实际仍走本地关键词规则，不调用模型";

  return (
    <div className="guide-page" style={{ maxWidth: 980, margin: "0 auto", paddingBottom: 40, color: "#111827" }}>
      <h1 style={{ fontSize: 28, marginBottom: 6 }}>游戏攻略生成</h1>
      <p style={{ opacity: 0.8, marginTop: 0 }}>
        粘贴 Bilibili 链接或选择本地视频，本地识别讲解并生成图文攻略 HTML。不配置模型也能用离线流程。
      </p>
      <div className="guide-status" style={{ border: "1px solid #2563eb", background: "#dbeafe", color: "#1e3a8a", borderRadius: 10, padding: "10px 14px", marginBottom: 16, fontSize: 13, lineHeight: 1.9 }}>
        <div><strong>当前实际流程：</strong>本地离线 Paraformer 语音识别（带时间戳）+ FFmpeg 截图 + 两级规则整理（不联网、不需要 Key 也能生成）</div>
        <div>
          <strong>DeepSeek 文本模型：</strong>
          {deepseekText}
        </div>
        <div>
          <strong>视觉模型：</strong>本次未接入（开关只保存配置，不参与攻略生成）
        </div>
        <div style={{ marginTop: 6 }}>
          <strong>整理规则：</strong>大目标＝一段完整阶段（前往/战斗/开箱取得等）按字幕顺序划分；小目标＝一步动作（动词+对象）；
          只用字幕里出现过的地点、敌人、道具和结果，不编造坐标、数值、奖励和打法；每步保留原文、起止时间戳和真实截图。
          本地版靠关键词分章+原字幕标题；启用 DeepSeek 后按同一规则分批归纳大目标/小目标并校验编号不漏、不重、不乱序，失败自动回退本地版。
          默认地址 https://api.deepseek.com，默认模型 deepseek-chat，可在下方模型设置里修改。
        </div>
      </div>

      <section style={{ border: "1px solid #2a2f3a", borderRadius: 12, padding: 16, marginBottom: 16 }}>
        <h2 style={{ marginTop: 0 }}>1. 视频输入</h2>
        <label style={{ display: "block", marginBottom: 8 }}>Bilibili 视频链接</label>
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://www.bilibili.com/video/BV..."
          style={{ width: "100%", padding: "10px 12px", borderRadius: 8, marginBottom: 12 }}
        />
        <label style={{ display: "block", marginBottom: 8 }}>本地视频文件（选填，优先于链接）</label>
        <input type="file" accept="video/*,audio/*" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        {file && <div style={{ marginTop: 8, opacity: 0.85 }}>已选择：{file.name}</div>}
      </section>

      <section style={{ border: "1px solid #2a2f3a", borderRadius: 12, padding: 16, marginBottom: 16 }}>
        <h2 style={{ marginTop: 0 }}>2. 生成设置</h2>
        <label style={{ display: "block", marginBottom: 8 }}>输出文件夹（留空用默认）</label>
        <input
          value={settings.guide_output_dir || ""}
          onChange={(e) => patch({ guide_output_dir: e.target.value })}
          placeholder="例如 D:\\GameGuide输出"
          style={{ width: "100%", padding: "10px 12px", borderRadius: 8, marginBottom: 12 }}
        />
        <label style={{ display: "block", marginBottom: 8 }}>
          每步截图候选数（1–5，默认 3）
          <input
            type="number" min="1" max="5"
            value={settings.guide_shots_per_step || 3}
            onChange={(e) => patch({ guide_shots_per_step: Number(e.target.value) })}
            style={{ marginLeft: 10, width: 80, padding: "6px 8px", borderRadius: 8 }}
          />
        </label>
        <label style={{ display: "block", margin: "8px 0" }}>
          <input type="checkbox" checked={!!settings.guide_filter_duplicates}
            onChange={(e) => patch({ guide_filter_duplicates: e.target.checked })} /> 过滤重复截图
        </label>
        <label style={{ display: "block", margin: "8px 0" }}>
          <input type="checkbox" checked={!!settings.guide_tidy_subtitles}
            onChange={(e) => patch({ guide_tidy_subtitles: e.target.checked })} /> 整理字幕（合并短句、去掉过渡语）
        </label>
        <label style={{ display: "block", margin: "8px 0" }}>
          <input type="checkbox" checked={!!settings.guide_single_file}
            onChange={(e) => patch({ guide_single_file: e.target.checked })} /> 生成单文件 HTML（图片内嵌，复制一个文件即可看）
        </label>
      </section>

      <section style={{ border: "1px solid #2a2f3a", borderRadius: 12, padding: 16, marginBottom: 16 }}>
        <h2 style={{ marginTop: 0 }}>3. 模型设置（可留空）</h2>
        <label style={{ display: "block", margin: "8px 0" }}>
          <input type="checkbox" checked={!!settings.llm_enabled}
            onChange={(e) => patch({ llm_enabled: e.target.checked })} /> 启用 DeepSeek 文本模型（按规则归纳大目标/小目标，失败自动回退本地规则）
        </label>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr 1fr", gap: 8, marginBottom: 10 }}>
          <input placeholder="DeepSeek API Key" type="password"
            value={settings.llm_api_key || ""}
            onChange={(e) => patch({ llm_api_key: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
          <input placeholder="API 地址，如 https://api.deepseek.com"
            value={settings.llm_api_url || ""}
            onChange={(e) => patch({ llm_api_url: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
          <input placeholder="模型名，如 deepseek-chat"
            value={settings.llm_model_type || ""}
            onChange={(e) => patch({ llm_model_type: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
        </div>
        <label style={{ display: "block", margin: "8px 0" }}>
          <input type="checkbox" checked={!!settings.vlm_enabled}
            onChange={(e) => patch({ vlm_enabled: e.target.checked })} /> 启用视觉模型（本次未接入，只保存配置）
        </label>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr 1fr", gap: 8 }}>
          <input placeholder="视觉 API Key" type="password"
            value={settings.vlm_api_key || ""}
            onChange={(e) => patch({ vlm_api_key: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
          <input placeholder="API 地址"
            value={settings.vlm_api_url || ""}
            onChange={(e) => patch({ vlm_api_url: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
          <input placeholder="模型名"
            value={settings.vlm_model_type || ""}
            onChange={(e) => patch({ vlm_model_type: e.target.value })} style={{ padding: "9px 10px", borderRadius: 8 }} />
        </div>
        <p style={{ opacity: 0.75, fontSize: 13, margin: "4px 0 8px" }}>
          地址或模型留空时默认 https://api.deepseek.com + deepseek-chat；模型只用来归纳标题和分章，正文始终是字幕原文。
        </p>
        <button type="button"
          onClick={() => patch({ llm_api_url: "https://api.deepseek.com", llm_model_type: "deepseek-chat" })}
          style={{ padding: "8px 14px", borderRadius: 8, cursor: "pointer", marginBottom: 10 }}>
          填入 DeepSeek 默认地址与模型
        </button>
        <p style={{ opacity: 0.75, fontSize: 13 }}>Key 只保存在本机设置文件中，不会写进生成的 HTML。</p>
      </section>

      <section style={{ border: "1px solid #2a2f3a", borderRadius: 12, padding: 16, marginBottom: 16 }}>
        <h2 style={{ marginTop: 0 }}>4. 外观设置</h2>
        <label style={{ display: "block", marginBottom: 8 }}>预设主题</label>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
          {THEMES.map((t) => (
            <button key={t} type="button"
              onClick={() => patch({ appearance_theme: t })}
              style={{ padding: "8px 14px", borderRadius: 999, cursor: "pointer",
                background: settings.appearance_theme === t ? "#2563eb" : "#1f2937", color: "#fff", border: "1px solid #374151" }}>
              {t}
            </button>
          ))}
        </div>
        <label style={{ display: "block", marginBottom: 8 }}>
          背景颜色
          <input type="color" value={settings.appearance_bg_color || "#111827"}
            onChange={(e) => patch({ appearance_bg_color: e.target.value })}
            style={{ marginLeft: 10, verticalAlign: "middle" }} />
          <span style={{ marginLeft: 8 }}>{settings.appearance_bg_color || "#111827"}</span>
        </label>
        <label style={{ display: "block", margin: "10px 0" }}>背景图片路径（可选，本地图片路径）</label>
        <input value={settings.appearance_bg_image || ""}
          onChange={(e) => patch({ appearance_bg_image: e.target.value })}
          placeholder="例如 D:\\wallpaper.jpg（留空只用颜色）"
          style={{ width: "100%", padding: "10px 12px", borderRadius: 8, marginBottom: 12 }} />
        <label style={{ display: "block", marginBottom: 12 }}>
          背景透明度：{Number(settings.appearance_opacity ?? 0.92)}
          <input type="range" min="0.3" max="1" step="0.01"
            value={settings.appearance_opacity ?? 0.92}
            onChange={(e) => patch({ appearance_opacity: Number(e.target.value) })}
            style={{ marginLeft: 12, width: 220, verticalAlign: "middle" }} />
        </label>
        <button type="button" onClick={resetAppearance}
          style={{ padding: "9px 16px", borderRadius: 8, cursor: "pointer" }}>
          <RefreshCw size={14} style={{ verticalAlign: "-2px" }} /> 恢复默认外观
        </button>
        <p style={{ opacity: 0.75, fontSize: 13 }}>
          当前外观预览：背景 {settings.appearance_bg_color || "#111827"}，主题 {settings.appearance_theme || "深色"}，透明度 {settings.appearance_opacity ?? 0.92}
        </p>
      </section>

      <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 16, flexWrap: "wrap" }}>
        <button type="button" onClick={saveSettings} disabled={saving}
          style={{ padding: "11px 18px", borderRadius: 10, cursor: "pointer" }}>
          {saving ? "保存中..." : "保存设置"}
        </button>
        <button type="button" onClick={start}
          style={{ padding: "12px 22px", borderRadius: 10, cursor: "pointer", background: "#2563eb", color: "#fff", border: "none", fontWeight: 700 }}>
          <Play size={16} style={{ verticalAlign: "-3px" }} /> 开始生成攻略
        </button>
        {msg && <span style={{ opacity: 0.85 }}>{msg}</span >}
      </div>

      {error && (
        <div style={{ border: "1px solid #7f1d1d", background: "#2a1215", borderRadius: 10, padding: 12, marginBottom: 16 }}>
          出错了：{error}
        </div>
      )}

      {task && (
        <section style={{ border: "1px solid #2a2f3a", borderRadius: 12, padding: 16 }}>
          <h2 style={{ marginTop: 0 }}>处理进度：{task.stage}</h2>
          <div style={{ height: 12, background: "#1f2937", borderRadius: 999, overflow: "hidden", marginBottom: 10 }}>
            <div style={{ height: "100%", width: `${progress}%`, background: "#2563eb", transition: "width .3s" }} />
          </div>
          <div style={{ opacity: 0.85, marginBottom: 10 }}>
            {task.message}（{progress}%）
          </div>
          {task.stage === "失败" && (
            <div style={{ color: "#fca5a5" }}>失败原因：{task.error || "未知错误，请把链接或本地文件再确认一次"}</div>
          )}
          {task.stage === "完成" && result && (
            <div>
              <p>生成成功：{result.title}</p>
              <p style={{ fontSize: 13, opacity: 0.85 }}>
                HTML：{result.single_path || result.html_path}<br />
                输出文件夹：{result.out_dir}（共 {result.steps} 步）
              </p>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                <button type="button" onClick={() => openFile(result.single_path || result.html_path)}
                  style={{ padding: "10px 16px", borderRadius: 10, cursor: "pointer", background: "#2563eb", color: "#fff", border: "none" }}>
                  <FileText size={15} style={{ verticalAlign: "-2px" }} /> 打开攻略 HTML
                </button>
                <button type="button" onClick={() => openFolder(result.out_dir)}
                  style={{ padding: "10px 16px", borderRadius: 10, cursor: "pointer" }}>
                  <FolderOpen size={15} style={{ verticalAlign: "-2px" }} /> 打开输出文件夹
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
