# Theme

## Part 1 — Token summary

Brand: SingleStore Purple 700 `#820DDF` (light primary, fills behind white text), Purple 500 `#D199FF` (dark-mode text/icons accent), Purple 900 `#360061`.
Healthy/success chart color: `#00d992`. Semantic: critical `#F44336`, warning `#FF9800`, info `#2979FF`.

shadcn HSL tokens (light `:root`): background 244 28% 97%, foreground 240 27% 8%, card 0 0% 100%, primary 273 89% 46%, muted 244 18% 94%, muted-foreground 240 8% 43%, accent 273 100% 97%, border 244 16% 87%, radius 0.75rem.
Dark `.dark`: background 240 25% 5% (~#0B0B12), card 240 18% 8%, foreground 240 20% 96%, primary 273 89% 60%, muted 240 14% 13%, muted-foreground 220 9% 62%, border 240 13% 18%.
Custom vars (App.css): --surface-bg, --surface-card, --text-primary/secondary/muted, --border-default/strong; dark: surface-bg #0B0B12, surface-card #14141C, text-secondary #B8B3B0 (warm parchment), text-muted #8B949E, border-strong #3D3A39 (warm charcoal).
Fonts: Inter (UI/body), system-ui headings, SFMono/JetBrains Mono for code. Spacing base 8px. Card radius 8–12px; pills for badges.
Sidebar: --ss-charcoal #1A1A2E (light) / #050507 (dark), active item has 3px purple left border.

## Part 2 — Raw sources

### `frontend/tailwind.config.cjs`

```js
/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      colors: {
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        chart: {
          1: "hsl(var(--chart-1))",
          2: "hsl(var(--chart-2))",
          3: "hsl(var(--chart-3))",
          4: "hsl(var(--chart-4))",
          5: "hsl(var(--chart-5))",
        },
      },
      keyframes: {
        "accordion-down": {
          from: { height: "0" },
          to: { height: "var(--radix-accordion-content-height)" },
        },
        "accordion-up": {
          from: { height: "var(--radix-accordion-content-height)" },
          to: { height: "0" },
        },
      },
      animation: {
        "accordion-down": "accordion-down 0.2s ease-out",
        "accordion-up": "accordion-up 0.2s ease-out",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};

```

### `frontend/src/index.css`

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

@keyframes fade-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

@keyframes shimmer {
  0% { background-position: -200% 0; }
  100% { background-position: 200% 0; }
}

@keyframes slideInRight {
  from { transform: translateX(100%); }
  to { transform: translateX(0); }
}

@keyframes ambient-drift {
  0%, 100% { transform: translate3d(0, 0, 0) scale(1); }
  50% { transform: translate3d(24px, -18px, 0) scale(1.08); }
}

/* Fill mode must NOT be `forwards`/`both`: a retained `transform` on a page
   wrapper becomes the containing block for `position: fixed` descendants, so
   modals/drawers (Query Tracer, finding drawer) get sized to the scroll pane
   instead of the window. `backwards` only applies the `from` frame pre-start;
   the end frame equals the element's natural style, so nothing is retained. */
.animate-fade-in {
  animation: fade-in 0.4s cubic-bezier(0.16, 1, 0.3, 1) backwards;
}

.animate-slide-in-right {
  animation: slideInRight 0.3s cubic-bezier(0.16, 1, 0.3, 1) forwards;
}

:root {
  --skeleton-a: #f4f4f5;
  --skeleton-b: #e4e4e7;
  --skeleton-c: #f4f4f5;
  --ss-purple: #820DDF;
  --ss-purple-soft: rgba(130, 13, 223, 0.12);
  --ss-green: #00d992;
}

.skeleton {
  background: linear-gradient(90deg, var(--skeleton-a), var(--skeleton-b), var(--skeleton-c));
  background-size: 200% 100%;
  animation: shimmer 1.4s ease-in-out infinite;
  border-radius: 8px;
}

body {
  margin: 0;
  font-family:
    Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont,
    "Segoe UI", sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  text-rendering: optimizeLegibility;
}

code {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
}

@layer base {
  :root {
    --background: 244 28% 97%;
    --foreground: 240 27% 8%;
    --card: 0 0% 100%;
    --card-foreground: 240 27% 8%;
    --popover: 0 0% 100%;
    --popover-foreground: 240 27% 8%;
    --primary: 273 89% 46%;
    --primary-foreground: 0 0% 100%;
    --secondary: 244 22% 95%;
    --secondary-foreground: 240 27% 8%;
    --muted: 244 18% 94%;
    --muted-foreground: 240 8% 43%;
    --accent: 273 100% 97%;
    --accent-foreground: 273 100% 19%;
    --destructive: 4 90% 58%;
    --destructive-foreground: 0 0% 100%;
    --border: 244 16% 87%;
    --input: 244 16% 87%;
    --ring: 273 89% 46%;
    --chart-1: 273 89% 46%;
    --chart-2: 145 100% 39%;
    --chart-3: 36 100% 50%;
    --chart-4: 4 90% 58%;
    --chart-5: 217 91% 60%;
    --radius: 0.75rem;
  }

  .dark {
    --background: 240 25% 5%;
    --foreground: 240 20% 96%;
    --card: 240 18% 8%;
    --card-foreground: 240 20% 96%;
    --popover: 240 18% 8%;
    --popover-foreground: 240 20% 96%;
    --primary: 273 89% 60%;
    --primary-foreground: 0 0% 100%;
    --secondary: 240 14% 13%;
    --secondary-foreground: 240 20% 96%;
    --muted: 240 14% 13%;
    --muted-foreground: 220 9% 62%;
    --accent: 273 100% 14%;
    --accent-foreground: 273 100% 80%;
    --destructive: 4 72% 50%;
    --destructive-foreground: 0 0% 100%;
    --border: 240 13% 18%;
    --input: 240 13% 18%;
    --ring: 273 89% 60%;
    --chart-1: 273 100% 80%;
    --chart-2: 145 80% 45%;
    --chart-3: 36 90% 55%;
    --chart-4: 4 80% 55%;
    --chart-5: 217 80% 60%;
    --skeleton-a: #17171d;
    --skeleton-b: #272731;
    --skeleton-c: #17171d;
  }

  html.dark[data-s2rs-host="vscode"] {
    --background: 0 0% 11.8%;
    --foreground: 0 0% 80%;
    --card: 0 0% 14.5%;
    --card-foreground: 0 0% 80%;
    --popover: 0 0% 14.5%;
    --popover-foreground: 0 0% 80%;
    --primary: 207 90% 54%;
    --primary-foreground: 0 0% 100%;
    --secondary: 0 0% 18%;
    --secondary-foreground: 0 0% 80%;
    --muted: 0 0% 18%;
    --muted-foreground: 0 0% 52%;
    --accent: 0 0% 18%;
    --accent-foreground: 0 0% 92%;
    --border: 0 0% 24%;
    --input: 0 0% 24%;
    --ring: 207 90% 54%;
    --radius: 0.25rem;
  }

  * {
    @apply border-border;
  }

  html {
    background: hsl(var(--background));
  }

  body {
    @apply bg-background text-foreground;
    min-width: 320px;
    min-height: 100vh;
    background-image:
      radial-gradient(circle at 8% -10%, rgba(130, 13, 223, 0.12), transparent 34rem),
      radial-gradient(circle at 94% 6%, rgba(0, 217, 146, 0.07), transparent 28rem),
      linear-gradient(180deg, hsl(var(--background)) 0%, hsl(var(--background)) 72%, hsl(var(--muted) / 0.35) 100%);
    background-attachment: fixed;
  }

  ::selection {
    background: hsl(var(--primary) / 0.28);
  }

  :focus-visible {
    outline: 2px solid hsl(var(--ring));
    outline-offset: 3px;
  }

  [data-debug-wrapper="true"] {
    display: contents !important;
  }

  [data-debug-wrapper="true"] > * {
    margin-left: inherit;
    margin-right: inherit;
    margin-top: inherit;
    margin-bottom: inherit;
    padding-left: inherit;
    padding-right: inherit;
    padding-top: inherit;
    padding-bottom: inherit;
    column-gap: inherit;
    row-gap: inherit;
    gap: inherit;
    border-left-width: inherit;
    border-right-width: inherit;
    border-top-width: inherit;
    border-bottom-width: inherit;
    border-left-style: inherit;
    border-right-style: inherit;
    border-top-style: inherit;
    border-bottom-style: inherit;
    border-left-color: inherit;
    border-right-color: inherit;
    border-top-color: inherit;
    border-bottom-color: inherit;
  }
}

@layer components {
  /* Homepage shell */
  #root > .min-h-screen {
    position: relative;
    isolation: isolate;
    overflow-x: clip;
    background: transparent;
  }

  #root > .min-h-screen::before,
  #root > .min-h-screen::after {
    content: "";
    position: fixed;
    z-index: -1;
    width: 22rem;
    height: 22rem;
    border-radius: 999px;
    filter: blur(80px);
    pointer-events: none;
    opacity: 0.32;
    animation: ambient-drift 16s ease-in-out infinite;
  }

  #root > .min-h-screen::before {
    top: 7rem;
    left: -10rem;
    background: rgba(130, 13, 223, 0.22);
  }

  #root > .min-h-screen::after {
    right: -10rem;
    bottom: 8rem;
    background: rgba(0, 217, 146, 0.16);
    animation-delay: -8s;
  }

  header.sticky {
    border-color: hsl(var(--border) / 0.72);
    box-shadow: 0 1px 0 hsl(var(--foreground) / 0.03), 0 12px 36px hsl(240 40% 4% / 0.06);
  }

  header.sticky > div {
    min-height: 4.25rem;
  }

  main.max-w-7xl {
    width: 100%;
  }

  main.max-w-7xl > section:first-child {
    position: relative;
    overflow: hidden;
    padding: clamp(1.5rem, 4vw, 2.75rem);
    border: 1px solid hsl(var(--border) / 0.8);
    border-radius: calc(var(--radius) + 0.5rem);
    background:
      linear-gradient(135deg, hsl(var(--card) / 0.96), hsl(var(--card) / 0.78)),
      radial-gradient(circle at 78% 20%, hsl(var(--primary) / 0.13), transparent 44%);
    box-shadow:
      0 1px 0 hsl(var(--foreground) / 0.04),
      0 24px 70px hsl(240 40% 4% / 0.09);
  }

  main.max-w-7xl > section:first-child::after {
    content: "LOCAL-FIRST • OFFLINE • PRIVATE";
    display: inline-flex;
    margin-top: 1.25rem;
    padding: 0.42rem 0.7rem;
    border: 1px solid hsl(var(--primary) / 0.22);
    border-radius: 999px;
    background: hsl(var(--primary) / 0.07);
    color: hsl(var(--primary));
    font-size: 0.68rem;
    font-weight: 800;
    letter-spacing: 0.12em;
  }

  main.max-w-7xl > section:first-child h1 {
    max-width: 18ch;
    font-size: clamp(2rem, 5vw, 3.65rem);
    line-height: 0.98;
    letter-spacing: -0.045em;
    background: linear-gradient(105deg, hsl(var(--foreground)) 10%, hsl(var(--primary)) 105%);
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }

  main.max-w-7xl > section:first-child > p {
    max-width: 46rem;
    margin-top: 0.85rem;
    font-size: clamp(0.95rem, 1.5vw, 1.08rem);
    line-height: 1.7;
  }

  [data-testid="kpi-strip"] {
    animation: fade-in 0.45s 0.05s both;
  }

  [data-testid="upload-dropzone"] {
    position: relative;
    overflow: hidden;
    min-height: 15rem;
    border-width: 1.5px;
    border-color: hsl(var(--primary) / 0.35);
    background:
      linear-gradient(145deg, hsl(var(--card) / 0.94), hsl(var(--accent) / 0.72)),
      repeating-linear-gradient(135deg, transparent 0 12px, hsl(var(--primary) / 0.03) 12px 24px);
    box-shadow: inset 0 0 0 1px hsl(var(--primary) / 0.03);
    transition: transform 180ms ease, box-shadow 180ms ease, border-color 180ms ease, background 180ms ease;
  }

  [data-testid="upload-dropzone"]::before {
    content: "";
    position: absolute;
    inset: -40%;
    background: radial-gradient(circle, hsl(var(--primary) / 0.13), transparent 56%);
    transform: translate3d(-28%, -18%, 0);
    transition: transform 350ms ease;
    pointer-events: none;
  }

  [data-testid="upload-dropzone"]:hover {
    transform: translateY(-2px);
    border-color: hsl(var(--primary) / 0.68);
    box-shadow: 0 22px 55px hsl(var(--primary) / 0.12);
  }

  [data-testid="upload-dropzone"]:hover::before {
    transform: translate3d(5%, 3%, 0);
  }

  [data-testid="upload-dropzone"] svg {
    width: 2.35rem;
    height: 2.35rem;
    padding: 0.48rem;
    border-radius: 0.85rem;
    background: hsl(var(--primary) / 0.11);
    box-shadow: 0 0 0 7px hsl(var(--primary) / 0.045);
  }

  [data-testid="upload-dropzone"] .text-sm.font-semibold {
    font-size: 1rem;
  }

  main.max-w-7xl [class*="rounded-xl"],
  main.max-w-7xl [data-slot="card"] {
    transition: border-color 180ms ease, box-shadow 180ms ease, transform 180ms ease;
  }

  main.max-w-7xl [data-slot="card"]:hover {
    border-color: hsl(var(--primary) / 0.24);
    box-shadow: 0 14px 42px hsl(240 40% 4% / 0.075);
  }

  main.max-w-7xl table {
    border-collapse: separate;
    border-spacing: 0;
  }

  main.max-w-7xl thead tr {
    background: hsl(var(--muted) / 0.55);
  }

  main.max-w-7xl tbody tr {
    transition: background 150ms ease, transform 150ms ease;
  }

  main.max-w-7xl tbody tr:hover {
    background: hsl(var(--accent) / 0.5);
  }

  main.max-w-7xl input,
  main.max-w-7xl button {
    transition-duration: 160ms;
  }

  main.max-w-7xl button:not(:disabled):active {
    transform: translateY(1px) scale(0.99);
  }

  @media (max-width: 640px) {
    header.sticky > div {
      min-height: 3.75rem;
    }

    main.max-w-7xl {
      padding-top: 1rem;
      gap: 1rem;
    }

    main.max-w-7xl > section:first-child {
      padding: 1.35rem;
      border-radius: 1rem;
    }

    main.max-w-7xl > section:first-child h1 {
      font-size: 2.2rem;
    }

    [data-testid="upload-dropzone"] {
      min-height: 13rem;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      scroll-behavior: auto !important;
      animation-duration: 0.01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important;
    }
  }
}

