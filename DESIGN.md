# Design System: QECS Industrial Energy & SCADA Cockpit

## 1. Visual Theme & Atmosphere
A precision Swiss-industrial telemetry interface engineered for 24/7 factory energy management, Modbus/PLC supervision, and SCADA process monitoring.
- **Density:** Cockpit Dense (8/10) — information-rich without visual clutter, structured by crisp hairline grids and negative space.
- **Variance:** Controlled Asymmetric (5/10) — disciplined operational hierarchy where primary KPI telemetry and live charts command attention, while utility controls recede cleanly.
- **Motion:** Restrained Tactile CSS (5/10) — hardware-accelerated `transform` and `opacity` transitions with crisp spring-like deceleration (`cubic-bezier(0.22, 1, 0.36, 1)`), subtle live telemetry pulse indicators, and full `prefers-reduced-motion` compliance.
- **Zero-Build Constraint:** 100% native HTML/CSS/JS with local system typography only. Zero external URLs, CDN fonts, or CSS `@import`.

## 2. Color Palette & Roles (Synced with Stitch "Graphite Telemetry Cockpit")

### Light Mode (Daylight Control Room — Default)
- **Mineral Canvas** (`#F2F5F7`) — Primary viewport background, low-glare industrial paper neutral
- **Instrument White** (`#FFFFFF`) — Primary elevated panel, KPI card, and data table surface
- **Recessed Alloy** (`#EBF0F3`) — Secondary surface, inset table headers, filter wells, and code/telemetry trays
- **Elevated Alloy** (`#E2E9EE`) — Hover and subtle inset surfaces
- **Graphite Ink** (`#131920`) — Primary headings, KPI figures, and high-contrast labels (never pure `#000000`)
- **Steel Slate** (`#44515E`) — Secondary body copy, form labels, and metadata
- **Muted Gauge** (`#667584`) — Captions, timestamps, axis labels, and inactive icons
- **Hairline Border** (`#DCE3E8`) — 1px structural dividers and card borders
- **Strong Rule** (`#C2CDD6`) — Interactive control borders and focused divider accents
- **Control Rail Dark** (`#11161D`) — Left fixed navigation rail surface with `rgba(6, 182, 212, 0.12)` active pill and 3px `#06B6D4` left accent bar
- **Signal Cyan** (`#0E7490`) — Single primary brand accent (saturation < 80%) for primary CTAs, active navigation accents, chart primary series, and focus rings
- **Signal Cyan Hover** (`#0B5D74`) — Active/hover state for primary buttons
- **Signal Cyan Tint** (`rgba(14, 116, 144, 0.10)`) — Subtle active badges and focus wash

### Dark Mode (Night Shift & Factory Wallboard)
- **Obsidian Slate** (`#0F141B`) — Primary dark canvas (never pure `#000000`)
- **Console Panel** (`#171C23`) — Primary card and table surface
- **Recessed Rack** (`#0D1218`) — Recessed table headers, inputs, and telemetry trays
- **Elevated Rack** (`#222933`) — Hover surfaces, active chips, and modals
- **Porcelain Ink** (`#DEE2ED`) — Primary text and KPI figures
- **Cool Silver** (`#B0BDC8`) — Secondary text and labels
- **Dim Readout** (`#7C8B98`) — Muted captions and gridlines
- **Dark Hairline** (`#232C37`) — 1px structural borders (`#354252` strong)
- **Telemetry Cyan** (`#06B6D4` / hover `#22D3EE`) — Single dark-mode accent for active telemetry, primary series, and focus rings

### ISA-101 Operational Status Semantics
- **Normal / Online:** `#0F766E` / `#10B981` (Dark: `#34D399`) with 12% soft wash and 30% semantic border
- **Warning / Attention:** `#B45309` (Dark: `#FBBF24`) with 12% soft wash and 30% semantic border
- **Fault / Alarm:** `#B91C1C` (Dark: `#F87171`) with 12% soft wash and 30% semantic border

