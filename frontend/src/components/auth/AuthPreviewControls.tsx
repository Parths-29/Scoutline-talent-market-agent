import { useEffect, useState } from "react";
import { useAuth } from "../../auth/AuthContext";
import { analystMock } from "../../mock";

export default function AuthPreviewControls() {
  const {
    preview,
    openAuthPreview,
    previewSignIn,
    previewOpenHistory,
  } = useAuth();
  const [mobileWidth, setMobileWidth] = useState(false);

  useEffect(() => {
    if (!preview) return;
    openAuthPreview("login");
  }, [openAuthPreview, preview]);

  useEffect(() => {
    document.body.classList.toggle("auth-preview-mobile", mobileWidth);
    return () => document.body.classList.remove("auth-preview-mobile");
  }, [mobileWidth]);

  if (!preview) return null;

  return (
    <aside className="auth-preview-controls" aria-label="Authentication preview controls">
      <strong>Auth preview</strong>
      <div>
        <button type="button" onClick={() => openAuthPreview("login")}>Login</button>
        <button type="button" onClick={() => openAuthPreview("signup")}>Signup</button>
        <button type="button" onClick={() => openAuthPreview("signup-code")}>Signup code step</button>
        <button type="button" onClick={() => openAuthPreview("wrong-password")}>Wrong password</button>
        <button type="button" onClick={() => openAuthPreview("wrong-code")}>Wrong code</button>
        <button type="button" onClick={() => openAuthPreview("guest-limit")}>Guest limit</button>
        <button type="button" onClick={() => void previewSignIn()}>Signed-in header</button>
        <button type="button" onClick={() => void previewOpenHistory()}>Signed-in + history</button>
        <button type="button" onClick={() => {
          window.dispatchEvent(new CustomEvent("scoutline:brief", { detail: analystMock }));
          openAuthPreview("login");
        }}>Brief + login</button>
        <button type="button" aria-pressed={mobileWidth} onClick={() => {
          setMobileWidth((current) => !current);
          openAuthPreview("login");
        }}>{mobileWidth ? "Desktop width" : "Mobile 390px"}</button>
      </div>
    </aside>
  );
}
