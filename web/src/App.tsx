import { useCallback, useEffect, useState } from "react";

import { AppShell, type Page } from "./components/AppShell";
import { ApplicationsBoard } from "./components/ApplicationsBoard";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { KnowledgeBaseWorkspace } from "./components/KnowledgeBaseWorkspace";
import { LoginScreen } from "./components/LoginScreen";
import { McpSkillsWorkspace } from "./components/McpSkillsWorkspace";
import { MemoryWorkspace } from "./components/MemoryWorkspace";
import { SettingsWorkspace } from "./components/SettingsWorkspace";
import { ApiError, deleteConversation, getCurrentUser, listConversations, login } from "./lib/api";
import type { ConversationSummary, CurrentUser } from "./types";

const TOKEN_KEY = "offerpilot_access_token";

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) || "");
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [booting, setBooting] = useState(Boolean(token));
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginError, setLoginError] = useState("");
  const [page, setPage] = useState<Page>("chat");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [chatSession, setChatSession] = useState(0);

  const logout = useCallback(() => {
    sessionStorage.removeItem(TOKEN_KEY);
    setToken("");
    setUser(null);
    setBooting(false);
    setPage("chat");
    setConversations([]);
    setActiveConversationId("");
  }, []);

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) logout();
    },
    [logout],
  );

  const refreshConversations = useCallback(async () => {
    if (!token) return;
    try {
      setConversations(await listConversations(token));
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
    if (user) void refreshConversations();
  }, [refreshConversations, user]);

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

  function startNewChat() {
    setActiveConversationId("");
    setChatSession((value) => value + 1);
    setPage("chat");
  }

  async function removeConversation(conversationId: string) {
    if (!window.confirm("确认删除这条会话吗？")) return;
    try {
      await deleteConversation(token, conversationId);
      await refreshConversations();
      if (conversationId === activeConversationId) startNewChat();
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

  const activeTitle =
    conversations.find((item) => item.conversation_id === activeConversationId)?.title || "";

  return (
    <AppShell
      user={user}
      page={page}
      conversations={conversations}
      activeConversationId={activeConversationId}
      onNavigate={setPage}
      onNewChat={startNewChat}
      onSelectConversation={(conversationId) => {
        setActiveConversationId(conversationId);
        setPage("chat");
      }}
      onDeleteConversation={(conversationId) => void removeConversation(conversationId)}
      onLogout={logout}
    >
      {page === "chat" && (
        <ChatWorkspace
          key={chatSession}
          token={token}
          user={user}
          conversationId={activeConversationId}
          conversationTitle={activeTitle}
          focusNonce={chatSession}
          onConversationCreated={(conversation) => {
            setActiveConversationId(conversation.conversation_id);
            setConversations((current) => [conversation, ...current]);
          }}
          onActivity={() => void refreshConversations()}
          onUnauthorized={logout}
        />
      )}
      {page === "applications" && <ApplicationsBoard token={token} onUnauthorized={logout} />}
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
