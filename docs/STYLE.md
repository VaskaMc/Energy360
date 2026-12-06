# Design rules: Sentinel

Sibling of CH4NGES ("Cinematic") and ODLAR: same discipline, its own subject. A control-room
instrument for one building's meter, not a SaaS template.

## Audit of v1 (what made it look generated)

| v1 | Why it reads as AI | v2 |
|---|---|---|
| ⚡ emoji in a blue rounded square as the logo | emoji-as-identity, default "app icon" tile | typeset wordmark, no icon |
| White rounded cards, every section boxed, 12 px radius | the shadcn/Tailwind default; nothing has hierarchy | square edges, 1 px hairlines, sections separated by rules and space, tables instead of cards |
| Row of four KPI tiles with a coloured left border | the most recognisable AI-dashboard pattern | one sentence-sized headline figure, figures set in a spec-sheet strip |
| Saturated blue everywhere (buttons, bars, logo, tags) | "primary colour" with no meaning | graphite UI chrome; blue only for measured energy, red only for waste |
| Inter/system font, bold 26 px numbers | default stack | Plex Sans light for titles, Plex Mono tabular for every number |
| Emoji in content (📄 🔧 ⚠ ● ✓) | chat-bot texture | words, or hairline glyphs drawn in CSS |
| Pills and chips (`etibar: yüksək`, `z = 72.8`) | badge soup | text in a fixed column; confidence as a 3-step hairline meter |
| Taglines with " · " (`Kölgə bina · israf imzaları · …`) | generated-copy cadence | one plain kicker line |
| "AI enerji analitiki" badge, "Claude · alətlərlə" pill | selling the AI instead of the result | panel called "Sual" (Question); provenance in small type under each answer |
| Fake stepper during the request (`● Kölgə bina modeli öyrədilir`) | theatre; the steps are timed, not real | one honest line: file name, rows read, elapsed seconds |
| Recharts defaults: legend boxes, soft fills, rounded tooltip with shadow | library look | hand-drawn SVG: hairline grid, 1.5 px lines, direct labels, square tooltip |
| Centered empty-state hero with a slogan | landing-page reflex inside a tool | the empty state is the instrument at rest: drop zone + what the file must contain |
| Light grey page, white panels | default | warm paper and graphite like an engineering printout; colour only for data |

## Rules

- **Type.** IBM Plex Sans: titles 300, body 400, labels 500 in spaced capitals (11 px, 0.18em).
  IBM Plex Mono for every number, date and unit, tabular. Fonts ship with the app (offline).
- **Colour: "grid paper".** Paper `#f3f1ec`, panel `#fbfaf7`, graphite ink `#16181b`, hairline ink at 12 %.
  Two data colours with fixed meanings: **measured** electric blue `#1f4fd1` (actual consumption) and
  **waste** signal red `#d6342c` (energy above the shadow building, nothing else). The shadow building is
  drawn as a dashed graphite line. Dark variant: graphite `#111315`, blue `#6f8cf5`, red `#f2554b`.
  Both pairs pass the palette validator (CVD ΔE ≥ 24, contrast ≥ 3:1). Status words carry their own
  colour and never appear as colour alone.
- **Surfaces.** No radius, no shadows, no gradients, no glass, no emoji. Panels are regions separated by
  hairlines; tables are the default container.
- **Buttons.** Hairline frame, spaced capitals, fills on hover. One solid plate per screen at most.
- **Charts.** SVG drawn by hand: 1 px grid, 1.5 px series, direct labels, no legend boxes when two
  labels fit on the line. Tooltip is a square hairline box in mono.
- **Copy.** Azerbaijani, plain, specific. Numbers over adjectives. No "AI-powered", no slogans in the tool.
- **Honesty.** Synthetic or estimated values say so next to the value ("təxmini", "replay").
- **Themes.** Paper is the default (bright halls, projectors, print); graphite night is a user choice. Check both.
