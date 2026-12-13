/// <reference types="vite/client" />

import type { BriefPayload } from "./types";

declare global {
  interface Window {
    __SCOUTLINE_BRIEF__?: BriefPayload;
  }
}

interface ImportMetaEnv {
  readonly VITE_USE_MOCK?: string;
  readonly VITE_AUTH_MODE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
