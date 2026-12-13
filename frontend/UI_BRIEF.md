# Scoutline UI brief

## Existing visual language

- The landing page uses a warm cream canvas (`#FBF8F1`) with cream and navy tokens, including navy `#0A1330`, deeper navy `#060D22`, muted navy `#626D86`, and blue accent `#467DFF`.
- Display typography uses Fraunces Variable; body copy uses Inter Variable; small labels and numeric details use JetBrains Mono.
- Shared styling is currently expressed in CSS rather than a Tailwind component system. Buttons use `.button`, `.button-primary`, and `.button-outline`; confidence badges use the High/Medium/Low badge styles. `Reveal` is a landing-page entrance pattern, not a shared component.
- `EvidenceDrawer` and the How-it-works drawer establish the current side-drawer pattern, including a modal dialog, focus handling, Escape, and backdrop dismissal.
- The auth card uses SplitField's Tailwind v4 utilities. Tailwind 4.3.5 is enabled for those utilities only; the app-wide preflight is intentionally not imported, so existing page styles remain unchanged.

## Auth overlay direction

Keep the landing page and finished brief visible underneath a centered, responsive sign-in/sign-up overlay. Scope the navy-glass tokens to `.auth-glass`; do not restyle the rest of the application. Reuse the SplitField animation for password and email-code steps, and follow the existing Fraunces/Inter/JetBrains Mono typography and accessible button, dialog, and drawer patterns.

Authentication is optional and must remain invisible when the backend reports auth mode `off` or auth endpoints are unavailable. The auth glass theme is scoped to `.auth-glass` and uses cream text on navy glass, with muted text and status colors checked against the navy card. Implement a mock API for local review, then keep real endpoint shape mapping inside `src/lib/api.ts`. Preserve any run request that triggers authentication so it can be resubmitted after successful sign-in.
