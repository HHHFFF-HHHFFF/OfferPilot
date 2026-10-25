import { useCallback, useEffect, useState } from "react";

import { ApiError, getMcpStatus, listSkills } from "../lib/api";
import type { MCPServerStatus, SkillSummary } from "../types";
import { Notice, PageHeader } from "./AppShell";
import { PlugIcon, RefreshIcon, ShieldIcon, SparklesIcon } from "./Icons";

type McpSkillsWorkspaceProps = {
  token: string;
  onUnauthorized: () => void;
};

export function McpSkillsWorkspace({ token, onUnauthorized }: McpSkillsWorkspaceProps) {
  const [mcpServers, setMcpServers] = useState<MCPServerStatus[]>([]);
  const [skills, setSkills] = useState<SkillSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [probing, setProbing] = useState(false);
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const loadAll = useCallback(
    async (probeMcp = false) => {
      if (probeMcp) setProbing(true);
      setNotice(null);
      try {
        const [mcpData, skillsData] = await Promise.all([
          getMcpStatus(token, probeMcp),
          listSkills(token),
        ]);
        setMcpServers(mcpData);
        setSkills(skillsData);
        if (probeMcp) {
          const totalTools = mcpData.reduce((sum, s) => sum + s.tools.length, 0);
          setNotice({
            type: "success",
            text: `检测完成：${mcpData.length} 个工具服务在线，共加载 ${totalTools} 个可用工具。`,
          });
        }
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setNotice({
          type: "error",
          text: error instanceof Error ? error.message : "加载 MCP 与 Skills 状态失败。",
        });
      } finally {
        setLoading(false);
        setProbing(false);
      }
    },
    [onUnauthorized, token],
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  const healthyCount = mcpServers.filter((s) => s.healthy).length;
  const discoveredToolCount = mcpServers.reduce((sum, s) => sum + s.tools.length, 0);

  return (
    <div className="page">
      <PageHeader
        title="MCP 与技能扩展"
        description="管理已接入的工具服务与按需加载的求职技能，随时查看连接状态与权限范围。"
        actions={
          <button
            type="button"
            className="btn btn--primary"
            disabled={probing}
            onClick={() => void loadAll(true)}
          >
            <RefreshIcon />
            <span>{probing ? "正在检测…" : "检测工具连接"}</span>
          </button>
        }
      />

      {notice && <Notice type={notice.type} text={notice.text} />}

      <div className="stat-grid stat-grid--3">
        <div className="stat-card">
          <span className="stat-card__label">在线服务</span>
          <strong className="stat-card__value">
            {healthyCount} / {mcpServers.length}
          </strong>
          <span className="stat-card__hint">标准 MCP 协议接入</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">已加载工具</span>
          <strong className="stat-card__value">{discoveredToolCount}</strong>
          <span className="stat-card__hint">点击右上角按钮刷新列表</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">求职技能</span>
          <strong className="stat-card__value">{skills.length}</strong>
          <span className="stat-card__hint">命中任务时按需加载</span>
        </div>
      </div>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>求职技能（Skills）</h2>
            <p>每个技能对应一套标准任务流程，触发时才按需加载，并只开放完成该任务所需的最小工具权限。</p>
          </div>
        </div>

        {loading ? (
          <div className="empty-box">正在加载技能目录…</div>
        ) : (
          <div className="feature-grid">
            {skills.map((skill) => (
              <article key={skill.skill_id} className="feature-card">
                <div className="feature-card__head">
                  <div className="feature-card__icon feature-card__icon--accent">
                    <SparklesIcon />
                  </div>
                  <div className="feature-card__titles">
                    <h3>{skill.name}</h3>
                    <span className="mono-sub">{skill.skill_id}</span>
                  </div>
                  <span
                    className={`pill ${
                      skill.risk_level === "write" ? "pill--warn" : "pill--ok"
                    }`}
                  >
                    {skill.risk_level === "write" ? "需确认写入" : "只读"}
                  </span>
                </div>

                <p className="feature-card__desc">{skill.description}</p>

                <div className="feature-card__meta">
                  <div>
                    <span className="meta-kicker">关联工具服务</span>
                    <div className="tag-list">
                      {skill.required_mcp.map((dep) => (
                        <span key={dep} className="tag tag--soft">
                          {dep}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div>
                    <span className="meta-kicker">可用工具（{skill.allowed_tools.length}）</span>
                    <div className="tag-list">
                      {skill.allowed_tools.map((tool) => (
                        <code key={tool} className="tag">
                          {tool}
                        </code>
                      ))}
                    </div>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>已接入的 MCP 工具服务</h2>
            <p>
              通过标准 MCP 协议连接本地与外部工具，自研的个人知识库与记忆服务也可直接接入 Cursor 等编辑器复用。
            </p>
          </div>
        </div>

        {loading ? (
          <div className="empty-box">正在读取 MCP 配置…</div>
        ) : (
          <div className="feature-grid">
            {mcpServers.map((server) => (
              <article key={server.name} className="feature-card">
                <div className="feature-card__head">
                  <div className="feature-card__icon">
                    <PlugIcon />
                  </div>
                  <div className="feature-card__titles">
                    <h3>{server.name}</h3>
                    <span className="mono-sub">
                      {server.namespace}__* · {server.transport}
                      {server.last_latency_ms != null ? ` · ${server.last_latency_ms}ms` : ""}
                    </span>
                  </div>
                  <span className={`pill ${server.healthy ? "pill--ok" : "pill--danger"}`}>
                    {server.healthy ? "就绪" : "降级"}
                  </span>
                </div>

                <p className="feature-card__desc">{server.description}</p>

                {server.tools.length > 0 ? (
                  <div className="feature-card__meta">
                    <div>
                      <span className="meta-kicker">已探测工具（{server.tools.length}）</span>
                      <div className="tag-list">
                        {server.tools.map((tool) => (
                          <code key={tool} className="tag">
                            {tool}
                          </code>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="feature-card__foot">
                    <ShieldIcon />
                    <span>点击右上角「检测工具连接」刷新该服务的实时工具清单</span>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
