/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** CARTO basemaps key, from the repo-root .env at build time. Optional. */
  readonly VITE_CARTO_API_KEY?: string;
}
