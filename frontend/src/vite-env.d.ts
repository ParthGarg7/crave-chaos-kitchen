/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Production backend origin for browser API calls (Vercel build-time). */
  readonly VITE_API_BASE_URL?: string;
  /** Dev-only Vite proxy target (internal hostname). Not used by the browser. */
  readonly VITE_API_URL?: string;
  readonly VITE_APP_NAME?: string;
  readonly VITE_APP_VERSION?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
