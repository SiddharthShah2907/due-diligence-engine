# JARVIS — browser edition (for a locked-down school laptop)

## Why
The Surface is school-managed: group policy blocks running downloaded programs
and .bat files. The user asked for a version that runs in **Chrome** with
nothing to install. We do not try to get around the school's policy.

## What the user gets
One file, `jarvis.html`. Open it in Chrome (double-click or drag into Chrome).
- Same look: glowing arc-reactor circle, chat beside it, Ctrl+Space / click to talk.
- Voice in: Chrome's built-in speech recognition.
- Voice out: the browser's own voices, spoken sentence by sentence as the reply
  streams. Chrome: "Google UK English Male". (The Microsoft "Ryan" voice is Edge-only.)
- Brain: Gemini free tier, called directly from the page (Google allows this —
  verified CORS for `Origin: null`). Key stored in the browser only.
- Memory: last 30 messages + facts, kept in the browser (localStorage).
- Essays: downloaded as a Word-openable `.doc`.
- Pictures: Gemini image model, fallback free no-key service.
- Videos: picture slideshow with zooms, fades and captions, recorded in the
  page to a `.webm` file. **No spoken narration** (pages can't record their own voice).
- Websites: opened in a new tab; if Chrome blocks the pop-up, a button appears.
- Apps: only those with link shortcuts (Spotify, Word, Settings…); Chrome asks
  "Open app?" each time; button fallback.
- Live web answers via Gemini's Google Search tool.

## Approaches
1. **Single self-contained HTML file — picked.** Nothing to install or host; works
   from Downloads via file://.
2. Hosted web page (GitHub Pages) — needs a public repo; rejected for now.
3. Chrome extension — likely also blocked by school policy; rejected.

## Constraints
- No build step, no external libraries/CDNs (school filters may block them).
- Free only. Errors (quota, bad key, offline) are said plainly.
- Tests: Playwright drives the real page in Chromium with Gemini mocked via
  request interception.
