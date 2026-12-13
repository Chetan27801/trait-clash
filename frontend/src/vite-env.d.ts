/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Backend origin when it differs from the frontend's, e.g. https://x.onrender.com */
  readonly VITE_BACKEND_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