```

### `frontend/src/App.css`

```css
/* SingleStore Report Sniffer v1 — Brand Theme */

:root {
  /* SingleStore Primary (singlestore.com/brand) */
  --ss-purple-500: #D199FF;
  --ss-purple-900: #360061;
  --ss-purple: #820DDF;
  /* Fills behind white text: Purple 700 keeps 6.8:1 in both themes. */
  --ss-purple-fill: #820DDF;
  --ss-purple-hover: #670AB7;
  --ss-purple-light: rgba(130, 13, 223, 0.08);
  --ss-purple-badge: rgba(130, 13, 223, 0.12);
  --ss-black: #000000;
  --ss-white: #FFFFFF;

  /* Neutrals */
  --ss-charcoal: #1A1A2E;
  --ss-dark-gray: #2D2D3A;
  --ss-mid-gray: #6B6B80;
  --ss-light-gray: #F2F2F7;
  --ss-divider: #E0E0E8;

  /* Semantic */
  --ss-success: #00C853;
  --ss-warning: #FF9800;
  --ss-critical: #F44336;
  --ss-info: #2979FF;
  --ss-teal: #00BCD4;

  /* Surface tokens (theme-aware; overridden in .dark) */
  --surface-bg: #F2F2F7;
  --surface-card: #FFFFFF;
  --surface-card-hover: #F7F7FA;
  --surface-elevated: #FFFFFF;
  --text-primary: #0F0F1A;
  --text-secondary: #6B6B80;
  --text-muted: #8A8AA0;
  --border-default: #E0E0E8;
  --border-strong: #C7C7D2;
  --header-bg: rgba(255, 255, 255, 0.85);
  --table-header-bg: #F4F4F8;
  --table-row-alt: rgba(242, 242, 247, 0.5);

  /* Semantic replacements for inline hardcoded hexes in components */
  --text-body: #525252;
  --text-body-light: #0F0F1A;
  --bg-node-card: #FFFFFF;
  --bg-zinc-50: #FAFAFA;
  --bg-zinc-100: #F4F4F5;
  --bg-zinc-200: #E4E4E7;
  --bg-zinc-800: #27272A;
  --bg-divider-gap: #F4F4F5;
  --divider-light: #F4F4F5;
  --green-bright: #00C853;
  --green-dark: #008C3A;
  --red-dark: #D32F2F;
  --red-bright: #F44336;
  --amber-dark: #F57C00;
  --amber-bright: #FF9800;
  --amber-light: #E65100;
  --yellow-warning: #FFC107;
  --lime-passing: #8BC34A;
}

