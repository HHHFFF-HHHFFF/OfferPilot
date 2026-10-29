import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  getRuntimeSettings,
  testRuntimeConnection,
  updateCurrentUser,
  updateRuntimeSettings,
} from "../lib/api";
import type { ConnectionTestResult, CurrentUser, RuntimeSettings } from "../types";
import { Notice, PageHeader } from "./AppShell";
import { ImageIcon, PlugIcon, ShieldIcon, SparklesIcon } from "./Icons";

type SettingsWorkspaceProps = {
  token: string;
  user: CurrentUser;
  onProfileUpdated: (user: CurrentUser) => void;
  onUnauthorized: () => void;
};

const PROVIDER_PRESETS = [
  {
    label: "DeepSeek V3（推荐基准）",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
    protocol: "chat_completions" as const,
  },
  {
    label: "OpenAI Responses",
    base_url: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
    protocol: "responses" as const,
  },
  {
    label: "通义千问兼容接口",
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
    protocol: "chat_completions" as const,
  },
];

export function SettingsWorkspace({
  token,
  user,
  onProfileUpdated,
  onUnauthorized,
}: SettingsWorkspaceProps) {
  const [displayName, setDisplayName] = useState(user.display_name);
  const [targetRole, setTargetRole] = useState(user.target_role);
  const [savingProfile, setSavingProfile] = useState(false);

  const [runtime, setRuntime] = useState<RuntimeSettings | null>(null);
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [chatModel, setChatModel] = useState("deepseek-chat");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [protocol, setProtocol] = useState<"chat_completions" | "responses">("chat_completions");
  const [timeoutSeconds, setTimeoutSeconds] = useState(90);
  const [enableVision, setEnableVision] = useState(true);

  const [savingRuntime, setSavingRuntime] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResult | null>(null);
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  useEffect(() => {
    setDisplayName(user.display_name);
    setTargetRole(user.target_role);
  }, [user]);

  const loadRuntime = useCallback(async () => {
    try {
      const data = await getRuntimeSettings(token);
      setRuntime(data);
      setBaseUrl(data.base_url);
      setChatModel(data.chat_model_name);
      setProtocol(data.api_protocol);
      setTimeoutSeconds(data.request_timeout_seconds);
      setEnableVision(data.enable_vision);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
    }
  }, [onUnauthorized, token]);

  useEffect(() => {
    void loadRuntime();
  }, [loadRuntime]);

  async function handleSaveProfile(event: FormEvent) {
    event.preventDefault();
    if (!displayName.trim()) return;
    setSavingProfile(true);
    setNotice(null);
    try {
      const updated = await updateCurrentUser(token, {
        display_name: displayName.trim(),
        target_role: targetRole.trim() || "通用求职方向",
      });
      onProfileUpdated(updated);
      setNotice({ type: "success", text: "个人信息已保存，欢迎语和侧栏名称已同步更新。" });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setNotice({
        type: "error",
        text: error instanceof Error ? error.message : "保存个人信息失败。",
      });
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleSaveRuntime(event: FormEvent) {
    event.preventDefault();
    setSavingRuntime(true);
    setNotice(null);
    try {
      const updated = await updateRuntimeSettings(token, {
        base_url: baseUrl.trim(),
        chat_model_name: chatModel.trim(),
        api_key: apiKeyInput.trim() || undefined,
        api_protocol: protocol,
        request_timeout_seconds: Math.max(15, Math.min(300, Number(timeoutSeconds) || 90)),
        enable_vision: enableVision,
      });
      setRuntime(updated);
      setApiKeyInput("");
      setNotice({ type: "success", text: "模型 API 与多模态配置已保存并立即生效。" });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setNotice({
        type: "error",
        text: error instanceof Error ? error.message : "保存 API 配置失败。",
      });
    } finally {
      setSavingRuntime(false);
    }
  }

  async function handleTestConnection() {
    setTesting(true);
    setTestResult(null);
    setNotice(null);
    try {
      const res = await testRuntimeConnection(token, {
        base_url: baseUrl.trim(),
        api_key: apiKeyInput.trim() || undefined,
        chat_model_name: chatModel.trim(),
        api_protocol: protocol,
        request_timeout_seconds: Math.max(15, Math.min(300, Number(timeoutSeconds) || 90)),
      });
      setTestResult(res);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setTestResult({
        ok: false,
        latency_ms: 0,
        protocol,
        model: chatModel,
        message: error instanceof Error ? error.message : "测试连接失败",
        preview: "",
      });
    } finally {
      setTesting(false);
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="个人信息与工作台设置"
        description="自定义昵称与求职方向，配置任意兼容 OpenAI / Responses 协议的模型 API，并控制视觉多模态能力。"
      />

      {notice && <Notice type={notice.type} text={notice.text} />}

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>模型 API 与接口协议</h2>
            <p>支持 DeepSeek、OpenAI、通义千问及任意兼容中转站，配置保存在本地私有文件（不提交 Git）。</p>
          </div>
          {runtime && (
            <span className={`pill ${runtime.has_api_key ? "pill--ok" : "pill--warn"}`}>
              <SparklesIcon />
              {runtime.has_api_key ? `已配置 Key (${runtime.api_key_masked})` : "未配置 Key（离线降级）"}
            </span>
          )}
        </div>

        <div className="preset-row">
          <span className="meta-kicker" style={{ marginBottom: 0 }}>快速填入预设：</span>
          {PROVIDER_PRESETS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={user.role !== "admin"}
              onClick={() => {
                setBaseUrl(preset.base_url);
                setChatModel(preset.model);
                setProtocol(preset.protocol);
                setTestResult(null);
              }}
            >
              {preset.label}
            </button>
          ))}
        </div>

        <form className="form-grid" onSubmit={(e) => void handleSaveRuntime(e)}>
          <div className="field">
            <label htmlFor="base-url">Base URL</label>
            <input
              id="base-url"
              className="input"
              placeholder="例如：https://api.deepseek.com/v1"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              disabled={user.role !== "admin"}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="api-key">API Key（留空则沿用已保存密钥）</label>
            <input
              id="api-key"
              className="input"
              type="password"
              placeholder={runtime?.has_api_key ? "已保存，填入新 Key 可覆盖" : "输入 sk-..."}
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
              disabled={user.role !== "admin"}
            />
          </div>

          <div className="field">
            <label htmlFor="chat-model">模型名称</label>
            <input
              id="chat-model"
              className="input"
              placeholder="例如：deepseek-chat / gpt-4o-mini / qwen-plus"
              value={chatModel}
              onChange={(e) => setChatModel(e.target.value)}
              disabled={user.role !== "admin"}
              required
            />
          </div>

          <div className="field">
            <label>接口协议</label>
            <div className="segmented" role="radiogroup" aria-label="接口协议选择">
              <button
                type="button"
                className={protocol === "chat_completions" ? "is-active" : ""}
                disabled={user.role !== "admin"}
                onClick={() => setProtocol("chat_completions")}
              >
                通用 Chat Completions
              </button>
              <button
                type="button"
                className={protocol === "responses" ? "is-active" : ""}
                disabled={user.role !== "admin"}
                onClick={() => setProtocol("responses")}
              >
                OpenAI Responses
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="timeout-sec">模型单次请求超时上限（秒）</label>
            <input
              id="timeout-sec"
              className="input"
              type="number"
              min={15}
              max={300}
              value={timeoutSeconds}
              onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
              disabled={user.role !== "admin"}
            />
            <span className="field-hint">
              默认 90 秒（连接超时固定 10 秒）。长简历改写或慢推理模型建议保持 90~180 秒，避免过短导致误杀。
            </span>
          </div>

          <div className="field">
            <label>多模态能力（视觉图片理解）</label>
            <label className="switch-row">
              <input
                type="checkbox"
                checked={enableVision}
                onChange={(e) => setEnableVision(e.target.checked)}
                disabled={user.role !== "admin"}
              />
              <span className="switch-copy">
                <strong><ImageIcon /> 允许在对话中上传截图 / 图片</strong>
                <small>适合发送招聘 JD 截图、简历排版截图或面试白板图（需所选模型支持视觉输入）。</small>
              </span>
            </label>
          </div>

          {testResult && (
            <div className="field field--full">
              <div className={`notice ${testResult.ok ? "notice--success" : "notice--error"}`}>
                <strong>{testResult.ok ? "连接测试通过" : "连接测试失败"}：</strong>
                {testResult.message}
                {testResult.preview ? ` · 返回示例：${testResult.preview}` : ""}
              </div>
            </div>
          )}

          <div className="form-actions">
            <button
              type="submit"
              className="btn btn--primary"
              disabled={savingRuntime || user.role !== "admin"}
            >
              {savingRuntime ? "保存中…" : "保存 API 配置"}
            </button>
            <button
              type="button"
              className="btn btn--secondary"
              disabled={testing || user.role !== "admin"}
              onClick={() => void handleTestConnection()}
            >
              <PlugIcon /> {testing ? "正在测试连接…" : "测试连接"}
            </button>
            {user.role !== "admin" && (
              <span className="mono-sub">只读演示账户不可修改 API 配置</span>
            )}
          </div>
        </form>
      </section>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>个人信息</h2>
            <p>用于工作台问候和 Agent 理解你的求职方向。</p>
          </div>
          <span className="pill pill--neutral">
            账户 ID：{user.user_id} · {user.role === "admin" ? "主账户" : "只读演示"}
          </span>
        </div>

        <form className="form-grid" onSubmit={(e) => void handleSaveProfile(e)}>
          <div className="field">
            <label htmlFor="profile-name">显示昵称</label>
            <input
              id="profile-name"
              className="input"
              placeholder="例如：小陈 / 同学"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="profile-role">当前求职方向</label>
            <input
              id="profile-role"
              className="input"
              placeholder="例如：AI 应用开发 / 后端开发 / 产品经理"
              value={targetRole}
              onChange={(e) => setTargetRole(e.target.value)}
            />
          </div>

          <div className="form-actions">
            <button type="submit" className="btn btn--primary" disabled={savingProfile}>
              {savingProfile ? "保存中…" : "保存个人信息"}
            </button>
          </div>
        </form>
      </section>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>本地工作区与安全边界</h2>
            <p>OfferPilot 仅在受限工作区内读写简历，主简历受保护禁止直接覆盖。</p>
          </div>
        </div>
        <div className="item-card">
          <div className="item-card__head">
            <div className="item-card__title-group">
              <ShieldIcon />
              <strong>受限工作区目录</strong>
            </div>
            <code className="tag">{runtime?.workspace_root || "data/workspace"}</code>
          </div>
          <p className="item-card__desc">
            把你的主简历放进该目录的 <code>resume_master.md</code>，每次改写都会先弹出红绿 Diff 审批，确认后再另存为新版本文件。
          </p>
        </div>
      </section>
    </div>
  );
}
