import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import { Check, Clipboard, Compass, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useCallback } from "react";
import BriefView from "./BriefView";
import FontPreview from "./FontPreview";
import Landing from "./Landing";
import RunFlow from "./RunFlow";
import AuthHeader from "./components/auth/AuthHeader";
import AuthPreviewControls from "./components/auth/AuthPreviewControls";
import { useAuth } from "./auth/AuthContext";
import { ApiError, checkMockRunQuota } from "./api";
import { useRun } from "./useRun";
import type { BriefPayload } from "./types";

const mockEnabled = import.meta.env.VITE_USE_MOCK === "true";

function resetTime(value?: string): string {
  if (!value) return "after the daily reset";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "after the daily reset";
  return date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

function HowItWorks({ open, onClose }: { open: boolean; onClose: () => void }) {
  const drawerRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (!open) return;
    const drawer = drawerRef.current;
    headingRef.current?.focus();
    const focusable = () => drawer?.querySelectorAll<HTMLElement>("button, a[href], [tabindex]:not([tabindex='-1'])") ?? [];
    focusable()[0]?.focus();
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab") return;
      const items = focusable();
      if (!items.length) return;
      if (event.shiftKey && document.activeElement === items[0]) {
        event.preventDefault();
        items[items.length - 1].focus();
      } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
        event.preventDefault();
        items[0].focus();
      }
    }
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div className="drawer-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}>
          <motion.aside
            ref={drawerRef}
            className="how-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="how-heading"
            initial={{ x: 24 }}
            animate={{ x: 0 }}
            exit={{ x: 24 }}
            transition={{ duration: 0.2 }}
          >
            <div className="drawer-heading">
              <div><p className="eyebrow">A transparent process</p><h2 id="how-heading" ref={headingRef} tabIndex={-1}>How Scoutline works</h2></div>
              <button type="button" className="icon-button" aria-label="Close how it works" onClick={onClose}><X size={19} /></button>
            </div>
            <ol className="how-steps">
              <li><span>01</span><div><strong>Clarify</strong><p>We ask only when the role or market needs more context.</p></div></li>
              <li><span>02</span><div><strong>Plan</strong><p>You can review and edit the titles, location, and search limits.</p></div></li>
              <li><span>03</span><div><strong>Fetch</strong><p>We gather real job postings from Adzuna and keep the source links.</p></div></li>
              <li><span>04</span><div><strong>Analyse</strong><p>Duplicates are removed, then postings are analysed for market signals.</p></div></li>
              <li><span>05</span><div><strong>Brief</strong><p>Open any insight to see the postings that support it.</p></div></li>
            </ol>
            <p className="how-motto">Python computes every number. The model only explains them.</p>
          </motion.aside>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export default function App() {
  const { run, start, submitClarification, skipClarification, updatePlan, approvePlan, startOver, retry } = useRun(mockEnabled);
  const {
    user: authUser,
    mode: authMode,
    quota: authQuota,
    loading: authLoading,
    openAuth,
    refreshAuth,
  } = useAuth();
  const [externalPayload, setExternalPayload] = useState<BriefPayload | undefined>(
    () => window.__SCOUTLINE_BRIEF__,
  );
  const [howOpen, setHowOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [fontPreviewOpen, setFontPreviewOpen] = useState(() => window.location.hash === "#fonts");
  const [authPreviewOpen, setAuthPreviewOpen] = useState(() => window.location.hash === "#auth");
  const [copyStatus, setCopyStatus] = useState("");
  const [quotaNotice, setQuotaNotice] = useState("");
  const [pendingRequest, setPendingRequest] = useState<{ request: string; previousUserId: string | null } | null>(null);
  const howButtonRef = useRef<HTMLButtonElement>(null);
  const howOpenRef = useRef(false);

  const startWithAuth = useCallback(async (request: string) => {
    setQuotaNotice("");
    try {
      if (mockEnabled) await checkMockRunQuota();
      await start(request);
      if (mockEnabled) void refreshAuth();
    } catch (error) {
      if (error instanceof ApiError && error.code === "auth_required" && (authMode !== "off" || authLoading)) {
        if (authMode !== "off") startOver();
        setPendingRequest({ request, previousUserId: authUser?.id ?? null });
        openAuth("Sign in to keep scouting");
        return;
      }
      if (error instanceof ApiError && error.code === "quota_exceeded") {
        void refreshAuth();
        const guestQuotaExceeded = (!authUser || authUser.guest)
          && (error.limit === 2 || (error.limit === undefined && authMode === "guest"));
        if (guestQuotaExceeded) {
          if (authMode !== "off") startOver();
          setPendingRequest({ request, previousUserId: authUser?.id ?? null });
          openAuth("You've used today's guest runs");
        } else if (authMode !== "off" || authUser) {
          startOver();
          setQuotaNotice(`You've reached today's scouting limit. It resets at ${resetTime(error.resetsAt ?? authQuota.resets_at)}.`);
        }
        return;
      }
      if (error instanceof ApiError && error.code === "runs_disabled") {
        startOver();
        setQuotaNotice("Scoutline is paused for now. Please try again later.");
        return;
      }
      if (mockEnabled && !(error instanceof ApiError)) {
        setQuotaNotice(error instanceof Error ? error.message : "The mock run could not be started.");
      }
    }
  }, [authLoading, authMode, authUser, authQuota.resets_at, openAuth, refreshAuth, start, startOver]);

  useEffect(() => {
    if (
      !pendingRequest
      || !authUser
      || authUser.guest
      || authUser.id === pendingRequest.previousUserId
    ) return;
    const request = pendingRequest.request;
    setPendingRequest(null);
    void startWithAuth(request);
  }, [authUser, pendingRequest, startWithAuth]);

  useEffect(() => {
    if (pendingRequest && !authLoading && authMode === "off") setPendingRequest(null);
  }, [authLoading, authMode, pendingRequest]);

  useEffect(() => {
    function receiveBrief(event: Event) {
      if (event instanceof CustomEvent && event.detail) setExternalPayload(event.detail as BriefPayload);
    }
    window.addEventListener("scoutline:brief", receiveBrief);
    return () => window.removeEventListener("scoutline:brief", receiveBrief);
  }, []);

  useEffect(() => {
    if (!externalPayload?.thread_id) return;
    window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}#thread=${encodeURIComponent(externalPayload.thread_id)}`);
  }, [externalPayload]);

  useEffect(() => {
    function syncFontRoute() {
      setFontPreviewOpen(window.location.hash === "#fonts");
    }
    window.addEventListener("hashchange", syncFontRoute);
    if (fontPreviewOpen && run.stage === "start") {
      window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}#fonts`);
    }
    return () => window.removeEventListener("hashchange", syncFontRoute);
  }, [fontPreviewOpen, run.stage]);

  useEffect(() => {
    function syncAuthRoute() {
      setAuthPreviewOpen(window.location.hash === "#auth");
    }
    window.addEventListener("hashchange", syncAuthRoute);
    return () => window.removeEventListener("hashchange", syncAuthRoute);
  }, []);

  useEffect(() => {
    if (howOpenRef.current && !howOpen) howButtonRef.current?.focus();
    howOpenRef.current = howOpen;
  }, [howOpen]);

  useEffect(() => {
    function updateScrolled() {
      setScrolled(window.scrollY > 8);
    }
    updateScrolled();
    window.addEventListener("scroll", updateScrolled, { passive: true });
    return () => window.removeEventListener("scroll", updateScrolled);
  }, []);

  const payload = externalPayload ?? run.payload;
  const threadId = externalPayload?.thread_id || run.threadId || payload?.thread_id;

  function newSearch() {
    setExternalPayload(undefined);
    setCopyStatus("");
    setQuotaNotice("");
    setPendingRequest(null);
    startOver();
  }

  async function copyThread() {
    if (!threadId) return;
    try {
      await navigator.clipboard.writeText(threadId);
      setCopyStatus("Run ID copied.");
    } catch {
      setCopyStatus("Could not copy the run ID.");
    }
  }

  function scrollToSection(id: "how" | "receipts") {
    if (run.stage === "start" && !externalPayload) {
      document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    setHowOpen(true);
  }

  function focusRequest() {
    if (run.stage !== "start") {
      newSearch();
      window.setTimeout(() => document.getElementById("hero-market-request")?.focus(), 250);
      return;
    }
    const input = document.getElementById("hero-market-request") as HTMLTextAreaElement | null;
    input?.scrollIntoView({ behavior: "smooth", block: "center" });
    input?.focus({ preventScroll: true });
  }

  function closeFontPreview() {
    setFontPreviewOpen(false);
    window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}`);
  }

  return (
    <MotionConfig reducedMotion="user">
    <div className="app-shell">
      <header className={`topbar ${scrolled ? "is-scrolled" : ""}`}>
        <div className="topbar-inner">
        <a className="brand" href="/" onClick={(event) => { event.preventDefault(); if (fontPreviewOpen && run.stage === "start" && !externalPayload) closeFontPreview(); else newSearch(); }} aria-label="Scoutline home">
          <span className="brand-mark"><Compass size={20} strokeWidth={1.7} /></span>
          <span>scoutline</span>
        </a>
        <div className="topbar-right">
          {threadId && (
            <button type="button" className="thread-pill mono" title="Copy run thread identifier" onClick={copyThread}>
              {threadId} {copyStatus === "Run ID copied." ? <Check size={12} /> : <Clipboard size={12} />}
            </button>
          )}
          <span className="sr-only" aria-live="polite">{copyStatus}</span>
          {fontPreviewOpen && run.stage === "start" ? (
            <>
              <button type="button" className="how-link" onClick={closeFontPreview}>Back to landing</button>
              <AuthHeader />
            </>
          ) : run.stage === "start" && !externalPayload ? (
            <>
              <button ref={howButtonRef} type="button" className="how-link" onClick={() => scrollToSection("how")}>How it works</button>
              <button type="button" className="how-link" onClick={() => scrollToSection("receipts")}>The receipts</button>
              <button type="button" className="how-link" onClick={() => { setFontPreviewOpen(true); window.history.pushState({}, "", `${window.location.pathname}${window.location.search}#fonts`); }}>Fonts</button>
              <AuthHeader />
              <button type="button" className="start-scouting" onClick={focusRequest}>Start scouting</button>
            </>
          ) : (
            <>
              <AuthHeader />
              <button ref={howButtonRef} type="button" className="how-link" onClick={() => setHowOpen(true)}>How it works</button>
            </>
          )}
        </div>
        </div>
      </header>
      {quotaNotice && <p className="auth-quota-notice" role="status">{quotaNotice}</p>}
      {authPreviewOpen && !externalPayload ? (
        <Landing onStart={startWithAuth} mockEnabled={mockEnabled} />
      ) : fontPreviewOpen && run.stage === "start" && !externalPayload ? (
        <FontPreview onClose={closeFontPreview} />
      ) : payload && (run.stage === "done" || externalPayload) ? (
        <BriefView payload={payload} onNewSearch={newSearch} />
      ) : (
        <RunFlow
          run={run}
          mockEnabled={mockEnabled}
          onStart={startWithAuth}
          onClarify={submitClarification}
          onSkipClarify={skipClarification}
          onUpdatePlan={updatePlan}
          onApprove={approvePlan}
          onCancel={newSearch}
          onRetry={retry}
        />
      )}
      <HowItWorks open={howOpen} onClose={() => setHowOpen(false)} />
      <AuthPreviewControls />
    </div>
    </MotionConfig>
  );
}
