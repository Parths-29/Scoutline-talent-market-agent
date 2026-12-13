import { createContext, useContext } from "react";
import type { AuthMe } from "../lib/api";

export type AuthPreviewScenario = "login" | "signup" | "signup-code" | "wrong-password" | "wrong-code" | "guest-limit";

export interface AuthContextValue extends AuthMe {
  loading: boolean;
  authError: string;
  preview: boolean;
  openAuth: (reason?: string) => void;
  openAuthPreview: (scenario: AuthPreviewScenario, reason?: string) => void;
  previewSignIn: () => Promise<void>;
  previewOpenHistory: () => Promise<void>;
  openHistory: () => void;
  closeHistory: () => void;
  signOut: () => Promise<void>;
  refreshAuth: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider.");
  return value;
}
