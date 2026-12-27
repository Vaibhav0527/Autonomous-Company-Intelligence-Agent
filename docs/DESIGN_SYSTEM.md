# LeadScope — Design System

## 1. Visual Direction

LeadScope is designed as **editorial research software**: calm, authoritative, and information-dense without visual noise. Inspired by muted interior architecture and high-craft print publications, it treats company intelligence as a structured dossier rather than a generic SaaS dashboard.

## 2. Color Palette

| Token | Name | Hex | Role |
| :--- | :--- | :--- | :--- |
| `--ls-ivory` | Warm Ivory | `#F8F5F2` | Primary canvas background |
| `--ls-sand` | Soft Sand | `#E7DDD1` | Elevated panels, subtle callouts, table headers |
| `--ls-charcoal` | Charcoal | `#24332F` | Primary body text, strong hairlines |
| `--ls-muted` | Muted Grey | `#687772` | Secondary labels, metadata, captions |
| `--ls-forest` | Deep Forest | `#304D45` | Primary editorial headings, active states, positive indicators |
| `--ls-sage` | Sage Green | `#81998E` | Subtle accents, progress bars, secondary badges |
| `--ls-teal` | Dark Teal | `#203E45` | Interactive controls, primary buttons, focus rings |
| `--ls-rose` | Dusty Rose | `#D2B6B3` | Soft warning states, unavailable/partial indicators |

### Contrast & Accessibility
- Primary text (`#24332F`) on Warm Ivory (`#F8F5F2`) exceeds WCAG AAA contrast.
- Interactive Dark Teal (`#203E45`) and Deep Forest (`#304D45`) with Warm Ivory text meet WCAG AA/AAA standards.
- Status states pair color with explicit text labels (never color alone).

## 3. Typography

- **Editorial Headings (`--ls-font-serif`)**: `Instrument Serif` — used for page titles, company names, and major section headers (`h1`–`h3`).
- **Interface & Body (`--ls-font-sans`)**: `DM Sans` — used for navigation, descriptions, company overviews, and form controls.
- **Technical Data (`--ls-font-mono`)**: `IBM Plex Mono` — used for domains, URLs, confidence scores, token counts, timestamps, and error codes.

## 4. Layout & Surface Rules

- **Asymmetrical Editorial Grid**: Generous left/right margins, clear typographic hierarchy, and intentional whitespace.
- **Thin Hairline Borders**: `1px` borders (`rgba(36, 51, 47, 0.14)`) instead of heavy drop shadows or stacked cards.
- **Restrained Radii**: `2px`–`4px` (`--ls-radius-sm`, `--ls-radius-md`); avoid oversized pill/card rounding.
- **Restrained Motion**: Subtle opacity/translate transitions via Framer Motion (`150ms`–`250ms` ease-out); no bouncy or distracting animations.

## 5. Explicit Anti-Patterns

- No neon gradients or dark-mode cyber aesthetics
- No glassmorphism (`backdrop-filter: blur`)
- No emoji icons in UI chrome (use crisp `lucide-react` strokes)
- No decorative fake charts, sparklines, or vanity metrics
- No excessive nested cards
