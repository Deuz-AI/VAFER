# The VAFER cover

Nine beveled plates form the V, one per skill. The [Three.js scene](index.html) uses a custom shader for the reflections and a fixed star field behind three orbits.

![VAFER 3D cover](poster.webp)

## Explore the model

Open `docs/artwork/index.html` from a local checkout in a WebGL 2 browser. Drag to turn the V. Focus the canvas and press **Space** to pause or resume. Reduced motion starts the scene paused.

The viewer loads Three.js 0.180.0 from jsDelivr and falls back to the poster when offline. The [project README](../../README.md) embeds the rendered [six-second loop](vafer.webp) and [still frame](poster.webp) directly. Reading it requires no JavaScript.

## Render the loop

Open `index.html?render` to disable real-time playback and enable frame capture. For frame `i` from 0 through 119, call `window.renderFrame(i / 120)` and save the canvas as a PNG, starting with `frames/000.png`. Omit the duplicate endpoint. Resize the first frame to 1440 × 486 for the poster. The loop uses 20 frames per second.

```sh
ffmpeg -framerate 20 -i frames/%03d.png -vf scale=1280:432:flags=lanczos -c:v libwebp_anim -quality 80 -compression_level 6 -loop 0 vafer.webp
```
