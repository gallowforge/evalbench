# Evalbench identity

**One idea:** the cheapest model that clears your bar, with the proof.

## The product

- **Look:** an editorial scorecard. Paper and ink, like a printed results sheet: warm paper (`#f3f0e8`), sheets ruled with hairlines and one heavy ink rule at the top, ink type (`#17181c`).
- **Colour, 60/30/10:** paper dominant, ink for type, and two accents spent like money: azure (`#2457f0`) only on what can be clicked and on the A side of a pair, scorecard red (`#d23c2a`) only for the judge's marks, the bar's failures and misses. Model colours come from a validated categorical order and are always labelled by name.
- **Type:** Schibsted Grotesk for everything you read, Zilla Slab for the verdict, the scores and the A and B letters, set large. JetBrains Mono only for code.
- **Voice:** fair and sharp. Short sentences, plain verbs, and an answer before the evidence: "Use Orion Mini.", "No model is good enough yet.", "Before you ship it", "Would the answer hold?"
- **Signature details:**
  - The home page is a sentence. It names the model to use, what it costs, and what the most accurate one would cost instead.
  - The bar is a line you drag across the chart, and the sentence follows it.
  - Every model gets one line on the sheet, with the bar ruled between the ones that clear it and the ones that do not, and the plain reason each lost.
  - Judging deals two tasting cards with big A and B letters, a paper-form rubric, tick boxes for problems, a seven-stop verdict scale the judge circles in red, and a ruled "Why?" field.
  - When a judge finishes a queue, the cards turn over and reveal who wrote what.
  - The mark: two cards, one face down in azure, one turned up and ticked in red.

## The README images

- **Straight captures:** every image is the running demo build as it is on screen, in the app's dark theme for dark readers and its light theme for light ones. Nothing is drawn on top, lifted out, tilted or composited.
- **The frame:** the only processing is what GitHub needs. Corners are rounded (10 CSS pixels on a desktop capture, 28 on a phone), a one-pixel hairline in GitHub's own border colour (`#30363d` dark, `#d0d7de` light) is drawn on the edge, and everything outside is transparent. Desktop captures are taken at twice the CSS size and the phone at three times, and saved as lossless WebP.
- **The set:** the verdict (the hero), the evidence under it, the judging screen with a finished verdict on the refund example, the judges' ratings with their ranges, and the verdict on a phone. Each is a whole section of a real page with the page's own gutters, never a cropped detail.
- **Fixed moment:** the demo's clock stands at the moment its sample data was captured and its dice are seeded, so every build photographs the same screens.
- **Social preview:** `social.png`, 1280 by 640. The paper colour flat, the mark and the name, the promise in Schibsted Grotesk, and one straight capture of the verdict's headline. It reads at 500 pixels wide.
- **Source:** `make shots` runs `docs/readme/src/shots.mjs`, which serves the static demo, captures every image in both themes and writes them to `docs/readme/`.