## 3. Typography Rules
- **Display & UI Sans:** `-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif` — Tight tracking (`-0.025em`) on page titles and card headers; hierarchy driven by weight (`600`/`700`) and luminance contrast rather than oversized fonts.
- **Telemetry Mono (Mandatory for Numbers):** `ui-monospace, "SFMono-Regular", Menlo, Monaco, Consolas, "Liberation Mono", monospace` with `font-variant-numeric: tabular-nums` — Applied to every KPI figure, energy kWh reading, electricity cost, timestamp, Modbus register, table numeric cell, and chart axis tick.
- **Banned:** `Inter`, generic serif fonts (`Times New Roman`, `Georgia`, `Garamond`), external webfont imports.

## 4. Component Stylings
- **Sidebar Navigation Rail:** Fixed 236px deep graphite rail (`#141A1E`) with crisp brand header, uppercase section rhythm, 3px left emerald indicator bar on active route, subtle surface lift on hover, and compact telemetry footer (data mode badge + version readout).
- **Sticky Topbar:** Translucent frosted control bar (`backdrop-filter: blur(12px)`) with bold view title on the left and grouped segmented utility actions (Wallboard mode, Theme switch, Language switch, Logout) on the right.
- **KPI Telemetry Cards:** Crisp 1px bordered panels (`border-radius: 8px`) with subtle top status hairline accent, uppercase muted metric label, large tabular-monospace primary readout, and restrained micro-elevation shadow (`0 1px 2px rgba(20,24,27,0.04), 0 4px 12px rgba(20,24,27,0.03)`).
- **Data Tables:** Recessed header band (`#EBF0EE` / `#1D252C`), crisp 1px horizontal rules (no noisy vertical grid lines), subtle row hover highlight, and right-aligned tabular monospace numbers.
- **Buttons & Controls:** Flat precision geometry, no neon outer glow, tactile `transform: translateY(-1px)` hover / `translateY(0)` active feedback, crisp 2px focus ring in Signal Emerald, preserving exact control box heights and 44px mobile touch targets.
- **Charts (Inline SVG):** Clean horizontal dashed gridlines, Signal Emerald primary line with soft vertical gradient area fill, crisp tabular-mono axis labels, and responsive local horizontal scroll on narrow viewports.
- **Dialogs & AI Copilot Drawer:** Native `<dialog>` with subtle dimmed backdrop blur, refined header/footer separation; floating AI read-only assistant drawer styled as a docked engineering copilot panel with clean message bubbles and prompt chips.
- **SCADA Process Canvas (`scada.css`):** Unified color tokens with main dark/light cockpit while keeping ISA-101 high-contrast piping, equipment status lamps, and 3D asset framing crystal clear.

## 5. Layout Principles
- Asymmetric desktop shell: `236px` fixed navigation rail + flexible main canvas (`max-width: 1400px` centered).
- CSS Grid for KPI strips, chart grids, and form layouts — zero fragile float or `calc()` percentage hacks.
- Wallboard mode (`html[data-board="1"]`): Hides sidebar and chrome, amplifies KPI readouts and charts for 1080p/4K factory displays with subtle anti-burn-in pixel shift.
- Responsive breakpoints: `<= 1100px` compact grid, `<= 860px` sidebar collapses to horizontal top navigation strip, `<= 560px` single-column cards, 44px minimum touch targets, and local horizontal scroll on wide tables/SVG charts.

## 6. Anti-Patterns (Strictly Forbidden)
- No AI purple/blue neon gradients or glowing drop shadows.
- No pure black (`#000000`) backgrounds.
- No emojis in UI chrome or labels.
- No external URLs, CDN scripts, Google Fonts, or CSS `@import`.
- No fabricated metrics or fake uptime badges.
- No breaking of existing DOM IDs, `nav button` selectors, `data-i18n` attributes, or `control_box_snapshot.json` dimensions.
