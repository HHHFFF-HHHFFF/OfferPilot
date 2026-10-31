import { useCallback, useEffect, useState } from "react";

import { AppShell, type Page } from "./components/AppShell";
import { ApplicationsBoard } from "./components/ApplicationsBoard";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { KnowledgeBaseWorkspace } from "./components/KnowledgeBaseWorkspace";
import { LoginScreen } from "./components/LoginScreen";
import { McpSkillsWorkspace } from "./components/McpSkillsWorkspace";
import { MemoryWorkspace } from "./components/MemoryWorkspace";
import { SettingsWorkspace } from "./components/SettingsWorkspace";
import {
  ApiError,
  createProject,
  deleteConversation,
  deleteProject,
  getCurrentUser,
  listConversations,
  listProjects,
  login,
  updateConversation,
  updateProject,
} from "./lib/api";
import type { ConversationSummary, CurrentUser, JobProject } from "./types";

const TOKEN_KEY = "offerpilot_access_token";

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) || "");
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [booting, setBooting] = useState(Boolean(token));
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginError, setLoginError] = useState("");
  const [page, setPage] = useState<Page>("chat");
  const [projects, setProjects] = useState<JobProject[]>([]);
  const [activeProjectId, setActiveProjectId] = useState("");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [chatSession, setChatSession] = useState(0);
  const [chatStreaming, setChatStreaming] = useState(false);
  const [prefillPrompt, setPrefillPrompt] = useState<{ id: number; text: string } | null>(null);

  const logout = useCallback(() => {
    sessionStorage.removeItem(TOKEN_KEY);
    setToken("");
    setUser(null);
    setBooting(false);
    setPage("chat");
    setProjects([]);
    setActiveProjectId("");
    setConversations([]);
    setActiveConversationId("");
  }, []);

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) logout();
    },
    [logout],
  );

  const refreshSidebarData = useCallback(async () => {
    if (!token) return;
    try {
      const [convList, projList] = await Promise.all([
        listConversations(token),
        listProjects(token),
      ]);
      setConversations(convList);
      setProjects(projList);
    } catch (error) {
      handleError(error);
    }
  }, [handleError, token]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    getCurrentUser(token)
      .then((profile) => {
        if (active) setUser(profile);
      })
      .catch(() => {
        if (active) logout();
      })
      .finally(() => {
        if (active) setBooting(false);
      });
    return () => {
      active = false;
    };
  }, [logout, token]);

  useEffect(() => {
    if (user) void refreshSidebarData();
  }, [refreshSidebarData, user]);

  async function handleLogin(userId: string, password: string) {
    setLoginLoading(true);
    setLoginError("");
    try {
      const result = await login(userId, password);
      const profile = await getCurrentUser(result.access_token);
      sessionStorage.setItem(TOKEN_KEY, result.access_token);
      setToken(result.access_token);
      setUser(profile);
    } catch (error) {
      setLoginError(
        error instanceof ApiError ? error.message : "无法连接服务，请确认后端已经启动。",
      );
    } finally {
      setLoginLoading(false);
    }
  }

  function startNewChat(projectId?: string | null) {
    if (chatStreaming && !window.confirm("当前任务仍在生成中，新建对话会中断当前界面显示，是否继续？")) {
      setPage("chat");
      return;
    }
    if (projectId !== undefined) {
      setActiveProjectId(projectId || "");
    }
    setActiveConversationId("");
    setPrefillPrompt(null);
    setChatSession((value) => value + 1);
    setPage("chat");
  }

  async function launchQuickAction(
    prompt: string,
    projectMeta?: { name: string; company: string; role: string; jd_summary: string },
  ) {
    if (chatStreaming && !window.confirm("当前工作台有任务正在生成，是否新建对话并填入该快捷模板？")) {
      setPage("chat");
      return;
    }
    let targetProjectId = activeProjectId;
    if (projectMeta) {
      const existing = projects.find(
        (p) =>
          p.name === projectMeta.name ||
          (projectMeta.company &&
            p.company === projectMeta.company &&
            p.role === projectMeta.role),
      );
      if (existing) {
        targetProjectId = existing.project_id;
      } else {
        try {
          const created = await createProject(token, projectMeta);
          setProjects((current) => [created, ...current]);
          targetProjectId = created.project_id;
        } catch (error) {
          handleError(error);
        }
      }
    }
    setActiveProjectId(targetProjectId);
    setActiveConversationId("");
    setChatSession((value) => value + 1);
    setPrefillPrompt({ id: Date.now(), text: prompt });
    setPage("chat");
  }

  async function handleCreateProject(name: string) {
    try {
      const created = await createProject(token, { name });
      setProjects((current) => [created, ...current]);
      setActiveProjectId(created.project_id);
      if (!chatStreaming) {
        setActiveConversationId("");
        setChatSession((value) => value + 1);
      }
    } catch (error) {
      handleError(error);
    }
  }

  async function handleRenameProject(projectId: string, name: string) {
    try {
      const updated = await updateProject(token, projectId, { name });
      setProjects((current) =>
        current.map((item) => (item.project_id === projectId ? updated : item)),
      );
    } catch (error) {
      handleError(error);
    }
  }

  async function handleDeleteProject(projectId: string) {
    if (!window.confirm("确认删除该求职项目吗？项目下的对话会安全保留到「未归类对话」，项目专属记忆将被清空。")) {
      return;
    }
    try {
      await deleteProject(token, projectId);
      if (activeProjectId === projectId) setActiveProjectId("");
      await refreshSidebarData();
    } catch (error) {
      handleError(error);
    }
  }

  async function handleRenameConversation(conversationId: string, title: string) {
    try {
      const updated = await updateConversation(token, conversationId, { title });
      setConversations((current) =>
        current.map((item) => (item.conversation_id === conversationId ? updated : item)),
      );
    } catch (error) {
      handleError(error);
    }
  }

  async function handleAssignConversationProject(
    conversationId: string,
    projectId: string | null,
  ) {
    try {
      const updated = await updateConversation(token, conversationId, {
        project_id: projectId,
        update_project: true,
      });
      setConversations((current) =>
        current.map((item) => (item.conversation_id === conversationId ? updated : item)),
      );
      setActiveProjectId(projectId || "");
      await refreshSidebarData();
    } catch (error) {
      handleError(error);
    }
  }

  async function removeConversation(conversationId: string) {
    if (!window.confirm("确认删除这条会话吗？")) return;
    try {
      await deleteConversation(token, conversationId);
      await refreshSidebarData();
      if (conversationId === activeConversationId) startNewChat(activeProjectId || null);
    } catch (error) {
      handleError(error);
    }
  }

  if (booting) {
    return (
      <main className="boot">
        <span className="spinner" />
        <p>正在恢复会话…</p>
      </main>
    );
  }

  if (!token || !user) {
    return <LoginScreen loading={loginLoading} error={loginError} onLogin={handleLogin} />;
  }

  const activeConversation = conversations.find(
    (item) => item.conversation_id === activeConversationId,
  );
  const effectiveProjectId = activeConversation
    ? activeConversation.project_id || ""
    : activeProjectId;
  const activeProject = projects.find((item) => item.project_id === effectiveProjectId) || null;

  return (
    <AppShell
      user={user}
      page={page}
      chatStreaming={chatStreaming}
      projects={projects}
      activeProjectId={effectiveProjectId}
      conversations={conversations}
      activeConversationId={activeConversationId}
      onNavigate={setPage}
      onNewChat={startNewChat}
      onSelectProject={(projectId) => {
        setActiveProjectId(projectId);
        setPage("chat");
      }}
      onCreateProject={handleCreateProject}
      onRenameProject={handleRenameProject}
      onDeleteProject={(projectId) => void handleDeleteProject(projectId)}
      onSelectConversation={(conversationId) => {
        if (
          chatStreaming &&
          conversationId !== activeConversationId &&
          !window.confirm("当前任务仍在生成中，切换会话会中断当前界面实时显示，是否继续？")
        ) {
          setPage("chat");
          return;
        }
        const selected = conversations.find((c) => c.conversation_id === conversationId);
        setActiveConversationId(conversationId);
        setActiveProjectId(selected?.project_id || "");
        setPage("chat");
      }}
      onRenameConversation={handleRenameConversation}
      onDeleteConversation={(conversationId) => void removeConversation(conversationId)}
      onLogout={logout}
    >
      {/* 保持 ChatWorkspace 常驻挂载，切换投递看板/记忆/资料库等页面时绝不中断正在进行的流式生成 */}
      <div className="chat-host" hidden={page !== "chat"}>
        <ChatWorkspace
          key={chatSession}
          token={token}
          user={user}
          projects={projects}
          activeProject={activeProject}
          activeProjectId={effectiveProjectId}
          conversationId={activeConversationId}
          conversationTitle={activeConversation?.title || ""}
          focusNonce={chatSession}
          prefillPrompt={prefillPrompt}
          onStreamingChange={setChatStreaming}
          onConversationCreated={(conversation) => {
            setActiveConversationId(conversation.conversation_id);
            setConversations((current) => [conversation, ...current]);
          }}
          onRenameConversation={handleRenameConversation}
          onChangeConversationProject={(projectId) => {
            if (activeConversationId) {
              void handleAssignConversationProject(activeConversationId, projectId);
            } else {
              setActiveProjectId(projectId || "");
            }
          }}
          onActivity={() => void refreshSidebarData()}
          onUnauthorized={logout}
        />
      </div>
      {page === "applications" && (
        <ApplicationsBoard
          token={token}
          onUnauthorized={logout}
          onQuickAction={(prompt, meta) => void launchQuickAction(prompt, meta)}
        />
      )}
      {page === "memory" && <MemoryWorkspace token={token} onUnauthorized={logout} />}
      {page === "knowledge" && user.role === "admin" && (
        <KnowledgeBaseWorkspace token={token} onUnauthorized={logout} />
      )}
      {page === "mcp" && <McpSkillsWorkspace token={token} onUnauthorized={logout} />}
      {page === "settings" && (
        <SettingsWorkspace
          token={token}
          user={user}
          onProfileUpdated={setUser}
          onUnauthorized={logout}
        />
      )}
    </AppShell>
  );
}
