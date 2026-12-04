// Central API base configuration.
//
// Local dev (npm run dev) and dev Docker: VITE_API_BASE_URL is unset, so the
// browser uses relative "/api/v1" paths. Vite's dev-server proxy (see
// vite.config.ts) forwards them to the backend, so nothing hits the network
// cross-origin.
//
// Production (Vercel static build): there is no dev server / proxy, so the
// browser must call the backend directly. Set VITE_API_BASE_URL to the Render
// backend origin at build time, e.g.
//   VITE_API_BASE_URL=https://crave-chaos-kitchen-api.onrender.com
//
// NOTE: this is intentionally a DIFFERENT variable from VITE_API_URL, which the
// dev Docker compose uses as the Vite proxy target (an internal Docker hostname
// that the browser cannot resolve).
export const API_BASE_URL: string = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');

// Prefix for every v1 API call. Relative in dev, absolute in production.
export const API_PREFIX = `${API_BASE_URL}/api/v1`;