html.dark {
  --surface-bg: #0B0B12;
  --surface-card: #14141C;
  --surface-card-hover: #1A1A24;
  --surface-elevated: #1A1A24;
  --text-primary: #F2F2F7;
  --text-secondary: #B8B3B0;
  --text-muted: #8B949E;
  --border-default: #2A2A36;
  --border-strong: #3D3A39;
  --ss-divider: #2A2A36;
  --ss-light-gray: #14141C;
  --ss-white: #14141C;
  --ss-black: #F2F2F7;
  --ss-charcoal: #050507;
  --ss-mid-gray: #B8B3B0;
  /* Purple 700 is ~2.7:1 on dark surfaces; Purple 500 is ~8.5:1. */
  --ss-purple: #D199FF;
  --ss-purple-hover: #E0B8FF;
  --ss-purple-light: rgba(130, 13, 223, 0.14);
  --header-bg: rgba(11, 11, 18, 0.85);
  --table-header-bg: #11111A;
  --table-row-alt: rgba(20, 20, 28, 0.6);
  --text-body: #B8B3B0;
  --text-body-light: #F2F2F7;
  --bg-node-card: #1A1A24;
  --bg-zinc-50: #14141C;
  --bg-zinc-100: #1A1A24;
  --bg-zinc-200: #2A2A36;
  --bg-zinc-800: #14141C;
  --bg-divider-gap: #1A1A24;
  --divider-light: #1A1A24;
}

