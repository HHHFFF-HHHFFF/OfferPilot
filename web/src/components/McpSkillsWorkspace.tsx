import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createApplication,
  deleteApplication,
  getMcpStatus,
  listApplications,
  listSkills,
  updateApplicationStage,
} from "../lib/api";
import type {
  CurrentUser,
  JobApplication,
  MCPServerStatus,
  SkillSummary,
} from "../types";
import {
  ArrowLeftIcon,
  DeviceIcon,
  LogoutIcon,
  RefreshIcon,
  ShieldIcon,
  SparklesIcon,
  TrashIcon,
} from "./Icons";

type McpSkillsWorkspaceProps = {
  token: string;
  user: CurrentUser;
  onBack: () => void;
  onLogout: () => void;
};

const STAGES = [
  { value: "preparing", label: "准备中" },
  { value: "applied", label: "已投递" },
  { value: "interview_1", label: "一面中" },
  { value: "interview_2", label: "二面/终面" },
  { value: "offer", label: "已拿 Offer" },
];

export function McpSkillsWorkspace({
  token,
  user,
  onBack,
  onLogout,
}: McpSkillsWorkspaceProps) {
  const [mcpServers, setMcpServers] = useState<MCPServerStatus[]>([]);
  const [skills, setSkills] = useState<SkillSummary[]>([]);
  const [applications, setApplications] = useState<JobApplication[]>([]);
  const [probing, setProbing] = useState(false);
  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  const [jdSummary, setJdSummary] = useState("");
  const [notice, setNotice] = useState("");

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) onLogout();
      else setNotice(error instanceof Error ? error.message : "加载失败");
    },
    [onLogout],
  );

  const loadAll = useCallback(
    async (probeMcp = false) => {
      if (probeMcp) setProbing(true);
      try {
        const [mcpData, skillsData, appData] = await Promise.all([
          getMcpStatus(token, probeMcp),
          listSkills(token),
          listApplications(token),
        ]);
        setMcpServers(mcpData);
        setSkills(skillsData);
        setApplications(appData);
        if (probeMcp) setNotice("已完成实时 MCP stdio 协议工具发现（tools/list）。");
      } catch (error) {
        handleError(error);
      } finally {
        setProbing(false);
      }
    },
    [handleError, token],
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  async function handleAddApplication(event: FormEvent) {
    event.preventDefault();
    if (!company.trim() || !role.trim()) return;
    try {
      const created = await createApplication(token, {
        company: company.trim(),
        role: role.trim(),
        jd_summary: jdSummary.trim(),
      });
      setApplications((current) => [created, ...current]);
      setCompany("");
      setRole("");
      setJdSummary("");
    } catch (error) {
      handleError(error);
    }
  }

  async function handleStageChange(applicationId: string, stage: string) {
    try {
      const updated = await updateApplicationStage(token, applicationId, stage);
      setApplications((current) =>
        current.map((item) => (item.application_id === applicationId ? updated : item)),
      );
    } catch (error) {
      handleError(error);
    }
  }

  async function handleDeleteApp(applicationId: string) {
    try {
      await deleteApplication(token, applicationId);
      setApplications((current) =>
        current.filter((item) => item.application_id !== applicationId),
      );
    } catch (error) {
      handleError(error);
    }
  }

  return (
    <main className="admin-workspace">
      <aside className="admin-sidebar">
        <div className="brand-lockup brand-lockup--light">
          <span className="brand-mark"><DeviceIcon /></span><span>OfferPilot</span>
        </div>
        <div className="admin-identity">
          <span className="user-avatar">{user.display_name.slice(0, 1)}</span>
          <div><strong>{user.display_name}</strong><small>{user.target_role}</small></div>
        </div>
        <nav className="admin-navigation">
          <button type="button" onClick={onBack}><ArrowLeftIcon /> 返回编排工作台</button>
          <button type="button" className="admin-navigation--active"><SparklesIcon /> MCP / Skills / 投递</button>
        </nav>
        <div className="admin-security-note">
          <ShieldIcon />
          <div><strong>双向 MCP 架构</strong><span>自研 Career-Context Server 可直接接入 Cursor / Claude Desktop</span></div>
        </div>
        <button type="button" className="admin-logout" onClick={onLogout}><LogoutIcon /> 退出登录</button>
      </aside>

      <section className="admin-content">
        <header className="admin-header">
          <div>
            <span>MCP & PROGRESSIVE SKILLS</span>
            <h1>MCP 生态、渐进式技能与投递看板</h1>
            <p>实时探测 MCP Server 工具发现状态、查看 L1→L3 Skill 权限边界与求职投递进度</p>
          </div>
          <button
            type="button"
            className="primary-button"
            disabled={probing}
            onClick={() => void loadAll(true)}
          >
            <RefreshIcon /> {probing ? "正在探测 MCP…" : "实时探测 MCP Tools"}
          </button>
        </header>

        {notice && <div className="admin-notice admin-notice--success">{notice}</div>}

        <section className="knowledge-panel">
          <h2>MCP Servers（双向协议接入）</h2>
          <div className="op-grid">
            {mcpServers.map((server) => (
              <article key={server.name} className="op-info-card">
                <div className="op-info-card-head">
                  <strong>{server.name}</strong>
                  <span className={`op-pill ${server.healthy ? "op-pill--ok" : "op-pill--err"}`}>
                    {server.transport} · {server.healthy ? "就绪" : "降级"}
                  </span>
                </div>
                <p>{server.description}</p>
                <small>命名空间：`{server.namespace}__*` {server.last_latency_ms != null ? `· ${server.last_latency_ms}ms` : ""}</small>
                {server.tools.length > 0 && (
                  <div className="op-tag-row">
                    {server.tools.map((tool) => (
                      <code key={tool}>{tool}</code>
                    ))}
                  </div>
                )}
              </article>
            ))}
          </div>
        </section>

        <section className="knowledge-panel">
          <h2>Progressive Skills（L1 目录 → L2 按需 SOP → L3 量表）</h2>
          <div className="op-grid">
            {skills.map((skill) => (
              <article key={skill.skill_id} className="op-info-card">
                <div className="op-info-card-head">
                  <strong>{skill.name}</strong>
                  <span className={`op-pill ${skill.risk_level === "write" ? "op-pill--warn" : "op-pill--ok"}`}>
                    {skill.risk_level === "write" ? "写操作（HITL审批）" : "只读"}
                  </span>
                </div>
                <p>{skill.description}</p>
                <small>ID：`{skill.skill_id}` · 依赖 MCP：{skill.required_mcp.join(", ")}</small>
                <div className="op-tag-row">
                  {skill.allowed_tools.map((tool) => (
                    <code key={tool}>{tool}</code>
                  ))}
                </div>
              </article>
            ))}
          </div>
        </section>

        <section className="knowledge-panel">
          <h2>求职投递看板</h2>
          <form className="op-app-form" onSubmit={(event) => void handleAddApplication(event)}>
            <input
              placeholder="公司（如：字节跳动）"
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              required
            />
            <input
              placeholder="岗位（如：AI 应用开发工程师）"
              value={role}
              onChange={(e) => setRole(e.target.value)}
              required
            />
            <input
              placeholder="JD 核心关键词摘要（可选）"
              value={jdSummary}
              onChange={(e) => setJdSummary(e.target.value)}
            />
            <button type="submit" className="primary-button">新增投递</button>
          </form>

          <div className="memory-list">
            {applications.map((item) => (
              <article key={item.application_id} className="memory-card">
                <div className="memory-card-meta">
                  <strong>{item.company} · {item.role}</strong>
                  <select
                    value={item.stage}
                    onChange={(e) => void handleStageChange(item.application_id, e.target.value)}
                  >
                    {STAGES.map((stage) => (
                      <option key={stage.value} value={stage.value}>{stage.label}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="op-inline-btn op-inline-btn--danger"
                    onClick={() => void handleDeleteApp(item.application_id)}
                  >
                    <TrashIcon /> 删除
                  </button>
                </div>
                {item.jd_summary && <p className="memory-card-content">{item.jd_summary}</p>}
              </article>
            ))}
          </div>
        </section>
      </section>
    </main>
  );
}
