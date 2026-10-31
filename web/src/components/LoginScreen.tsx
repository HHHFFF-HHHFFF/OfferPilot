import { useState, type FormEvent } from "react";

import { DeviceIcon, ShieldIcon, SparklesIcon, TargetIcon } from "./Icons";

type LoginScreenProps = {
  loading: boolean;
  error: string;
  onLogin: (userId: string, password: string) => Promise<void>;
};

export function LoginScreen({ loading, error, onLogin }: LoginScreenProps) {
  const [userId, setUserId] = useState("candidate");
  const [password, setPassword] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await onLogin(userId.trim(), password);
  }

  return (
    <main className="auth-page">
      <section className="auth-hero" aria-label="产品介绍">
        <div className="auth-hero__brand">
          <span className="brand-mark"><DeviceIcon /></span>
          <span>OfferPilot</span>
        </div>

        <div className="auth-hero__body">
          <span className="auth-kicker">
            <SparklesIcon /> LangGraph · MCP · Progressive Skills
          </span>
          <h1>多智能体求职<br />辅助工作台</h1>
          <p className="auth-lead">
            将 JD 深度诊断、有据可查的简历优化与面试复盘记忆整合到同一工作空间，让每一次投递和面试都有清晰沉淀。
          </p>

          <div className="auth-features">
            <div className="auth-feature">
              <span className="auth-feature__icon"><TargetIcon /></span>
              <div>
                <strong>并行多源诊断</strong>
                <p>通过 LangGraph 并行拉取 JD、本地简历、知识库与历史薄弱点，自动汇总匹配矩阵与备考缺口。</p>
              </div>
            </div>
            <div className="auth-feature">
              <span className="auth-feature__icon"><ShieldIcon /></span>
              <div>
                <strong>人工 Diff 审批落盘</strong>
                <p>高危文件写入前自动挂起等待确认，展示红绿差异预览，永不静默覆盖主简历。</p>
              </div>
            </div>
            <div className="auth-feature">
              <span className="auth-feature__icon"><SparklesIcon /></span>
              <div>
                <strong>双向 MCP 与渐进式 Skills</strong>
                <p>按需加载业务 SOP 节省上下文，自研知识与记忆服务支持跨 IDE 复用。</p>
              </div>
            </div>
          </div>
        </div>

        <p className="auth-hero__foot">OfferPilot Workspace · 2026</p>
      </section>

      <section className="auth-form-pane">
        <div className="auth-card">
          <div className="auth-card__mobile-brand">
            <span className="brand-mark"><DeviceIcon /></span>
            <span>OfferPilot</span>
          </div>

          <span className="auth-badge"><ShieldIcon /> 安全工作台入口</span>
          <h2>欢迎回来</h2>
          <p className="auth-subtitle">使用主账户（candidate）或只读演示账户（demo）登录。</p>

          <form className="auth-form" onSubmit={handleSubmit}>
            <div className="field">
              <label htmlFor="user-id">账户 ID</label>
              <input
                id="user-id"
                className="input"
                autoComplete="username"
                placeholder="例如 candidate"
                value={userId}
                onChange={(event) => setUserId(event.target.value)}
                disabled={loading}
                required
              />
            </div>

            <div className="field">
              <label htmlFor="password">登录密码</label>
              <input
                id="password"
                className="input"
                type="password"
                autoComplete="current-password"
                placeholder="请输入 8 位以上密码"
                minLength={8}
                maxLength={128}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={loading}
                required
              />
            </div>

            {error && <div className="notice notice--error" role="alert">{error}</div>}

            <button
              className="btn btn--primary btn--lg btn--block"
              type="submit"
              disabled={loading || !userId || !password}
            >
              {loading ? <span className="spinner spinner--sm" /> : "进入求职工作台"}
            </button>
          </form>

          <div className="auth-note">
            <ShieldIcon />
            <span>令牌仅保存在当前浏览器标签页，所有写操作均受 RBAC 与人工审批保护。</span>
          </div>
        </div>
      </section>
    </main>
  );
}
