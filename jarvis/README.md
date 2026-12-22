# J.A.R.V.I.S.

A free, voice-driven personal assistant for Windows. It runs on your own laptop and talks with a British voice. It can:

- **Answer questions** and **help with schoolwork**, step by step.
- **Write essays** and save them as Word documents.
- **Make pictures**, and **narrated story videos** (a slideshow with zooms and fades, not AI video footage).
- **Open apps and websites**: "open Spotify", "open BBC Bitesize", "search YouTube for lofi".
- **Look things up live**: news, weather, scores.
- **Remember you** between days: "remember I do A-level physics". You can also say "forget that I…".

It costs nothing. The thinking is done by Google Gemini's free allowance. The voice is Microsoft's free neural voice ("Ryan").

## Install (once)

1. On GitHub, click **Code → Download ZIP**, then unzip it somewhere, e.g. `Documents\jarvis`.
2. Double-click **`setup.bat`**.
   - If Python isn't installed, it installs it, then asks you to run `setup.bat` again.
   - If Windows shows "Windows protected your PC", click **More info → Run anyway**.
3. A **JARVIS** shortcut appears on your desktop.

## First start

1. Double-click **JARVIS** on the desktop.
2. Get your free key: go to <https://aistudio.google.com/apikey>, sign in with a Google account, click **Create API key**, and copy it.
3. Paste the key into JARVIS and click **Save**.
4. Click the glowing circle (or press **Ctrl+Space**) and talk. When Edge asks, click **Allow** for the microphone.

## Using it

| Do this | Say or type |
|---|---|
| Ask anything | "Why is the sky blue?" |
| Homework help | "Walk me through solving 3x² + 5x − 2 = 0" |
| Essay | "Write a 600-word essay on the causes of World War One" |
| Picture | "Make me a picture of a castle on a cliff at sunset" |
| Video | "Make a short video explaining the water cycle" |
| Apps / sites | "Open Spotify" / "Open bbc.co.uk/bitesize" |
| Memory | "Remember my favourite subject is chemistry" |

- **Esc** stops him talking.
- **New chat** clears the screen. He still remembers the facts you've told him.
- Your essays, pictures and videos are saved in **Documents\JARVIS**.
- Closing the window stops JARVIS about 15 seconds later.

## If something goes wrong

- **"I've used up today's free allowance"**: Google's free daily limit is used up. It resets the next day.
- **No voice**: the Microsoft voice needs internet. Without it he falls back to Windows' built-in voice.
- **Something else**: start him with **`JARVIS.bat`** instead. That shows a console window with the error messages.

## For the curious

`run.py` starts a small local web server (`jarvis/server.py`) and opens it as an Edge app window. `jarvis/brain.py` talks to Gemini and can call tools (`jarvis/toolbox.py`). Replies are spoken one sentence at a time while the rest is still being written, so he answers quickly. Run the tests with `pytest`.

## Browser edition (for laptops that block installing programs)

If your laptop won't run `setup.bat` (for example a school laptop that says "blocked by group policy"), use **`browser/dist/jarvis.html`** instead:

1. Download `jarvis.html`.
2. Open it in Chrome: double-click it, or drag it into a Chrome window.
3. Paste your free Gemini key when it asks.

Nothing is installed. Your key and memories stay in that browser.

Extras in the browser edition:
- **📎 Homework photos:** attach a photo, screenshot or PDF (or paste / drag it in) and ask "check my answers".
- **👂 Hands-free:** turn it on and just say "Jarvis, …" from across the room. It ignores other talk.
- **■ Stop:** while JARVIS is answering, the send button becomes a stop button.
- Web searches show their sources as links. What's different: the voice is Chrome's own ("Google UK English Male"), apps open only if they have link shortcuts (Spotify, Word, Teams, Settings…), essays download as `.doc`, and videos are silent slideshows with captions. Source is in `browser/src`; run `npm test` in `browser/` to rebuild and test it.
