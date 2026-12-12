import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, X } from "lucide-react";
import { getEvidence } from "../api";
import type { EvidencePosting } from "../types";

const PAGE_SIZE = 20;

interface EvidenceDrawerProps {
  open: boolean;
  title: string;
  ids: string[];
  evidence?: Record<string, EvidencePosting>;
  threadId?: string;
  onClose: () => void;
}

function formatPostedDate(value: string | null) {
  if (!value) return "Date not provided";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date not provided" : date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export default function EvidenceDrawer({ open, title, ids, evidence, threadId, onClose }: EvidenceDrawerProps) {
  const dialogRef = useRef<HTMLElement>(null);
  const [page, setPage] = useState(0);
  const [loaded, setLoaded] = useState<Record<string, EvidencePosting>>({});
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const visibleIds = useMemo(() => ids.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE), [ids, page]);
  const totalPages = Math.ceil(ids.length / PAGE_SIZE);

  useEffect(() => {
    setPage(0);
    setLoaded({});
    setLoading({});
    setErrors({});
    setExpanded({});
  }, [ids, title]);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const missingIds = visibleIds.filter((uid) => !evidence?.[uid] && !loaded[uid] && !errors[uid]);
    if (missingIds.length === 0) return () => controller.abort();

    setLoading((current) => ({ ...current, ...Object.fromEntries(missingIds.map((uid) => [uid, true])) }));
    Promise.all(missingIds.map(async (uid) => {
      try {
        if (!threadId) throw new Error("No run identifier is available to load this posting.");
        const result = await getEvidence(threadId, uid, controller.signal);
        if (!result || typeof result.title !== "string") throw new Error("The posting response was incomplete.");
        return { uid, posting: { ...result, uid: result.uid || uid }, error: undefined };
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") return { uid, posting: undefined, error: undefined };
        return {
          uid,
          posting: undefined,
          error: error instanceof Error ? error.message : "Posting could not be loaded.",
        };
      }
    })).then((results) => {
      if (controller.signal.aborted) return;
      const postings = Object.fromEntries(results.flatMap((item) => item.posting ? [[item.uid, item.posting]] : []));
      const failures = Object.fromEntries(results.flatMap((item) => item.error ? [[item.uid, item.error]] : []));
      setLoaded((current) => ({ ...current, ...postings }));
      setErrors((current) => ({ ...current, ...failures }));
      setLoading((current) => ({ ...current, ...Object.fromEntries(missingIds.map((uid) => [uid, false])) }));
    });
    return () => controller.abort();
  }, [errors, evidence, loaded, open, threadId, visibleIds]);

  useEffect(() => {
    if (!open) return;
    const element = dialogRef.current;
    const focusable = () => element?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
    ) ?? [];
    focusable()[0]?.focus();
    function trapFocus(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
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
    document.addEventListener("keydown", trapFocus);
    return () => document.removeEventListener("keydown", trapFocus);
  }, [onClose, open]);

  if (!open) return null;

  return (
    <div className="drawer-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <aside className="evidence-drawer" role="dialog" aria-modal="true" aria-labelledby="evidence-title" ref={dialogRef}>
        <div className="drawer-heading">
          <div>
            <p className="eyebrow">Evidence ledger</p>
            <h2 id="evidence-title" tabIndex={-1}>{title}</h2>
            <p className="drawer-count">{ids.length} source postings</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close evidence" onClick={onClose}><X size={19} /></button>
        </div>
        <div className="evidence-list">
          {visibleIds.map((uid) => {
            const posting = evidence?.[uid] ?? loaded[uid];
            if (loading[uid] && !posting) return (
              <article className="evidence-item evidence-skeleton" key={uid} aria-label="Loading posting">
                <span /><span /><span />
              </article>
            );
            if (!posting) return (
              <article className="evidence-item evidence-error" key={uid}>
                <p className="mono">{uid}</p>
                <p>{errors[uid] ?? "Posting details are not available."}</p>
              </article>
            );
            const isExpanded = Boolean(expanded[uid]);
            return (
              <article className="evidence-item" key={uid}>
                <div className="evidence-item-top">
                  <p className="mono">{uid}</p>
                  {posting.created && <time dateTime={posting.created}>{formatPostedDate(posting.created)}</time>}
                </div>
                <h3>{posting.title}</h3>
                <p className="evidence-company">{posting.company} <span>·</span> {posting.location_display}</p>
                <p className={`evidence-snippet ${isExpanded ? "expanded" : ""}`}>{posting.description_snippet}</p>
                <div className="evidence-actions">
                  <button type="button" className="text-button" onClick={() => setExpanded((current) => ({ ...current, [uid]: !isExpanded }))}>
                    {isExpanded ? "Show less" : "Read snippet"}
                  </button>
                  <a href={posting.redirect_url} target="_blank" rel="noopener noreferrer" className="source-link">
                    Original posting <ArrowUpRight size={14} />
                  </a>
                </div>
              </article>
            );
          })}
        </div>
        {totalPages > 1 && (
          <div className="drawer-pagination">
            <span>Page {page + 1} of {totalPages}</span>
            <div>
              <button type="button" className="icon-button" disabled={page === 0} aria-label="Previous page" onClick={() => setPage((value) => value - 1)}><ChevronLeft size={18} /></button>
              <button type="button" className="icon-button" disabled={page + 1 >= totalPages} aria-label="Next page" onClick={() => setPage((value) => value + 1)}><ChevronRight size={18} /></button>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
