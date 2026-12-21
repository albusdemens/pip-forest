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
| Motion with the Pip shell and camera | 59.98 FPS over 26 seconds, 16.76 ms 95th-percentile frame time |
| Camera-guided approach | 2.52 m to 0.84 m from the rabbit in 17.64 s, 19 fresh observations, upright at every sample |
| Camera inference while approaching | 3.8 ms median, new observations roughly every second |
| Camera fixtures | Both animals detected in the opening view, all three species recognized, no detections in three empty scenes and three blank images |
| Simulated gait | 30 of 30 release trials upright, 20 s per trial, three surface friction levels |
| Walking accuracy | Mean absolute error 0.030 m/s in linear speed and 0.246 rad/s in turn rate |
| Local speech and movement | The five-second walk covered 0.69 m. The robot turned left, then stopped |
| Raon Mini path plans | Two different requests produced a 15° and a 30° left turn followed by path tracking, in 3.44 s and 3.29 s respectively |
| Raon Mini voice plan | Whisper and Raon took 4.37 s. The robot visited the clearing, waited two seconds and returned within 0.23 m of home in 38.82 s |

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

## Checking movement plans

We made three new hosted requests to Raon Mini through Zoicode. The first
included a typo. The second ran through the service and the real-time simulator.
The third used synthetic speech through Whisper and ran the entire trip in
the simulator. No test used a real microphone. These are individual examples.
Other wording, speech or hardware can produce different results.

We also ran the two returned path plans locally in MuJoCo with eight sets of
starting conditions each. The trials included opposite headings, starting
positions off the trail and three friction levels. We ran these again after
adjusting the turn measurement to include the feet. All 16 trials finished
upright. Both plans covered about 8 m from the default start in 60 seconds
of path following. The viewer check replayed a saved model reply to verify
the command bar and route display without another hosted call.

Straight walks now correct heading and lateral drift. The controller uses
short periods of movement when an input is too small for the walking policy
to initiate a step. Tests check forward and backward distance, low-speed
movement, turns across ±180°, plan cancellation and path tracking.
The detector tests measure performance on rendered scenes only.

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