* { box-sizing: border-box; }

body {
  font-family: 'Inter', 'Roboto', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  background: var(--ss-light-gray);
  color: var(--ss-black);
  margin: 0;
  -webkit-font-smoothing: antialiased;
}

code, pre, .font-mono {
  font-family: 'JetBrains Mono', 'Fira Code', 'Roboto Mono', monospace !important;
}

/* ─── Status Colors ──────────────────────────────────── */
.status-critical { color: var(--ss-critical); }
.status-warning { color: var(--ss-warning); }
.status-success { color: #008C3A; }
.status-info { color: var(--ss-info); }

/* ─── Badge Variants (pill-shaped, 15% opacity bg) ──── */
.badge-critical {
  background: rgba(244, 67, 54, 0.12);
  color: var(--ss-critical);
  border-radius: 4px;
}
.badge-warning {
  background: rgba(255, 152, 0, 0.12);
  color: #E65100;
  border-radius: 4px;
}
.badge-healthy {
  background: rgba(0, 200, 83, 0.12);
  color: #008C3A;
  border-radius: 4px;
}
.badge-info {
  background: rgba(41, 121, 255, 0.12);
  color: var(--ss-info);
  border-radius: 4px;
}

/* ─── Upload Dropzone ───────────────────────────────── */
.dropzone {
  border: 2px dashed var(--ss-divider);
  background: var(--ss-white);
  border-radius: 8px;
  transition: all 0.2s ease;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
}
.dropzone:hover, .dropzone.drag-over {
  border-color: var(--ss-purple);
  background: var(--ss-purple-light);
  box-shadow: 0 4px 16px rgba(130, 13, 223, 0.08);
}

/* ─── Log Severity ──────────────────────────────────── */
.log-error { color: #D32F2F !important; font-weight: 700; }
.log-warn { color: #F57C00 !important; font-weight: 700; }
.log-info { color: var(--ss-mid-gray); }
.log-fatal { color: #B71C1C !important; font-weight: 800; background: rgba(183, 28, 28, 0.08); }

.log-row-error {
  background-color: rgba(211, 47, 47, 0.06) !important;
  border-left: 4px solid #D32F2F !important;
}
.log-row-warn {
  background-color: rgba(245, 124, 0, 0.06) !important;
  border-left: 4px solid #F57C00 !important;
}
.log-row-fatal {
  background-color: rgba(183, 28, 28, 0.1) !important;
  border-left: 4px solid #B71C1C !important;
}
.log-row-info {
  border-left: 4px solid transparent;
}

/* ─── Progress Bar ──────────────────────────────────── */
.progress-bar {
  height: 6px;
  background: var(--ss-light-gray);
  border-radius: 3px;
  overflow: hidden;
}
.progress-fill {
  height: 100%;
  border-radius: 3px;
  transition: width 0.3s ease;
}

/* ─── Scrollbar ─────────────────────────────────────── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: var(--ss-light-gray); }
::-webkit-scrollbar-thumb { background: var(--ss-divider); border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: var(--ss-mid-gray); }

/* ─── Dense Table ───────────────────────────────────── */
.dense-table th {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--ss-mid-gray);
  background: var(--ss-light-gray);
  padding: 8px 12px;
  border-bottom: 1px solid var(--ss-divider);
  font-family: 'Inter', sans-serif;
  font-weight: 600;
}
.dense-table td {
  font-size: 13px;
  font-family: 'JetBrains Mono', monospace;
  padding: 6px 12px;
  border-bottom: 1px solid var(--ss-light-gray);
  color: var(--ss-black);
}
.dense-table tr:nth-child(even) td { background: rgba(242, 242, 247, 0.5); }
.dense-table tr:hover td { background: var(--ss-purple-light); }

/* ─── Sidebar Navigation ────────────────────────────── */
.sidebar {
  background: var(--ss-charcoal);
  color: var(--ss-white);
  width: clamp(196px, 18vw, 220px);
  min-height: 100vh;
  flex-shrink: 0;
}
.sidebar-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  font-size: 13px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.6);
  cursor: pointer;
  transition: all 0.15s ease;
  border-left: 3px solid transparent;
}
.sidebar-item:hover {
  color: var(--ss-white);
  background: var(--ss-dark-gray);
}
.sidebar-item.active {
  color: var(--ss-white);
  background: var(--ss-dark-gray);
  border-left-color: var(--ss-purple);
}

@media (max-width: 1280px) {
  .sidebar-item {
    gap: 8px;
    padding: 9px 12px;
    font-size: 12px;
  }
}

/* ─── Cards ─────────────────────────────────────────── */
.ss-card {
  background: var(--ss-white);
  border: 1px solid var(--ss-divider);
  border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06), 0 1px 2px rgba(0, 0, 0, 0.04);
}
.ss-card-header {
  padding: 12px 16px;
  border-bottom: 1px solid var(--ss-divider);
}

