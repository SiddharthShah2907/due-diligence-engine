# Fjordline

A browser jet racer: you against five rivals, two laps, three courses cut through eroded mountains above a rolling sea.
It is separate from ATLAS and shares no code with it.

**Run it:** open `index.html` in a desktop browser with WebGL 2, or serve the folder (`python3 -m http.server -d jet-racer`).
There is no build step. three.js r159 is vendored in `vendor/` and used for buffers, matrices and render targets. All shading is hand-written GLSL.

| Action | Keyboard | Gamepad |
|---|---|---|
| Steer | Arrows or WASD (up climbs; tick *Invert pitch* to swap) | Left stick |
| Boost | Shift or Space | A or right trigger |
| Airbrake, tighter turns | Ctrl or X | B or left trigger |
| Camera / Pause / Mute | C / P or Esc / M | |

Touch screens get an on-screen stick and buttons. Flying within 48 m of the ground or sea refills boost; missing a gate empties it.

## How it is put together

| File | Contents |
|---|---|
| `js/course.js` | Course definitions (line, sun, clouds, grade) and arc-length sampling |
| `js/flight.js` | Flight model, rivals, gates, laps. No rendering, tested in Node |
| `js/world.js` | One-time GPU bakes: erosion-noise heightmap, sun-shadow map, atmosphere, noise volumes |
| `js/surfaces.js` | Terrain and sea (morphing quadtree), PBR terrain layers, Gerstner waves, instanced forest |
| `js/jet.js`, `js/fx.js` | Procedural jets with clear-coat paint, gates, afterburners, vapour, spray |
| `js/post.js` | Volumetric clouds and mist, temporal filter, aerial perspective, motion blur, bloom, grade, FXAA |
| `js/hud.js`, `js/audio.js`, `js/main.js` | Display, synthesised sound, input, camera and frame loop |

To add a course, append an entry to `J.COURSES`. The terrain bake carves a valley along whatever line you draw.
Points near 60-100 m altitude become sea-level fjords and higher ones become passes. Keep separate legs at least 700 m apart.

**Tests:** `node --test jet-racer/tests/logic.test.js`
