# S2 Report Sniffer — Design System (for Superdesign)

Source of truth: repo `DESIGN.md` (VoltAgent-derived dark technical system) with the SingleStore brand accent override from `AGENTS.md`.

## Product context
- Local-first, offline desktop/web tool for SingleStore Support Engineers. Analyzes a **SingleStore Cluster Report** (sdb-report archive) and shows findings, cluster topology, nodes, storage, queries, tracelogs, configuration.
- JTBD: (1) open/upload a Cluster Report fast, (2) orient in seconds — "how bad is it and what do I act on?", (3) jump between deep-dive sections without losing context (report name, version, node count), (4) hand off to Glean / export Markdown or HTML.
- Key pages: Report list (`/`) and Report dashboard (`/report/:id/<section>`).
- Dashboard sections: Overview, Issues (findings), Diagnostics, Nodes, Storage, Queries, Logs (tracelog stream + search), Config.
- Terminology: "SingleStore Cluster Report", "tracelog", "Long-Running Queries". Scores are **Sniffer heuristics**, never an official SingleStore verdict. Missing data shows `—` / "unknown", never fake zeros.

## Color
Dark (primary experience):
- Canvas `#050507` (Abyss), surface/card `#101010`–`#14141C`, elevated `#1A1A24`.
- Borders warm charcoal `#3D3A39` (strong) / `#2A2A36` (default).
- Text: `#F2F2F7` primary, `#B8B3B0` secondary (warm parchment), `#8B949E` tertiary.
- Accent: SingleStore Purple 500 `#D199FF` for accent text/icons/active indicators on dark; Purple 700 `#820DDF` for filled buttons/badges behind white text.
Light:
- Background `#F6F6FA`, cards `#FFFFFF`, border `#E0E0E8`, text `#0F0F1A` / `#6B6B80`. Accent Purple 700 `#820DDF`.
Semantic (both): healthy `#00D992` (charts/status dot only, never large fills), warning `#FFBA00`/`#FF9800`, critical `#FB565B`/`#F44336`, info `#4CB3D4`.
Do not introduce other hues, gradients beyond subtle purple haze, or neon.

## Typography
- Headings: system-ui, tight line-height (1.1–1.25), slight negative tracking.
- UI/body: Inter 12–16px, weights 400–600.
- Code/IDs/metrics: SFMono-Regular / JetBrains Mono, tabular numerals.
- Uppercase only for small overline labels with wide tracking (0.08–0.14em).

## Spacing, radius, elevation
- 8px base grid; card padding 16–24px; gap 12–24px.
- Radius: 4px inline, 6px buttons/inputs, 8px cards (max), pill for badges/chips.
- Depth by border weight/color, not shadow. Active/selected = 2px purple border or 3px purple left bar. Shadows only for popovers/modals.

## Components
- Buttons: ghost/outline (1px border, transparent), primary filled Purple 700 with white text, 6px radius.
- Badges/chips: pill, 10–11px, tinted bg at 12% opacity of semantic color.
- Nav item: icon + label, 13px/500, muted text; hover lightens; active = purple left bar + elevated bg + `aria-current="page"`.
- Focus: 2px ring in accent color, 2–3px offset; always visible on keyboard focus.
- Empty/loading/error states: centered icon in a tinted 40px tile, 1-line title, 1-line help, single primary action.

## Motion
Subtle: 150–200ms ease for hover/focus; no bouncy or large transforms; respect prefers-reduced-motion.

## Fidelity rule
Use ONLY the fonts, colors, spacing, and component styles defined here. Do not introduce any fonts, colors, or visual styles not in this design system.