/* ─── Animations ────────────────────────────────────── */
@keyframes fadeIn {
  from { opacity: 0; transform: translateY(4px); }
  to { opacity: 1; transform: translateY(0); }
}
/* `backwards`, not `forwards`: see index.css — a retained transform traps fixed overlays. */
.animate-fade-in { animation: fadeIn 0.2s ease backwards; }

@keyframes shimmer {
  0% { background-position: -200% 0; }
  100% { background-position: 200% 0; }
}
.skeleton {
  background: linear-gradient(90deg, var(--ss-light-gray) 25%, var(--ss-purple-light) 50%, var(--ss-light-gray) 75%);
  background-size: 200% 100%;
  animation: shimmer 1.5s infinite;
  border-radius: 4px;
}

@keyframes pulse-dot {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}
.pulse-dot { animation: pulse-dot 1.5s ease-in-out infinite; }

/* ─── Buttons ───────────────────────────────────────── */
.btn-primary {
  background: var(--ss-purple);
  color: var(--ss-white);
  border: none;
  border-radius: 6px;
  padding: 8px 16px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}
.btn-primary:hover { background: var(--ss-purple-hover); }

.btn-secondary {
  background: var(--ss-white);
  color: var(--ss-purple);
  border: 1px solid var(--ss-purple);
  border-radius: 6px;
  padding: 8px 16px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.btn-secondary:hover { background: var(--ss-purple-light); }

/* ─── Severity Gauge Animation ─────────────────────── */
@keyframes gaugeFill {
  from { stroke-dashoffset: 251.2; }
  to { stroke-dashoffset: var(--gauge-offset, 0); }
}
.gauge-ring {
  animation: gaugeFill 1.2s cubic-bezier(0.4, 0, 0.2, 1) forwards;
}

@keyframes riskBarGrow {
  from { width: 0%; }
  to { width: var(--risk-width, 0%); }
}
.risk-bar-fill {
  animation: riskBarGrow 0.8s cubic-bezier(0.4, 0, 0.2, 1) forwards;
}

@keyframes gaugePulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.7; }
}
.gauge-pulse { animation: gaugePulse 2s ease-in-out infinite; }

