import { useEffect, useRef, useState } from "react";
import { useAuth } from "../../auth/AuthContext";

export default function AuthHeader() {
  const { user, mode, quota, loading, openAuth, openHistory, signOut } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    function dismiss(event: MouseEvent | KeyboardEvent) {
      if (event instanceof KeyboardEvent && event.key === "Escape") setMenuOpen(false);
      if (event instanceof MouseEvent && !menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    }
    document.addEventListener("keydown", dismiss);
    document.addEventListener("mousedown", dismiss);
    return () => {
      document.removeEventListener("keydown", dismiss);
      document.removeEventListener("mousedown", dismiss);
    };
  }, [menuOpen]);

  if (loading || mode === "off") return null;

  const guest = mode === "guest" && user?.guest === true;
  const signInRequired = !user || (user.guest && !guest);
  const runsLeft = Math.max(0, (quota.limit ?? 0) - quota.used);
  const initial = user?.email?.trim().charAt(0).toUpperCase() || "S";

  return (
    <div className="auth-header">
      {guest && <span className="auth-guest-quota">Guest · {runsLeft} runs left</span>}
      {signInRequired ? (
        <button type="button" className="auth-sign-in" onClick={() => openAuth()}>
          Sign in
        </button>
      ) : (
        <div className="auth-account" ref={menuRef}>
          <button
            type="button"
            className="auth-account-button"
            aria-label={`Account menu${user.email ? ` for ${user.email}` : ""}`}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-controls="auth-account-menu"
            onClick={() => setMenuOpen((current) => !current)}
          >
            <span className="auth-account-initial" aria-hidden="true">{initial}</span>
          </button>
          {menuOpen && (
            <div className="auth-account-menu" id="auth-account-menu" role="menu">
              <p className="auth-account-email">{user.email}</p>
              <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); openHistory(); }}>History</button>
              <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); void signOut(); }}>Sign out</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
