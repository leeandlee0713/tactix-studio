/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** online analysis server baked in at build time (GitHub repo variable HF_SPACE) */
  readonly VITE_TACTIX_SERVER_URL?: string;
}
