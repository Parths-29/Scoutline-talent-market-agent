import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Compass, X } from "lucide-react";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import SplitField from "../ui/split-field";
import {
  continueAsGuest,
  logIn,
  resendAuthCode,
  signUp,
  verifyAuthCode,
} from "../../lib/api";
import type { AuthMode, AuthUser } from "../../lib/api";
import type { AuthPreviewScenario } from "../../auth/AuthContext";

interface AuthOverlayProps {
  open: boolean;
  mode: AuthMode;
  reason?: string;
  initialFormMode?: "login" | "signup";
  previewScenario?: AuthPreviewScenario;
  previewMode?: boolean;
  onClose: () => void;
  onAuthenticated: (user: AuthUser) => void;
  onGuest: (user: AuthUser) => void;
}

function messageFrom(error: unknown): string {
  return error instanceof Error ? error.message : "Authentication could not be completed. Try again.";
}

function maskEmail(email: string): string {
  const [name, domain] = email.split("@");
  if (!name || !domain) return email;
  return `${name.slice(0, 1)}${"*".repeat(Math.max(2, name.length - 1))}@${domain}`;
}

function setInputValue(input: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

export default function AuthOverlay({
  open,
  mode,
  reason,
  initialFormMode = "login",
  previewScenario,
  previewMode = false,
  onClose,
  onAuthenticated,
  onGuest,
}: AuthOverlayProps) {
  const reduced = useReducedMotion() ?? false;
  const dialogRef = useRef<HTMLElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const pageLock = useRef<{ root: HTMLElement | null; inert: boolean; overflow: string } | null>(null);
  const verifiedUser = useRef<AuthUser | null>(null);
  const [formMode, setFormMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [challengeId, setChallengeId] = useState("");
  const [isVerifying, setIsVerifying] = useState(false);
  const [guestBusy, setGuestBusy] = useState(false);
  const [guestError, setGuestError] = useState("");

  useEffect(() => {
    if (!open) return;
    setFormMode(initialFormMode);
    setEmail("");
    setChallengeId("");
    setIsVerifying(false);
    setGuestError("");
    verifiedUser.current = null;
  }, [initialFormMode, open, previewScenario]);

  useEffect(() => {
    if (
      !open
      || !previewScenario
      || previewScenario === "login"
      || previewScenario === "signup"
      || previewScenario === "guest-limit"
    ) return;
    const timer = window.setTimeout(() => {
      const form = dialogRef.current?.querySelector<HTMLFormElement>("form");
      const emailInput = dialogRef.current?.querySelector<HTMLInputElement>('input[name="email"]');
      const passwordInput = dialogRef.current?.querySelector<HTMLInputElement>('input[name="password"]');
      if (!form || !emailInput || !passwordInput) return;
      setInputValue(emailInput, "scoutline@example.com");
      setInputValue(passwordInput, previewScenario === "wrong-password" ? "wrong123" : "password123");
      window.setTimeout(() => {
        form.requestSubmit();
        if (previewScenario === "wrong-code") {
          window.setTimeout(() => {
            const codeInput = dialogRef.current?.querySelector<HTMLInputElement>('input[name="code"]');
            if (codeInput) setInputValue(codeInput, "000000");
          }, 1400);
        }
      }, 30);
    }, 60);
    return () => window.clearTimeout(timer);
  }, [open, previewScenario]);

  useEffect(() => {
    if (!open) return;
    previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const root = document.getElementById("root");
    pageLock.current = {
      root,
      inert: root?.inert ?? false,
      overflow: document.body.style.overflow,
    };
    if (root && !previewMode) root.inert = true;
    document.body.style.overflow = "hidden";
    const frame = window.requestAnimationFrame(() => {
      dialogRef.current?.querySelector<HTMLInputElement>("input:not([disabled])")?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [open, previewMode]);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        if (!isVerifying) onClose();
        return;
      }
      if (previewMode) return;
      if (event.key !== "Tab") return;
      const items = dialogRef.current?.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]):not([tabindex="-1"]), a[href], [tabindex]:not([tabindex="-1"])',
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
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isVerifying, onClose, open, previewMode]);

  const restorePage = useCallback(() => {
    const lock = pageLock.current;
    if (lock) {
      if (lock.root) lock.root.inert = lock.inert;
      document.body.style.overflow = lock.overflow;
      pageLock.current = null;
    }
    if (previousFocus.current?.isConnected) previousFocus.current.focus({ preventScroll: true });
    previousFocus.current = null;
  }, []);

  const dismiss = useCallback(() => {
    if (!isVerifying) onClose();
  }, [isVerifying, onClose]);

  const onPassword = useCallback(async (login: { email: string; password: string }): Promise<boolean | string> => {
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(login.email)) return "Enter a valid email address.";
    if (login.password.length < 8) return "Use a password with at least 8 characters.";
    if (login.password.length > 128) return "Use a password with no more than 128 characters.";
    setEmail(login.email);
    try {
      const challenge = formMode === "signup"
        ? await signUp(login.email, login.password)
        : await logIn(login.email, login.password);
      setChallengeId(challenge.challenge_id);
      return true;
    } catch (error) {
      return messageFrom(error);
    }
  }, [formMode]);

  const onCode = useCallback(async (code: string): Promise<boolean | string> => {
    if (!challengeId) return "Start again to request a new verification code.";
    setIsVerifying(true);
    try {
      verifiedUser.current = await verifyAuthCode(challengeId, code);
      return true;
    } catch (error) {
      setIsVerifying(false);
      return messageFrom(error);
    }
  }, [challengeId]);

  const onResend = useCallback(async (): Promise<boolean | string> => {
    if (!challengeId) return "Start again to request a new verification code.";
    try {
      await resendAuthCode(challengeId);
      return true;
    } catch (error) {
      return messageFrom(error);
    }
  }, [challengeId]);

  const copy = useMemo(() => ({
    title: formMode === "signup" ? "Create your account" : "Log in to Scoutline",
    description: formMode === "signup" ? "Takes about a minute." : "Sign in to save your briefs.",
    email: "Email address",
    password: "Password",
    submit: formMode === "signup" ? "Create account" : "Continue",
    checking: "Sending code",
    codeTitle: "Check your email",
    codeDescription: `Enter the 6-digit code we sent to ${maskEmail(email)}.`,
    code: "6-digit code",
    resend: "Resend code",
    resent: "Code sent",
    verify: "Verify code",
    verifying: "Checking code",
    opening: "Signing you in",
    back: "Back to password",
  }), [email, formMode]);

  const footer = (
    <div className="auth-footer-actions">
      <button
        className="auth-text-link"
        type="button"
        onClick={() => setFormMode((current) => current === "login" ? "signup" : "login")}
      >
        {formMode === "login" ? "New here? Create an account" : "Already have an account? Log in"}
      </button>
      {mode === "guest" && (
        <button
          className="auth-text-link"
          type="button"
          disabled={guestBusy}
          onClick={async () => {
            setGuestBusy(true);
            setGuestError("");
            try {
              onGuest(await continueAsGuest());
            } catch (error) {
              setGuestError(messageFrom(error));
              setGuestBusy(false);
            }
          }}
        >
          {guestBusy ? "Continuing as guest…" : "Continue as guest"}
        </button>
      )}
      {guestError && <p className="auth-footer-error" role="alert">{guestError}</p>}
    </div>
  );

  const portal = typeof document === "undefined" ? null : document.body;
  if (!portal) return null;

  return createPortal(
    <AnimatePresence onExitComplete={restorePage}>
      {open && mode !== "off" && (
        <motion.div
          className="auth-overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: reduced ? 0 : 0.22 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) dismiss();
          }}
        >
          <motion.section
            ref={dialogRef}
            className="auth-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="auth-dialog-title"
            aria-describedby={reason ? "auth-dialog-reason" : undefined}
            tabIndex={-1}
            initial={{ opacity: 0, scale: reduced ? 1 : 0.97 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: reduced ? 1 : 0.97 }}
            transition={{ duration: reduced ? 0 : 0.22, ease: "easeOut" }}
          >
            <button
              type="button"
              className="auth-close"
              aria-label="Close sign in"
              disabled={isVerifying}
              onClick={dismiss}
            >
              <X size={18} aria-hidden="true" />
            </button>
            {reason && <p className="auth-reason" id="auth-dialog-reason">{reason}</p>}
            <SplitField
              key={`${previewScenario ?? "account"}-${formMode}`}
              titleId="auth-dialog-title"
              className="auth-glass auth-field-card"
              glass
              length={6}
              logo={<span className="auth-wordmark"><Compass size={18} aria-hidden="true" /> scoutline</span>}
              copy={copy}
              footer={footer}
              onPassword={onPassword}
              onCode={onCode}
              onResend={onResend}
              resendCooldownMs={import.meta.env.VITE_USE_MOCK === "true" ? 2400 : 30000}
              onDone={() => {
                if (verifiedUser.current) onAuthenticated(verifiedUser.current);
              }}
            />
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>,
    portal,
  );
}
