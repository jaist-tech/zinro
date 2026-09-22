# ZINRO tabletop design QA

final result: passed

## Visual truth and evidence

- Selected reference: `design-preview/assets/design-1.png` (1487 × 1058 pixels).
- Browser: Playwright Chromium, authorized by the user in this conversation.
- Desktop CSS viewport: 1488 × 1056, deviceScaleFactor 1.
- Primary comparison: reference and `docs/screenshots/desktop-discussion.png` were opened
  together in the same comparison input, in the discussion state with the human turn active.
  The full-page implementation capture is 1488 × 1081; the extra 25 pixels are page/footer
  extent, not density scaling. Both images were judged at native 1× scale. The 1-pixel source
  width difference does not affect component comparisons.
- Focused comparison: `docs/screenshots/discussion-detail.png` (386 × 902) was opened
  alongside the full reference to inspect message type, rhythm, input and submit states.
- Other evidence: `desktop-idle.png` (1488 × 1056), `desktop-result.png` (1488 × 1081),
  `mobile-night.png` (390 × 1463), `mobile-result.png` (390 × 1396).
  Mobile viewport was 390 × 844; full-page screenshots show the vertical stacked flow.
  Horizontal overflow was also checked at 360 pixels with English selected.

## Findings and resolved iterations

1. [P2, resolved] An initial duplicated room background produced a horizontal seam between
   the heading and table. Replaced this with a single continuous desktop scene. The final
   desktop comparison shows a continuous window/bookshelf/table composition.
2. [P2, resolved] Initial identical/small seat portraits weakened differentiation and hierarchy.
   Generated five independent bronze portraits, enlarged desktop portraits to 112 pixels,
   and enlarged center cards to 100 pixels. Final discussion screenshot shows all five seats,
   the human marker and active speaker ring without overlaps.
3. [P2, resolved] The latest message could remain below the visible conversation area when
   the action form changed height. Deferred bottom-follow scrolling until after layout;
   final focused capture includes the complete newest speech above the composer.
4. [P2, resolved] Full-page mobile captures exposed the offscreen keyboard skip link.
   Added visibility control while preserving keyboard-focus visibility. The final mobile
   night screenshot has no floating overlay or obscured seat.
5. [P2, resolved] Chinese model output could mix Japanese with Chinese. Added native-language
   instructions, a role-name glossary, and output-language validation. Final real-model
   evidence contains Chinese and English final speech, with explicit localized fallback
   after failed validation. Chinese conversation quality remains model-dependent (see below).

No remaining actionable P0/P1/P2 findings for the Japanese-first release.

## Five fidelity surfaces

- **Typography:** gold serif display hierarchy follows the reference. Japanese headings use
  system Mincho/Noto Serif CJK fallbacks, UI uses system/Noto Sans CJK. Body conversation
  text is 14 pixels with 1.85 line height; small supporting labels are deliberately secondary.
  Japanese, Chinese and English layouts were exercised, including narrow English navigation.
- **Spacing/layout:** preserved the left table/right conversation structure, top stage tracker,
  private identity below the table and gold send action. The conversation starts higher and
  the private card spans the table width to accommodate real prompts and translated content.
  These are functional adaptations rather than a pixel-identical raster recreation. On mobile
  the scene and conversation stack; actions are brought into view when a game begins.
- **Colors/tokens:** navy surfaces, slate borders, warm gold accents and cool muted labels
  match the chosen direction. Current phase and speaker have gold emphasis; form errors have
  a separate rose tone. The input has a visible border and keyboard focus ring.
- **Images:** actual generated room, moon card back and bronze portraits are placed in the UI.
  Portraits are cropped as medallions rather than freestanding cutout sculptures; this avoids
  implying role information and allows stable responsive positioning. Individual artwork is
  not a clickable screenshot. WebP encoding preserves dimensions and lowers the seven-asset
  payload to about 1.8 MB. Bootstrap Icons are vendored, not hand-drawn replacements.
- **Copy/content:** source concept was Chinese; implementation intentionally defaults to
  Japanese as requested. All interface keys exist in ja/zh/en. Ordinary narrator prompts,
  role names and common private facts are translated. Extension rules, archived text and
  unrecognized engine strings remain original Japanese, explicitly disclosed in settings.

## Functional evidence

- 63 Python tests passed, including the existing 53 and 10 new API/locale cases.
- 5 Playwright scenarios passed: Japanese night/discussion/vote/reveal/history; save/resume;
  complete locale dictionaries and persisted switching; mobile complete game and overflow;
  actionable connection failure retaining inputs. The main scenario checks browser errors
  and reloads while awaiting human speech. No browser JavaScript errors were reported.
- Real Japanese vLLM game: full browser-driven run, 5 speeches, 15 model calls, no failures,
  retries or fallbacks; about 32 seconds of wall time. Evidence: `docs/real-smoke.json` and
  `docs/screenshots/real-discussion.png`, `real-result.png` (captured before final visual polish).
- Real Chinese and English vLLM games completed after language validation changes:
  `docs/language-smoke.json`. Chinese required 6 retries and 2 fallback utterances; English
  required 1 retry and no fallbacks. This validates flow, not strategic strength of the model.
- HTTP check to `http://150.65.120.41:7862/` returned 200; socket bound to 0.0.0.0:7862.

## Implementation checklist

- [x] Real session/event API and persistent engine snapshots.
- [x] Night action, streaming discussion, confirmable vote, reveal, history and resume.
- [x] Human-private card, hide toggle, no hidden table in the API, stale-input protection.
- [x] Japanese default, zh/en interface dictionaries and selectable conversation language.
- [x] Desktop/mobile, focus outlines, dialogs, reduced motion and escaped model text.
- [x] Actual assets, local icon/font delivery, compressed images.
- [x] Automated API/browser tests, real-model smoke tests and local preview running.

## Follow-up polish and scope

- P3: Custom transparent sculpture cutouts could further resemble the concept's figurines;
  current bronze medallions intentionally provide reliable edges at small viewport sizes.
- This is a single-process local game UI with shared history, matching the original project.
  It is not an authenticated multi-user service.
- Full translation of every extension ruleset and old archive text is a later locale-catalog
  expansion. Chinese speech can use traditional characters or fallback sentences depending
  on the model; the interface dictionary itself is simplified Chinese.
