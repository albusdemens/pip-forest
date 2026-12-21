# Checks and measured results

These are local measurements on Linux with Python 3.12, Godot 4.7.2,
OpenGL Compatibility and Intel integrated graphics. Results vary by machine.
The display was capped at 60 FPS. All movement below took place in simulation.

## Results

| Check | Observation |
| --- | --- |
| Follow view at 1440 × 900 | 60.0 FPS, 16.78 ms 95th-percentile frame time |
| Overview at 1440 × 900 | 60.0 FPS, 16.77 ms 95th-percentile frame time |
| Head camera off at 1440 × 900 | 60.0 FPS, 16.77 ms 95th-percentile frame time |
| Motion with the Pip shell and camera | 60.0 FPS across a 36-second measurement window |
| Camera-guided approach | 2.52 m to 0.84 m from the rabbit in 16.73 s, 18 fresh observations, upright at every sample |
| Camera inference while approaching | 11.7 ms median, new observations roughly every second |
| Camera fixtures | Both animals detected in the opening view, all three species recognized, no detections in three empty scenes and three blank images |
| Simulated gait | 30 of 30 release trials upright, 20 s per trial, three surface friction levels |
| Walking accuracy | Mean absolute error 0.030 m/s in linear speed and 0.246 rad/s in turn rate |
| Synthetic speech | Two successful walk, turn and stop runs after calibration. Five seconds of walking covered 0.56–0.57 m |
| Hosted command | One synthetic rabbit command via Zoicode 0.1.1 and Raon-1 Mini returned the expected approach intent in 2.55 s |

Each stationary graphics run excluded two warm-up seconds and measured
900 frames in about 15 seconds. Both camera-enabled runs submitted 17 scans
and needed no forced captures. In the earlier build the original follow
view drew about 20.2 million primitives per frame with the camera active.
In the updated build the measured peak was 1.92 million. The camera now
waits for a normal draw and sends raw grayscale intensities without PNG
compression. These timings describe the measured runs, including the frame cap.

For the short-turn check, 40 initial and 56 follow-up simulations compared
two-second turns from rest and after walking. At the old 0.50 left-turn input,
several trials barely rotated after a walk. With default inputs +0.55 left
and −0.50 right, median turns in the follow-up were about 1.22 and 1.29
radians respectively. The two live synthetic speech runs turned left by
1.16 and 1.22 radians and came to rest.

The movement and speech checks used the local phrase interpreter. The hosted
test checked only command interpretation. It exposed a short timeout for
an approach. The prompt and missing-duration default were subsequently updated
and tested locally. Real speech, other hardware and other Raon prompts can
produce different results. Scores on rendered fixtures do not measure accuracy
in a real forest.

## Reproduce the checks

Run setup first. The shell and input check runs without connecting to a live
service. The graphical command needs a display.

```bash
uv sync --locked
uv run microduck setup
uv run microduck prepare-vision
uv run pytest -q
uv run ruff check src tests scripts
uv run python scripts/vision_evaluate.py
godot --headless --path godot --editor --import
godot --headless --path godot --script res://tests/smoke.gd -- --preview
```

For the live tests, run `uv run microduck serve --local` in one terminal.
Run the voice check without a viewer. It generates speech with the system
eSpeak NG library and sends a temporary WAV to Whisper. It does not record you.

```bash
uv run microduck prepare-voice
uv run python scripts/validate_demo.py
```

For the camera test, open `godot --path godot -- --pip` in another terminal.
Leave the head camera on. Run `uv run python scripts/validate_vision.py`
in a third terminal. The test resets the robot and takes control until it
stops. It reads known rabbit coordinates only to score the result.

For frame timings, close that viewer, reset the running service and run

```bash
uv run microduck reset
godot --path godot -- --capture-after=17 --screenshot=/tmp/pip-follow.png
godot --path godot -- --capture-after=17 --screenshot=/tmp/pip-wide.png --overview
godot --path godot -- --capture-after=17 --screenshot=/tmp/pip-off.png --no-camera
```

Each capture writes a JSON timing file beside the screenshot. See the
[walking evaluation](robot-and-training.md) for the 30-trial check.
The optional `scripts/validate_commands.py` suite uses real API calls in its
language tests and can move a running demo. Check provider limits first.
Keep local reports, speech samples and sessions out of Git.
