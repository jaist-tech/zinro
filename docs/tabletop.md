# ZINRO tabletop

## Design and flow

Selected visual: `design-preview/assets/design-1.png`. Midnight navy, antique gold,
serif headings, a perspective felt table, physical card backs, sculpted seat portraits,
and a separate, readable conversation panel. Japanese is the source locale.

The journey is: configure connection and roles → receive private card → night action →
seat-ordered discussion → choose and confirm a vote → reveal → review or play again.
Waiting, empty, streaming, input, error, paused, and finished states have explicit UI.
The same flow stacks vertically on mobile; entering a game brings its action into view.

## Boundaries

- `web/server.py`: FastAPI adapter around `Session`. A worker thread advances the engine
  to its next prompt while the browser polls a UI-safe event snapshot. Per-room locks,
  server-issued cookies, and prompt revisions prevent cross-room inputs and double replies.
  Game payloads never contain the hidden engine table; role reveals are human-private until
  the engine's public Reveal event. History details are withheld for unfinished games.
- `web/static/state.js`: pure event reducer. New rules continue to use the common engine
  event contract. Hidden cards are not inferred from deck contents.
- `web/static/app.js`: DOM interactions, networking, dialogs, and rendering. Model text is
  inserted as escaped text, never evaluated as HTML. A failed reply leaves the typed draft.
- `web/static/i18n.js`: complete ja/zh/en interface dictionaries, role labels, and an adapter
  for deterministic game messages. Unknown extension messages fall back to original Japanese.
  User/AI speech is not silently translated or rewritten when changing the interface language.
- `zinro.config.Settings.language`: conversation language, saved with the game. Prompts and
  the language guard support ja/zh/en; canonical rule IDs and JSON choice values do not change.
- `web/static/style.css`: shared colors and typography, desktop/mobile layout, focus rings,
  reduced-motion support, and card transforms. No frontend build is needed to run the UI.

To extend the UI, add an engine event to the reducer and render its public fields. Add
new locale keys to all three dictionaries; the browser test rejects missing translations.
New rulesets remain registered in `zinro/rules/__init__.py`; the settings form discovers them.

## Assets

The seven individual images were generated with the built-in Image Gen tool from the selected
visual target. WebP delivery copies preserve the artwork and reduce total image transfer to
approximately 1.8 MB. Source PNGs remain in the local generated-image archive.

- `web/static/assets/table-room.webp`: empty midnight blue felt table, antique gold rim,
  candlelit bookshelves and moonlit arched window; no text, cards or figures.
- `web/static/assets/card-back.webp`: single front-facing navy card back, thin gold border,
  moon and radial star ornament; no text.
- `web/static/assets/portrait.webp`: hooded bronze bust, anonymous seat token.
- `web/static/assets/portrait-a.webp`: long-haired woman in bronze.
- `web/static/assets/portrait-b.webp`: short-haired young man in bronze.
- `web/static/assets/portrait-c.webp`: bearded man in bronze.
- `web/static/assets/portrait-d.webp`: woman with braided updo in bronze.

Portrait prompt direction: square centered classical bronze bust on a deep navy background,
left warm gold candlelight, right cool moonlight, no text or role-identifying symbol. Each
portrait is cosmetic and never indicates the player's assigned role.

Icons: vendored [Bootstrap Icons 1.13.1](https://icons.getbootstrap.com/), MIT; license is in
`web/static/vendor/bootstrap-icons-LICENSE.txt`. Runtime needs no third-party CDN.

## Operational scope

One uvicorn worker; browser sessions are held in memory while game snapshots persist on disk.
After a server restart, use History to resume a saved game. This inherits the project's local
single-user/shared-history model; it is not an authenticated multi-tenant service. The API
limits rooms to 128 and validates reply choices, seed/round types, and history identifiers.
Settings are saved locally without API keys. An unfinished game's history does not reveal its cards.
A stopped in-flight LLM call finishes at the next engine boundary, then the room can be resumed.

`python -m web.server` defaults to 0.0.0.0:7862. `ZINRO_LOG_DIR` can isolate testing or another
instance. Legacy Gradio and CLI entry points remain available.

## Model picker follow-up

Model discovery follows the legacy 7860 UI. Opening settings automatically loads the current
connection's models. Switching to Ollama loads local models and prefers the default model when
available. Switching to Custom API always selects Gemini's OpenAI-compatible endpoint and
`gemini-3.5-flash-lite`, as requested. It does not probe local vLLM or send a Gemini request
on provider selection. vLLM remains available by explicitly entering its endpoint.
Editing the endpoint refreshes candidates when the field is committed.

An explicit connection refresh preserves manual model IDs. Provider/endpoint/credential changes
invalidate old candidates and in-flight responses cannot overwrite the new connection. The selector
also offers manual entry for servers without model discovery. Five focused discovery tests and the
locale completeness test pass. Read-only browser verification on the live server found six Ollama
models during earlier verification. Current Gemini defaults are verified with mocked requests; no paid API call is made.
