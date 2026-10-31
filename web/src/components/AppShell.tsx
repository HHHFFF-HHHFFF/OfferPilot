import { useState, type FormEvent, type ReactNode } from "react";

import type { ConversationSummary, CurrentUser, JobProject } from "../types";
import {
  BriefcaseIcon,
  ChatIcon,
  ChevronIcon,
  DatabaseIcon,
  DeviceIcon,
  EditIcon,
  FolderIcon,
  LogoutIcon,
  MemoryIcon,
  MenuIcon,
  PlugIcon,
  PlusIcon,
  TrashIcon,
} from "./Icons";

export type Page = "chat" | "applications" | "memory" | "knowledge" | "mcp" | "settings";

const NAV_ITEMS: Array<{ page: Page; label: string; icon: ReactNode; adminOnly?: boolean }> = [
  { page: "chat", label: "求职工作台", icon: <ChatIcon /> },
  { page: "applications", label: "投递看板", icon: <BriefcaseIcon /> },
  { page: "memory", label: "记忆与复训", icon: <MemoryIcon /> },
  { page: "knowledge", label: "个人资料库", icon: <DatabaseIcon />, adminOnly: true },
  { page: "mcp", label: "MCP 与 Skills", icon: <PlugIcon /> },
];

function plainPreview(text: string): string {
  return text.replace(/[#*`>|_-]+/g, " ").replace(/\s+/g, " ").trim();
}

type AppShellProps = {
  user: CurrentUser;
  page: Page;
  chatStreaming?: boolean;
  projects: JobProject[];
  activeProjectId: string;
  conversations: ConversationSummary[];
  activeConversationId: string;
  onNavigate: (page: Page) => void;
  onNewChat: (projectId?: string | null) => void;
  onSelectProject: (projectId: string) => void;
  onCreateProject: (name: string) => Promise<void>;
  onRenameProject: (projectId: string, name: string) => Promise<void>;
  onDeleteProject: (projectId: string) => void;
  onSelectConversation: (conversationId: string) => void;
  onRenameConversation: (conversationId: string, title: string) => Promise<void>;
  onDeleteConversation: (conversationId: string) => void;
  onLogout: () => void;
  children: ReactNode;
};

export function AppShell({
  user,
  page,
  chatStreaming = false,
  projects,
  activeProjectId,
  conversations,
  activeConversationId,
  onNavigate,
  onNewChat,
  onSelectProject,
  onCreateProject,
  onRenameProject,
  onDeleteProject,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onLogout,
  children,
}: AppShellProps) {
  const [navOpen, setNavOpen] = useState(false);
  const [collapsedProjects, setCollapsedProjects] = useState<Record<string, boolean>>({});
  const [creatingProject, setCreatingProject] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [editingTarget, setEditingTarget] = useState<{
    kind: "project" | "conversation";
    id: string;
    value: string;
  } | null>(null);

  function run(action: () => void) {
    action();
    setNavOpen(false);
  }

  function toggleCollapse(projectId: string) {
    setCollapsedProjects((current) => ({ ...current, [projectId]: !current[projectId] }));
  }

  async function submitNewProject(event: FormEvent) {
    event.preventDefault();
    const trimmed = newProjectName.trim();
    if (!trimmed) return;
    await onCreateProject(trimmed);
    setNewProjectName("");
    setCreatingProject(false);
  }

  async function submitInlineRename(event: FormEvent) {
    event.preventDefault();
    if (!editingTarget) return;
    const trimmed = editingTarget.value.trim();
    if (!trimmed) {
      setEditingTarget(null);
      return;
    }
    if (editingTarget.kind === "project") {
      await onRenameProject(editingTarget.id, trimmed);
    } else {
      await onRenameConversation(editingTarget.id, trimmed);
    }
    setEditingTarget(null);
  }

  const ungroupedConversations = conversations.filter((item) => !item.project_id);

  function renderThreadRow(item: ConversationSummary, nested = false) {
    const isEditing = editingTarget?.kind === "conversation" && editingTarget.id === item.conversation_id;
    return (
      <div
        key={item.conversation_id}
        className={`thread ${nested ? "thread--nested" : ""} ${
          item.conversation_id === activeConversationId ? "thread--active" : ""
        }`}
      >
        {isEditing ? (
          <form className="inline-rename-form" onSubmit={(e) => void submitInlineRename(e)}>
            <input
              className="inline-rename-input"
              value={editingTarget.value}
              autoFocus
              maxLength={80}
              onChange={(e) => setEditingTarget({ ...editingTarget, value: e.target.value })}
              onBlur={() => setEditingTarget(null)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setEditingTarget(null);
              }}
            />
          </form>
        ) : (
          <>
            <button
              type="button"
              className="thread__main"
              onClick={() => run(() => onSelectConversation(item.conversation_id))}
              onDoubleClick={() =>
                setEditingTarget({ kind: "conversation", id: item.conversation_id, value: item.title })
              }
              title={item.title}
            >
              <span className="thread__title">{item.title}</span>
              <span className="thread__meta">{plainPreview(item.preview) || "暂无回复"}</span>
            </button>
            <div className="thread__actions">
              <button
                type="button"
                className="btn btn--ghost btn--icon btn--xs thread__action"
                aria-label="重命名会话"
                title="重命名会话"
                onClick={(e) => {
                  e.stopPropagation();
                  setEditingTarget({ kind: "conversation", id: item.conversation_id, value: item.title });
                }}
              >
                <EditIcon />
              </button>
              <button
                type="button"
                className="btn btn--ghost btn--icon btn--xs thread__action thread__delete"
                aria-label="删除会话"
                title="删除会话"
                onClick={(e) => {
                  e.stopPropagation();
                  onDeleteConversation(item.conversation_id);
                }}
              >
                <TrashIcon />
              </button>
            </div>
          </>
        )}
      </div>
    );
  }

  return (
    <div className={`app ${navOpen ? "app--nav-open" : ""}`}>
      <aside className="sidebar">
        <div className="sidebar__brand">
          <span className="brand-mark"><DeviceIcon /></span>
          <span>OfferPilot</span>
        </div>

        <button
          type="button"
          className="btn btn--primary btn--block sidebar__new"
          onClick={() => run(() => onNewChat(activeProjectId || null))}
        >
          <PlusIcon /> 新建求职对话
        </button>

        <nav className="nav" aria-label="主导航">
          {NAV_ITEMS.filter((item) => !item.adminOnly || user.role === "admin").map((item) => (
            <button
              key={item.page}
              type="button"
              className={`nav__item ${page === item.page ? "nav__item--active" : ""}`}
              onClick={() => run(() => onNavigate(item.page))}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.page === "chat" && chatStreaming && page !== "chat" && (
                <span className="nav__live-badge">生成中</span>
              )}
            </button>
          ))}
        </nav>

        {page === "chat" ? (
          <div className="sidebar__section">
            <div className="sidebar__label">
              <span>求职项目 ({projects.length})</span>
              <button
                type="button"
                className="sidebar__mini-btn"
                title="新建求职项目（按公司/岗位归类对话并共享项目记忆）"
                onClick={() => setCreatingProject((v) => !v)}
              >
                <PlusIcon /> 新建项目
              </button>
            </div>

            {creatingProject && (
              <form className="project-create-form" onSubmit={(e) => void submitNewProject(e)}>
                <input
                  className="inline-rename-input"
                  placeholder="例如：字节跳动 · AI 应用"
                  value={newProjectName}
                  autoFocus
                  maxLength={80}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") {
                      setCreatingProject(false);
                      setNewProjectName("");
                    }
                  }}
                />
                <button type="submit" className="btn btn--primary btn--xs">
                  创建
                </button>
              </form>
            )}

            <div className="thread-list">
              {projects.map((project) => {
                const projectConvs = conversations.filter((c) => c.project_id === project.project_id);
                const collapsed = Boolean(collapsedProjects[project.project_id]);
                const isEditingProj =
                  editingTarget?.kind === "project" && editingTarget.id === project.project_id;
                const isActiveProj = activeProjectId === project.project_id;
                return (
                  <div key={project.project_id} className="project-group">
                    <div
                      className={`project-row ${isActiveProj ? "project-row--active" : ""}`}
                    >
                      {isEditingProj ? (
                        <form
                          className="inline-rename-form"
                          onSubmit={(e) => void submitInlineRename(e)}
                        >
                          <input
                            className="inline-rename-input"
                            value={editingTarget.value}
                            autoFocus
                            maxLength={80}
                            onChange={(e) =>
                              setEditingTarget({ ...editingTarget, value: e.target.value })
                            }
                            onBlur={() => setEditingTarget(null)}
                            onKeyDown={(e) => {
                              if (e.key === "Escape") setEditingTarget(null);
                            }}
                          />
                        </form>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="project-row__toggle"
                            onClick={() => {
                              onSelectProject(project.project_id);
                              toggleCollapse(project.project_id);
                            }}
                            onDoubleClick={() =>
                              setEditingTarget({
                                kind: "project",
                                id: project.project_id,
                                value: project.name,
                              })
                            }
                            title={`${project.name}（${projectConvs.length} 个会话 · ${project.memory_count} 条共享记忆）`}
                          >
                            <ChevronIcon
                              className={`project-row__chevron ${collapsed ? "is-collapsed" : ""}`}
                            />
                            <FolderIcon className="project-row__folder" />
                            <span className="project-row__name">{project.name}</span>
                            {project.memory_count > 0 && (
                              <span className="project-row__mem" title="已演进的跨会话共享记忆数">
                                {project.memory_count}忆
                              </span>
                            )}
                          </button>
                          <div className="project-row__actions">
                            <button
                              type="button"
                              className="btn btn--ghost btn--icon btn--xs"
                              title="在此项目下新建对话"
                              onClick={(e) => {
                                e.stopPropagation();
                                setCollapsedProjects((cur) => ({
                                  ...cur,
                                  [project.project_id]: false,
                                }));
                                run(() => onNewChat(project.project_id));
                              }}
                            >
                              <PlusIcon />
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--icon btn--xs"
                              title="重命名项目"
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingTarget({
                                  kind: "project",
                                  id: project.project_id,
                                  value: project.name,
                                });
                              }}
                            >
                              <EditIcon />
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--icon btn--xs thread__delete"
                              title="删除项目（会话将保留到未归类）"
                              onClick={(e) => {
                                e.stopPropagation();
                                onDeleteProject(project.project_id);
                              }}
                            >
                              <TrashIcon />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                    {!collapsed && (
                      <div className="project-group__children">
                        {projectConvs.length === 0 ? (
                          <button
                            type="button"
                            className="project-empty-btn"
                            onClick={() => run(() => onNewChat(project.project_id))}
                          >
                            + 在此项目新建首条对话
                          </button>
                        ) : (
                          projectConvs.map((conv) => renderThreadRow(conv, true))
                        )}
                      </div>
                    )}
                  </div>
                );
              })}

              <div className="sidebar__sublabel">
                <span>未归类对话</span>
                <span>{ungroupedConversations.length}</span>
              </div>
              {ungroupedConversations.length === 0 ? (
                <p className="thread-empty">
                  {projects.length > 0
                    ? "所有对话都已归类到求职项目中。"
                    : "还没有会话。可先新建求职项目，或直接发起对话。"}
                </p>
              ) : (
                ungroupedConversations.map((conv) => renderThreadRow(conv, false))
              )}
            </div>
          </div>
        ) : (
          <div className="sidebar__spacer" />
        )}

        <div className="sidebar__footer">
          <button
            type="button"
            className={`sidebar__profile-btn ${page === "settings" ? "sidebar__profile-btn--active" : ""}`}
            onClick={() => run(() => onNavigate("settings"))}
            title="个人信息与工作台设置"
          >
            <span className="avatar">{user.display_name.slice(0, 1)}</span>
            <div className="sidebar__user">
              <strong>{user.display_name}</strong>
              <small>{user.target_role || user.user_id} · 设置</small>
            </div>
          </button>
          <button
            type="button"
            className="btn btn--ghost btn--icon"
            aria-label="退出登录"
            title="退出登录"
            onClick={onLogout}
          >
            <LogoutIcon />
          </button>
        </div>
      </aside>

      <button type="button" className="scrim" aria-label="关闭导航" onClick={() => setNavOpen(false)} />

      <div className="main">
        <div className="topbar">
          <button
            type="button"
            className="btn btn--ghost btn--icon"
            aria-label="打开导航"
            onClick={() => setNavOpen(true)}
          >
            <MenuIcon />
          </button>
          <span className="topbar__title">OfferPilot</span>
        </div>
        {children}
      </div>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page__header">
      <div>
        <h1 className="page__title">{title}</h1>
        <p className="page__desc">{description}</p>
      </div>
      {actions && <div className="page__actions">{actions}</div>}
    </header>
  );
}

export function Notice({
  type,
  text,
}: {
  type: "success" | "error" | "info";
  text: string;
}) {
  return (
    <div className={`notice notice--${type}`} role={type === "error" ? "alert" : "status"}>
      {text}
    </div>
  );
}