/* ─── Dashboard utilities ───────────────────────────── */
.tabular-nums { font-variant-numeric: tabular-nums; font-feature-settings: "tnum"; }

.surface-card {
  background: var(--surface-card);
  border: 1px solid var(--border-default);
  border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.surface-card:hover {
  border-color: var(--border-strong);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
}

.kpi-card {
  background: var(--surface-card);
  border: 1px solid var(--border-default);
  border-radius: 8px;
  padding: 14px 16px;
  cursor: pointer;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.1s ease;
}
.kpi-card:hover {
  border-color: var(--ss-purple);
  box-shadow: 0 2px 8px rgba(130, 13, 223, 0.08);
}
.kpi-card.active {
  border-color: var(--ss-purple);
  box-shadow: 0 0 0 1px var(--ss-purple) inset, 0 2px 8px rgba(130, 13, 223, 0.1);
}

.chip {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11px; font-weight: 600;
  padding: 3px 9px; border-radius: 9999px;
  border: 1px solid var(--border-default);
  background: var(--surface-card);
  color: var(--text-secondary);
  cursor: pointer; user-select: none;
  transition: all 0.12s ease;
}
.chip:hover { border-color: var(--border-strong); color: var(--text-primary); }
.chip.active {
  background: var(--ss-purple-fill);
  border-color: var(--ss-purple-fill);
  color: #fff;
}

.icon-btn {
  display: inline-flex; align-items: center; justify-content: center;
  width: 32px; height: 32px;
  border-radius: 6px;
  border: 1px solid var(--border-default);
  background: var(--surface-card);
  color: var(--text-secondary);
  cursor: pointer;
  transition: all 0.12s ease;
}
.icon-btn:hover { color: var(--text-primary); border-color: var(--border-strong); }

/* Diagnostic text should be selectable and copyable (Cmd/Ctrl+C, context menu). */
body, #root, .App, pre, code, .font-mono, [data-copyable="true"] {
  user-select: text;
  -webkit-user-select: text;
}

