import { useState, type ReactNode } from "react";

import type { ConversationSummary, CurrentUser } from "../types";
import {
  BriefcaseIcon,
  ChatIcon,
  DatabaseIcon,
  DeviceIcon,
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
  conversations: ConversationSummary[];
  activeConversationId: string;
  onNavigate: (page: Page) => void;
  onNewChat: () => void;
  onSelectConversation: (conversationId: string) => void;
  onDeleteConversation: (conversationId: string) => void;
  onLogout: () => void;
  children: ReactNode;
};

export function AppShell({
  user,
  page,
  conversations,
  activeConversationId,
  onNavigate,
  onNewChat,
  onSelectConversation,
  onDeleteConversation,
  onLogout,
  children,
}: AppShellProps) {
  const [navOpen, setNavOpen] = useState(false);

  function run(action: () => void) {
    action();
    setNavOpen(false);
  }

  return (
    <div className={`app ${navOpen ? "app--nav-open" : ""}`}>
      <aside className="sidebar">
        <div className="sidebar__brand">
          <span className="brand-mark"><DeviceIcon /></span>
          <span>OfferPilot</span>
        </div>

        <button type="button" className="btn btn--primary btn--block sidebar__new" onClick={() => run(onNewChat)}>
          <PlusIcon /> 新建求职任务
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
            </button>
          ))}
        </nav>

        {page === "chat" ? (
          <div className="sidebar__section">
            <div className="sidebar__label">
              <span>最近会话</span>
              <span>{conversations.length}</span>
            </div>
            <div className="thread-list">
              {!conversations.length ? (
                <p className="thread-empty">还没有会话。选择一个任务开始，记录会自动保存在这里。</p>
              ) : (
                conversations.map((item) => (
                  <div
                    key={item.conversation_id}
                    className={`thread ${item.conversation_id === activeConversationId ? "thread--active" : ""}`}
                  >
                    <button
                      type="button"
                      className="thread__main"
                      onClick={() => run(() => onSelectConversation(item.conversation_id))}
                    >
                      <span className="thread__title">{item.title}</span>
                      <span className="thread__meta">{plainPreview(item.preview) || "暂无回复"}</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn--ghost btn--icon btn--sm thread__delete"
                      aria-label="删除会话"
                      title="删除会话"
                      onClick={() => onDeleteConversation(item.conversation_id)}
                    >
                      <TrashIcon />
                    </button>
                  </div>
                ))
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

export function Notice({ type, text }: { type: "success" | "error"; text: string }) {
  return <div className={`notice notice--${type}`} role="status">{text}</div>;
}
