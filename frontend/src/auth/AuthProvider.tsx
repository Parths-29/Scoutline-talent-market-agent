import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import AuthOverlay from "../components/auth/AuthOverlay";
import HistoryDrawer from "../components/auth/HistoryDrawer";
import { AuthContext } from "./AuthContext";
import type { AuthContextValue } from "./AuthContext";
import {
  ApiError,
  getAuthHistoryBrief,
  getAuthMe,
  logOut,
  setMockPreviewUser,
} from "../lib/api";
import type { AuthMe, AuthUser } from "../lib/api";
import type { AuthPreviewScenario } from "./AuthContext";

const emptyAuth: AuthMe = {
  user: null,
  mode: "off",
  quota: { used: 0, limit: 0, resets_at: "" },
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Authentication is temporarily unavailable.";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const mockEnabled = import.meta.env.VITE_USE_MOCK === "true";
  const [auth, setAuth] = useState<AuthMe>(emptyAuth);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const [authOpen, setAuthOpen] = useState(false);
  const [authReason, setAuthReason] = useState<string>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [previewRoute, setPreviewRoute] = useState(() => window.location.hash === "#auth");
  const [previewFormMode, setPreviewFormMode] = useState<"login" | "signup">("login");
  const [previewScenario, setPreviewScenario] = useState<AuthPreviewScenario>();
  const preview = mockEnabled && previewRoute;
  const effectiveMode = preview && auth.mode === "off" ? "guest" : auth.mode;
  const effectiveQuota = useMemo(() => (
    preview && auth.mode === "off"
      ? { ...auth.quota, limit: 2 }
      : auth.quota
  ), [auth.mode, auth.quota, preview]);

  const refreshAuth = useCallback(async () => {
    try {
      const current = await getAuthMe();
      setAuth(current);
      setAuthError("");
      if (current.mode === "off") {
        setAuthOpen(false);
        setAuthReason(undefined);
        setHistoryOpen(false);
      }
      if (current.mode === "off") {
        setAuthOpen(false);
        setHistoryOpen(false);
      }
    } catch (error) {
      const routeMissing = error instanceof ApiError && [404, 405, 501].includes(error.status);
      setAuth(emptyAuth);
      setAuthOpen(false);
      setHistoryOpen(false);
      setAuthError(routeMissing ? "" : errorText(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void getAuthMe().then((current) => {
      if (!active) return;
      setAuth(current);
      setAuthError("");
    }).catch((error: unknown) => {
      if (!active) return;
      const routeMissing = error instanceof ApiError && [404, 405, 501].includes(error.status);
      setAuth(emptyAuth);
      setAuthError(routeMissing ? "" : errorText(error));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    function syncPreviewRoute() {
      const active = window.location.hash === "#auth";
      setPreviewRoute(active);
      if (!active) void refreshAuth();
    }
    window.addEventListener("hashchange", syncPreviewRoute);
    return () => window.removeEventListener("hashchange", syncPreviewRoute);
  }, [refreshAuth]);

  const openAuth = useCallback((reason?: string) => {
    if (effectiveMode === "off" && !loading) return;
    setPreviewFormMode("login");
    setPreviewScenario(undefined);
    setAuthReason(reason);
    setAuthOpen(true);
  }, [effectiveMode, loading]);

  const openAuthPreview = useCallback((scenario: AuthPreviewScenario, reason?: string) => {
    if (!preview) return;
    setPreviewFormMode(scenario === "signup" || scenario === "signup-code" ? "signup" : "login");
    setPreviewScenario(scenario);
    setAuthReason(reason ?? (scenario === "guest-limit" ? "You've used today's guest runs" : undefined));
    setAuthOpen(true);
  }, [preview]);

  const completeAuth = useCallback((user: AuthUser) => {
    setAuth((current) => ({
      ...current,
      mode: current.mode === "off" && preview ? "guest" : current.mode,
      user,
      quota: { ...current.quota, limit: user.guest ? 2 : 10 },
    }));
    setAuthOpen(false);
    setAuthReason(undefined);
    setAuthError("");
    if (!preview) void refreshAuth();
  }, [preview, refreshAuth]);

  const previewSignIn = useCallback(async () => {
    if (!preview) return;
    const user = await setMockPreviewUser();
    setAuth((current) => ({
      ...current,
      mode: current.mode === "off" ? "guest" : current.mode,
      user,
      quota: { ...current.quota, limit: 10 },
    }));
    setAuthOpen(false);
    setAuthReason(undefined);
  }, [preview]);

  const previewOpenHistory = useCallback(async () => {
    if (!preview) return;
    await previewSignIn();
    setHistoryOpen(true);
  }, [preview, previewSignIn]);

  const signOut = useCallback(async () => {
    try {
      await logOut();
      setAuth((current) => ({ ...current, user: null }));
      setHistoryOpen(false);
      await refreshAuth();
    } catch (error) {
      setAuthError(errorText(error));
    }
  }, [refreshAuth]);

  const openHistory = useCallback(() => {
    if (effectiveMode !== "off" && auth.user && !auth.user.guest) setHistoryOpen(true);
  }, [auth.user, effectiveMode]);

  const closeHistory = useCallback(() => setHistoryOpen(false), []);
  const openHistoryBrief = useCallback(async (threadId: string) => {
    const brief = await getAuthHistoryBrief(threadId);
    window.dispatchEvent(new CustomEvent("scoutline:brief", { detail: brief }));
  }, []);

  const value = useMemo<AuthContextValue>(() => ({
    ...auth,
    mode: effectiveMode,
    quota: effectiveQuota,
    loading,
    authError,
    preview,
    openAuth,
    openAuthPreview,
    previewSignIn,
    previewOpenHistory,
    openHistory,
    closeHistory,
    signOut,
    refreshAuth,
  }), [
    auth,
    effectiveMode,
    effectiveQuota,
    loading,
    authError,
    preview,
    openAuth,
    openAuthPreview,
    previewSignIn,
    previewOpenHistory,
    openHistory,
    closeHistory,
    signOut,
    refreshAuth,
  ]);

  return (
    <AuthContext.Provider value={value}>
      {children}
      {authError && <p className="auth-system-error" role="alert">Sign-in is unavailable: {authError}</p>}
      <AuthOverlay
        open={authOpen}
        mode={effectiveMode}
        reason={authReason}
        initialFormMode={previewFormMode}
        previewScenario={preview ? previewScenario : undefined}
        previewMode={preview}
        onClose={() => {
          setAuthOpen(false);
          setAuthReason(undefined);
        }}
        onAuthenticated={completeAuth}
        onGuest={completeAuth}
      />
      <HistoryDrawer open={historyOpen} onClose={closeHistory} onSelect={openHistoryBrief} />
    </AuthContext.Provider>
  );
}