input, textarea, [contenteditable="true"] {
  user-select: text;
  -webkit-user-select: text;
}

.chip, .icon-btn, button:not([role="switch"]) {
  user-select: none;
}

/* App-wide surface override so utility 'bg-white' surfaces honor dark mode */
html.dark body { background: var(--surface-bg); color: var(--text-primary); }
html.dark .ss-card {
  background: var(--surface-card);
  border-color: var(--border-default);
  box-shadow: none;
}
html.dark .dropzone {
  background: var(--surface-card);
  border-color: var(--border-strong);
}
html.dark .dropzone:hover, html.dark .dropzone.drag-over {
  background: rgba(130, 13, 223, 0.08);
}
html.dark .dense-table th { background: var(--table-header-bg); color: var(--text-muted); border-bottom-color: var(--border-default); }
html.dark .dense-table td { color: var(--text-primary); border-bottom-color: var(--border-default); }
html.dark .dense-table tr:nth-child(even) td { background: var(--table-row-alt); }
html.dark .dense-table tr:hover td { background: rgba(130, 13, 223, 0.10); }
html.dark .progress-bar { background: var(--border-default); }
html.dark ::-webkit-scrollbar-track { background: var(--surface-card); }
html.dark ::-webkit-scrollbar-thumb { background: var(--border-strong); }

/* ─── Dark-mode overrides for hardcoded Tailwind utilities ─
   These remap common light-only utilities used by dashboard
   tab components (NodeHealth, StorageDistribution, etc.)
   so we don't have to touch every component file. */
