# JARVIS — personal AI assistant for a Windows Surface

## Intent
A JARVIS-style assistant the user talks to on their Microsoft Surface: answers
questions, helps with schoolwork, writes essays, makes pictures and short
videos, opens apps and websites, and remembers them between days. It must cost
nothing to run beyond what the user already has.

## Goals
- Talk to it by voice (mic button or Ctrl+Space) or by typing; it answers out
  loud quickly, starting to speak before the full reply is written.
- Voice: a free British male neural voice (Microsoft Edge "Ryan"), calm and
  polished. Not a clone of any real actor.
- Conversation memory across sessions, plus a list of facts about the user it
  can add to and forget on request.
- Schoolwork: step-by-step explanations; essays saved as Word files.
- Images; "story videos" (script + 4–6 images + narration, stitched to MP4 with
  slow zooms and fades).
- Open apps ("open Spotify") and websites/searches.
- Live web answers (news, weather) via Gemini's Google Search tool.

## Non-goals / anti-goals
- No paid services. Nothing that needs a card. If a free allowance runs out it
  says so plainly instead of failing silently.
- No real AI video footage (nothing free offers it).
- Never deletes files or runs arbitrary commands.

## Constraints
- Runs on Windows 10/11 (Surface). Built and tested on Linux in the cloud with
  the AI faked out; user runs a one-time setup on the Surface.
- Only one key: a free Google AI Studio (Gemini) API key.

## Approaches considered
1. **All Google Gemini (free tier) — picked by user ("no more payments").**
   One free key for chat, search and (where the free tier allows) images.
2. Claude + Google — better writing, but Claude has no free tier. Rejected: cost.
3. Fully local models — free but slow and weak on a laptop, no video. Rejected.

## How it's built (builder's calls)
- Python backend (aiohttp) serving a local web UI; launcher opens it as an Edge
  app window (`msedge --app=`), falling back to the default browser. Edge ships
  with Windows, so no extra UI toolkit is needed, and the UI is testable here.
- Speech-in: the browser's built-in speech recognition (free in Edge).
- Speech-out: `edge-tts` (free, no key). Reply text is streamed and cut into
  sentences; each sentence is synthesised and queued for playback while later
  ones are still generating. Browser speech is the fallback if offline.
- Brain: `google-genai` `generate_content_stream` with function calling.
  The model is picked automatically from a preference list of free Flash models
  and falls back to the next on "not found"/"quota" errors.
- Images: Gemini image model; fallback to a free no-key image service.
- Video: ffmpeg (bundled via `imageio-ffmpeg`) with zoompan + crossfades.
- Memory: SQLite file in `Documents\JARVIS\memory.db` (messages + facts). Recent
  turns plus all facts go into each request.
- Outputs saved under `Documents\JARVIS\` (Essays, Images, Videos).
- Apps: known names/URIs (spotify:, ms-settings:, calc) then a Start-menu
  shortcut search; websites via the default browser.
- Setup: `setup.bat` installs Python via winget if missing, makes a venv,
  installs packages, asks for the key, creates a desktop shortcut.
- Code lives in its own repo, separate from ATLAS.
