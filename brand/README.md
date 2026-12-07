# Energy360 brand

The logo is **ENER + buta + Y360**: the buta (Azerbaijani paisley) takes the place of the G.
Full rules, with every example drawn on the real files: `energy360-logobook.pdf` (12 pages).

## Folders

| Folder | What | Formats |
|---|---|---|
| `logo/` | The wordmark. `dark` = for dark backgrounds, `light` = for light, `white`/`black` = one colour. `small-*` = the Simple buta, for logos under 420 px wide. | SVG; PNG at 1200/2400 px wide (small: 400/800) |
| `symbol/` | The buta alone, for square spaces only. `simple-*` = Simple cut. `badge` = night tile + solid buta (favicon). | SVG; PNG at 512/1024 px tall (simple: 128/256) |
| `app-icon/` | Square full-bleed (iOS/Android round it), rounded (slides, docs), maskable (Android, 80 % safe zone), Apple touch icon. | SVG, PNG |
| `favicon/` | `favicon.ico` (16, 32, 48), `favicon.svg`, PNG 16–64. | ICO, SVG, PNG |
| `social/` | Open Graph / Twitter card 1200×630 (the facade is the demo building's real analysis), avatar 400. | PNG |
| `source/` | `energy360-buta-master-illustrator.svg`: the hand-edited master (layers: outline, teardrop, petals, dots). `energy360-buta-layers.svg`: same, no background. | SVG |

All logo SVGs have the letters converted to outlines: no font needed.

## Three cuts by size

| Cut | Use when | Drawing |
|---|---|---|
| Full | buta ≥ 64 px tall, logo ≥ 420 px wide, print ≥ 120 mm | outline, teardrop, petals, dot ring |
| Simple | buta 20–63 px, logo 130–420 px, print 25–120 mm | outline thickened to the letters' stem weight (109 vs 113 font units), teardrop |
| Badge | 16–48 px (favicon, tab, notification) | night tile, solid buta, teardrop |

Screen thresholds were checked on a 16–96 px ladder; print sizes are a recommendation.

## Construction

- Buta height = cap height × 1.3 (1716 / 1320 font units, 1 em = 2000), centred on the letters' mid-line: 198 units above and below.
- R→buta and buta→Y = 410 units, the same as the gaps between E, N, E, R.
- Letters: League Spartan Light (300), tracking 0.06 em, kerned with HarfBuzz.
- Clear space: one cap height (x) on every side; buta alone: ¼ of its height.

## Colours (Xəzər)

| Name | HEX | Role | Contrast |
|---|---|---|---|
| Gecə (night) | `#08141A` | dark background | |
| Panel | `#0E1E26` | cards, icon tile | |
| Krem | `#E6F0F2` | letters on dark | 16.1:1 on night |
| Aqua | `#7CC7D9` | buta outline on dark | 9.8:1 |
| Mərcan | `#FF6F59` | teardrop, petals, dots; in the app = waste only | 6.8:1 |
| Dəniz dumanı | `#E6EEEE` | light background | |
| Dərin aqua | `#22778B` | buta outline on light | 4.4:1 |
| Tünd mərcan | `#C8442F` | teardrop on light | 4.1:1 |

Don't put the logo on mərcan (white logo only 2.7:1) or on aqua (the outline disappears).

## In the app

`web/app/favicon.ico`, `icon.svg`, `apple-icon.png`, `opengraph-image.png`, `twitter-image.png`, `manifest.ts`, `public/icons/*`,
and `web/components/Logo.tsx` (the Simple wordmark, colours from `--buta` and `--mercan`) all come from this folder.

## Credits

- Buta: redrawn from "Paisley muster 01" by Buta.az, public domain (Wikimedia Commons).
- League Spartan: The League of Moveable Type, SIL Open Font License.