html.dark .bg-white       { background-color: var(--surface-card) !important; }
html.dark .bg-zinc-50,
html.dark .bg-gray-50,
html.dark .bg-zinc-100,
html.dark .bg-gray-100    { background-color: var(--surface-card-hover) !important; }
html.dark .bg-zinc-200,
html.dark .bg-gray-200    { background-color: var(--border-default) !important; }
html.dark .bg-purple-50,
html.dark .bg-purple-50\/30,
html.dark .bg-purple-50\/40,
html.dark .hover\:bg-purple-50:hover { background-color: var(--ss-purple-light) !important; }
html.dark .border-purple-100 { border-color: rgba(209, 153, 255, 0.25) !important; }
html.dark .bg-zinc-800,
html.dark .bg-gray-800    { background-color: #2A2A36 !important; }

html.dark .text-zinc-400,
html.dark .text-gray-400  { color: var(--text-muted) !important; }
html.dark .text-zinc-500,
html.dark .text-gray-500,
html.dark .text-zinc-600,
html.dark .text-gray-600  { color: var(--text-secondary) !important; }
html.dark .text-zinc-700,
html.dark .text-gray-700,
html.dark .text-zinc-800,
html.dark .text-gray-800,
html.dark .text-zinc-900,
html.dark .text-gray-900  { color: var(--text-primary) !important; }

html.dark .border-zinc-200,
html.dark .border-gray-200,
html.dark .border-zinc-100,
html.dark .border-gray-100 { border-color: var(--border-default) !important; }

html.dark .hover\:bg-zinc-100:hover,
html.dark .hover\:bg-gray-100:hover { background-color: var(--surface-card-hover) !important; }
html.dark .hover\:bg-red-50:hover   { background-color: rgba(244, 67, 54, 0.12) !important; }
html.dark .hover\:text-red-500:hover { color: #FB565B !important; }

/* divide colors used as 1px gap dividers should match border */
html.dark .divide-y > * + *,
html.dark [class*="divide-zinc"] > * + *,
html.dark [class*="divide-gray"] > * + * { border-color: var(--border-default) !important; }

/* ─── VS Code host (data-s2rs-host) — editor / sidebar surfaces (DESIGN.md: system-native, technical) ─ */
html.dark[data-s2rs-host="vscode"] {
  --surface-bg: #1e1e1e;
  --surface-card: #252526;
  --surface-card-hover: #2a2d2e;
  --surface-elevated: #2d2d30;
  --text-primary: #cccccc;
  --text-secondary: #858585;
  --text-muted: #6a6a6a;
  --border-default: #3e3e42;
  --border-strong: #474747;
  --header-bg: #323233;
  --table-header-bg: #252526;
  --table-row-alt: rgba(255, 255, 255, 0.04);
  --ss-light-gray: #1e1e1e;
  --ss-white: #252526;
  --ss-black: #cccccc;
  --ss-charcoal: #252526;
  --ss-dark-gray: #2a2d2e;
  --ss-mid-gray: #858585;
  --ss-divider: #3e3e42;
  --ss-purple-light: rgba(0, 120, 212, 0.14);
  --ss-purple-badge: rgba(0, 120, 212, 0.2);
}

html.dark[data-s2rs-host="vscode"] .sidebar-item.active {
  border-left-color: #0078d4;
}

html.dark[data-s2rs-host="vscode"] .kpi-card:hover {
  border-color: #474747;
}

html.dark[data-s2rs-host="vscode"] .kpi-card.active {
  border-color: #0078d4;
  box-shadow: 0 0 0 1px rgba(0, 120, 212, 0.45) inset;
}

html.dark[data-s2rs-host="vscode"] .chip.active {
  background: #094771;
  border-color: #0078d4;
  color: #fff;
}

html.dark[data-s2rs-host="vscode"] .dropzone:hover,
html.dark[data-s2rs-host="vscode"] .dropzone.drag-over {
  border-color: #0078d4;
  background: rgba(0, 120, 212, 0.12);
}

html.dark[data-s2rs-host="vscode"][data-s2rs-vscode-theme="hcDark"] {
  --border-default: #6fc3df;
  --border-strong: #6fc3df;
  --text-primary: #ffffff;
}

```

### `frontend/src/hooks/useTheme.ts`

```ts
import { useEffect, useState, useCallback } from "react";

type Theme = "light" | "dark" | "system";

const STORAGE_KEY = "s2rs.theme";

function getInitialTheme(): Theme {
  if (typeof window === "undefined") return "light";
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") return stored;
  } catch (_) {
    /* ignore */
  }
  return "system";
}

function applyTheme(theme: Theme) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const resolved = theme === "system"
    ? window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"
    : theme;
  if (resolved === "dark") {
    root.classList.add("dark");
    root.setAttribute("data-theme", "dark");
  } else {
    root.classList.remove("dark");
    root.setAttribute("data-theme", "light");
  }
}

export interface UseThemeReturn {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  toggle: () => void;
  isDark: boolean;
}

export function useTheme(): UseThemeReturn {
  const [theme, setTheme] = useState<Theme>(() => getInitialTheme());

  useEffect(() => {
    applyTheme(theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch (_) {
      /* ignore */
    }
  }, [theme]);

  useEffect(() => {
    if (theme !== "system" || !window.matchMedia) return undefined;
    const query = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme("system");
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [theme]);

  const toggle = useCallback(() => {
    setTheme((t) => t === "system" ? "light" : t === "light" ? "dark" : "system");
  }, []);

  const isDark = theme === "dark" || (
    theme === "system" && typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches
  );
  return { theme, setTheme, toggle, isDark };
}

```

