import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { getAuthHistory } from "../../lib/api";
import type { AuthHistoryRun } from "../../lib/api";

interface HistoryDrawerProps {
  open: boolean;
  onClose: () => void;
  onSelect: (threadId: string) => Promise<void>;
}

function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Time unavailable"
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function outlookClass(value: string): string {
  if (value === "Favourable") return "favourable";
  if (value === "Hard to fill") return "hard-to-fill";
  return "competitive";
}

export default function HistoryDrawer({ open, onClose, onSelect }: HistoryDrawerProps) {
  const dialogRef = useRef<HTMLElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const [runs, setRuns] = useState<AuthHistoryRun[]>([]);
  const [loading, setLoading] = useState(false);
  const [openingId, setOpeningId] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    let active = true;
    previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const root = document.getElementById("root");
    const wasInert = root?.inert ?? false;
    const previousOverflow = document.body.style.overflow;
    if (root) root.inert = true;
    document.body.style.overflow = "hidden";
    dialogRef.current?.querySelector<HTMLElement>("button, a[href]")?.focus({ preventScroll: true });
    setLoading(true);
    setError("");
    void getAuthHistory().then((items) => {
      if (active) setRuns(items);
    }).catch((cause: unknown) => {
      if (active) setError(cause instanceof Error ? cause.message : "Run history could not be loaded.");
    }).finally(() => {
      if (active) setLoading(false);
    });

    function trapFocus(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const items = dialogRef.current?.querySelectorAll<HTMLElement>(
        'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
      );
      if (!items?.length) {
        event.preventDefault();
        dialogRef.current?.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", trapFocus);
    return () => {
      active = false;
      document.removeEventListener("keydown", trapFocus);
      if (root) root.inert = wasInert;
      document.body.style.overflow = previousOverflow;
      if (previousFocus.current?.isConnected) previousFocus.current.focus({ preventScroll: true });
      previousFocus.current = null;
    };
  }, [onClose, open]);

  if (!open || typeof document === "undefined") return null;

  async function openRun(run: AuthHistoryRun) {
    setOpeningId(run.thread_id);
    setError("");
    try {
      await onSelect(run.thread_id);
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "This brief could not be opened.");
    } finally {
      setOpeningId("");
    }
  }

  return createPortal(
    <div className="drawer-backdrop auth-history-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <aside
        ref={dialogRef}
        className="evidence-drawer history-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="history-heading"
        tabIndex={-1}
      >
        <div className="drawer-heading">
          <div>
            <p className="eyebrow">Your saved research</p>
            <h2 id="history-heading">History</h2>
          </div>
          <button type="button" className="icon-button" aria-label="Close history" onClick={onClose}>×</button>
        </div>
        <div className="auth-history-list" aria-live="polite">
          {loading && <p className="auth-history-state">Loading your runs…</p>}
          {!loading && !error && runs.length === 0 && <p className="auth-history-state">No saved runs yet.</p>}
          {runs.map((run) => (
            <button
              type="button"
              className="auth-history-item"
              key={run.thread_id}
              disabled={Boolean(openingId)}
              onClick={() => void openRun(run)}
            >
              <span className="auth-history-item-top">
                <span className={`auth-outlook-badge ${outlookClass(run.summary.outlook)}`}>{run.summary.outlook}</span>
                <time dateTime={run.created_at}>{formatTime(run.created_at)}</time>
              </span>
              <strong>{run.summary.role}</strong>
              <span className="auth-history-location">{run.summary.location}</span>
              <span className="auth-history-count">
                {run.summary.relevant_postings} relevant postings · {run.summary.confidence} confidence
              </span>
              <span className="sr-only">{openingId === run.thread_id ? "Opening brief" : "Open finished brief"}</span>
            </button>
          ))}
          {error && <p className="auth-history-error" role="alert">{error}</p>}
        </div>
      </aside>
    </div>,
    document.body,
  );
}
