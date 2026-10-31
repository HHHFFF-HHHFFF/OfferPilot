import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  ApiError,
  createApplication,
  deleteApplication,
  listApplications,
  updateApplicationStage,
} from "../lib/api";
import type { JobApplication } from "../types";
import { Notice, PageHeader } from "./AppShell";
import { BriefcaseIcon, PlusIcon, TrashIcon } from "./Icons";

type ApplicationsBoardProps = {
  token: string;
  onUnauthorized: () => void;
  onQuickAction: (
    prompt: string,
    projectMeta?: { name: string; company: string; role: string; jd_summary: string },
  ) => void;
};

const STAGES = [
  { value: "preparing", label: "准备中", tone: "neutral" },
  { value: "applied", label: "已投递", tone: "accent" },
  { value: "interview_1", label: "一面中", tone: "warn" },
  { value: "interview_2", label: "二面 / 终面", tone: "warn" },
  { value: "offer", label: "已拿 Offer", tone: "ok" },
] as const;

export function ApplicationsBoard({
  token,
  onUnauthorized,
  onQuickAction,
}: ApplicationsBoardProps) {
  const [applications, setApplications] = useState<JobApplication[]>([]);
  const [loading, setLoading] = useState(true);
  const [stageFilter, setStageFilter] = useState("all");
  const [showForm, setShowForm] = useState(false);
  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  const [jdSummary, setJdSummary] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setNotice({
        type: "error",
        text: error instanceof Error ? error.message : "操作失败，请稍后重试。",
      });
    },
    [onUnauthorized],
  );

  const loadApplications = useCallback(async () => {
    try {
      setApplications(await listApplications(token));
    } catch (error) {
      handleError(error);
    } finally {
      setLoading(false);
    }
  }, [handleError, token]);

  useEffect(() => {
    void loadApplications();
  }, [loadApplications]);

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    if (!company.trim() || !role.trim()) return;
    setSubmitting(true);
    setNotice(null);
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
      setShowForm(false);
      setNotice({ type: "success", text: `已添加 ${created.company} · ${created.role}` });
    } catch (error) {
      handleError(error);
    } finally {
      setSubmitting(false);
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

  async function handleDelete(item: JobApplication) {
    if (!window.confirm(`确认删除「${item.company} · ${item.role}」这条投递记录吗？`)) return;
    try {
      await deleteApplication(token, item.application_id);
      setApplications((current) =>
        current.filter((entry) => entry.application_id !== item.application_id),
      );
      setNotice({ type: "success", text: "投递记录已删除。" });
    } catch (error) {
      handleError(error);
    }
  }

  const visible = useMemo(
    () =>
      stageFilter === "all"
        ? applications
        : applications.filter((item) => item.stage === stageFilter),
    [applications, stageFilter],
  );

  const interviewingCount = applications.filter(
    (item) => item.stage === "interview_1" || item.stage === "interview_2",
  ).length;
  const offerCount = applications.filter((item) => item.stage === "offer").length;

  return (
    <div className="page">
      <PageHeader
        title="投递看板"
        description="集中追踪目标公司、岗位要点与面试阶段，同时供 OfferPilot Agent 通过 MCP 实时检索。"
        actions={
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => setShowForm((v) => !v)}
          >
            <PlusIcon /> {showForm ? "收起表单" : "新增投递"}
          </button>
        }
      />

      {notice && <Notice type={notice.type} text={notice.text} />}

      <div className="stat-grid stat-grid--3">
        <div className="stat-card">
          <span className="stat-card__label">全部投递</span>
          <strong className="stat-card__value">{applications.length}</strong>
          <span className="stat-card__hint">已纳入追踪的岗位</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">面试推进中</span>
          <strong className="stat-card__value">{interviewingCount}</strong>
          <span className="stat-card__hint">一面 / 二面 / 终面</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">已获 Offer</span>
          <strong className="stat-card__value">{offerCount}</strong>
          <span className="stat-card__hint">待对比与决策</span>
        </div>
      </div>

      {showForm && (
        <section className="surface form-card">
          <div className="section-head">
            <div>
              <h2>新增目标投递</h2>
              <p>保存后可在工作台直接围绕该公司 JD 生成简历优化与面试准备。</p>
            </div>
          </div>
          <form className="form-grid" onSubmit={(e) => void handleCreate(e)}>
            <div className="field">
              <label htmlFor="app-company">公司名称</label>
              <input
                id="app-company"
                className="input"
                placeholder="例如：字节跳动"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="app-role">目标岗位</label>
              <input
                id="app-role"
                className="input"
                placeholder="例如：AI 应用开发工程师"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                required
              />
            </div>
            <div className="field field--full">
              <label htmlFor="app-summary">JD 核心要求摘要（可选）</label>
              <input
                id="app-summary"
                className="input"
                placeholder="例如：负责 Agent 状态机编排、MCP 工具链集成、混合 RAG 与评测"
                value={jdSummary}
                onChange={(e) => setJdSummary(e.target.value)}
              />
            </div>
            <div className="form-actions">
              <button type="submit" className="btn btn--primary" disabled={submitting}>
                {submitting ? "保存中…" : "确认添加"}
              </button>
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => setShowForm(false)}
              >
                取消
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>投递列表</h2>
            <p>按阶段快速筛选，随时更新面试进度。</p>
          </div>
          <div className="segmented">
            <button
              type="button"
              className={stageFilter === "all" ? "is-active" : ""}
              onClick={() => setStageFilter("all")}
            >
              全部 ({applications.length})
            </button>
            {STAGES.map((stage) => (
              <button
                key={stage.value}
                type="button"
                className={stageFilter === stage.value ? "is-active" : ""}
                onClick={() => setStageFilter(stage.value)}
              >
                {stage.label}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="empty-box">正在加载投递记录…</div>
        ) : !visible.length ? (
          <div className="empty-box">
            <BriefcaseIcon />
            <strong>当前筛选下暂无投递记录</strong>
            <p>点击右上角「新增投递」录入你的目标公司与岗位。</p>
          </div>
        ) : (
          <div className="card-stack">
            {visible.map((item) => (
              <article key={item.application_id} className="item-card">
                <div className="item-card__head">
                  <div className="item-card__title-group">
                    <h3>{item.company}</h3>
                    <span className="item-card__sub">{item.role}</span>
                  </div>
                  <div className="item-card__controls">
                    <select
                      className="select"
                      aria-label="更新投递阶段"
                      value={item.stage}
                      onChange={(e) => void handleStageChange(item.application_id, e.target.value)}
                    >
                      {STAGES.map((stage) => (
                        <option key={stage.value} value={stage.value}>
                          {stage.label}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn btn--ghost btn--danger btn--sm"
                      onClick={() => void handleDelete(item)}
                    >
                      <TrashIcon /> 删除
                    </button>
                  </div>
                </div>
                {item.jd_summary && <p className="item-card__desc">{item.jd_summary}</p>}
                <div className="item-card__quick-actions">
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    onClick={() =>
                      onQuickAction(
                        `请帮我深度诊断【${item.company} · ${item.role}】这个目标岗位 JD，对比我的简历和知识库找出匹配点与核心差距：${item.jd_summary || item.jd_url || "（请补充具体 JD 内容）"}`,
                        {
                          name: `${item.company} · ${item.role}`,
                          company: item.company,
                          role: item.role,
                          jd_summary: item.jd_summary || "",
                        },
                      )
                    }
                  >
                    诊断岗位
                  </button>
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    onClick={() =>
                      onQuickAction(
                        `请结合我本地工作区里的主简历和项目资料，针对【${item.company} · ${item.role}】改写简历并生成修改对比等待我审批：${item.jd_summary || ""}`,
                        {
                          name: `${item.company} · ${item.role}`,
                          company: item.company,
                          role: item.role,
                          jd_summary: item.jd_summary || "",
                        },
                      )
                    }
                  >
                    定向改简历
                  </button>
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    onClick={() =>
                      onQuickAction(
                        `帮我复盘【${item.company} · ${item.role}】的面试并整理薄弱点：\n轮次：\n答得不好或卡壳的问题：\n`,
                        {
                          name: `${item.company} · ${item.role}`,
                          company: item.company,
                          role: item.role,
                          jd_summary: item.jd_summary || "",
                        },
                      )
                    }
                  >
                    写面试复盘
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
