import { useState, type FormEvent } from "react";

import { DeviceIcon, ShieldIcon, SparklesIcon } from "./Icons";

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
    <main className="login-page">
      <section className="login-showcase" aria-label="产品介绍">
        <div className="brand-lockup brand-lockup--light">
          <span className="brand-mark"><DeviceIcon /></span>
          <span>OfferPilot</span>
        </div>
        <div className="showcase-content">
          <span className="eyebrow eyebrow--dark"><SparklesIcon /> LangGraph × MCP × Skills</span>
          <h1>面向 AI 工程师的<br />求职多智能体工作台。</h1>
          <p>基于 LangGraph StateGraph 显式编排、双向 MCP 协议与渐进式 Skills，打通 JD 诊断、代码级防穿帮改简历与面试复盘记忆闭环。</p>
          <div className="capability-list">
            <div><span>01</span><p><strong>DAG 并行编排</strong>Send API 并发拉取 JD、本地源码、混合 RAG 与薄弱点</p></div>
            <div><span>02</span><p><strong>HITL 审批落盘</strong>Checkpointer 断点挂起，Diff 确认后再安全写入新简历</p></div>
            <div><span>03</span><p><strong>双向 MCP 生态</strong>自研 Career-Context MCP Server 支持跨 IDE 复用</p></div>
          </div>
        </div>
        <p className="showcase-footnote">OfferPilot Agent Engineering Platform · 2026</p>
      </section>

      <section className="login-panel">
        <div className="login-card">
          <div className="mobile-brand brand-lockup">
            <span className="brand-mark"><DeviceIcon /></span>
            <span>OfferPilot</span>
          </div>
          <span className="eyebrow"><ShieldIcon /> 安全工作台入口</span>
          <h2>欢迎回到 OfferPilot</h2>
          <p className="login-subtitle">使用求职主账户（candidate）或只读演示账户（demo）登录。</p>

          <form onSubmit={handleSubmit}>
            <label htmlFor="user-id">用户 ID</label>
            <input
              id="user-id"
              autoComplete="username"
              inputMode="text"
              placeholder="例如 candidate"
              value={userId}
              onChange={(event) => setUserId(event.target.value)}
              disabled={loading}
              required
            />
            <label htmlFor="password">密码</label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              placeholder="请输入登录密码"
              minLength={8}
              maxLength={128}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={loading}
              required
            />
            {error && <div className="form-error" role="alert">{error}</div>}
            <button className="primary-button" type="submit" disabled={loading || !userId || !password}>
              {loading ? <span className="button-loader" /> : "进入求职工作台"}
            </button>
          </form>

          <div className="login-security-note">
            <ShieldIcon />
            <span>JWT 仅保存在当前标签页，写操作强制执行 RBAC 与人工 Diff 审批。</span>
          </div>
        </div>
      </section>
    </main>
  );
}
