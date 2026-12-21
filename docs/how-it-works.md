# How Pip Forest works

Godot draws the woodland and handles buttons and keys. A Python service on
`127.0.0.1:8765` runs speech recognition, command interpretation, vision and
the physical simulation. Both processes run on the same computer.

## What goes to Raon?

The head camera feeds a local detector. Python turns its boxes into animal
names, directions and approximate ground positions. Codex has no role in
gameplay. The camera runs without calling any language model.

In Raon mode the service sends a typed sentence or Whisper transcript through
Zoicode, along with the command rules, landmark names and latest camera summary.
This includes labels, detection scores and box coordinates when available.
Raon Mini returns one proposed action. Local code checks it and handles every
step of walking and stopping. Raw images and audio stay on the computer.
In local mode the built-in phrase matcher handles the sentence instead.

## Follow one instruction

Suppose you say “Move towards a rabbit.”

1. **Listen.** While you hold Talk, the service records a short audio clip.
   Whisper transcribes it on the CPU. A typed instruction skips this step.
2. **Look.** Godot renders a small image from the robot's head. A local detector
   finds animals in the pixels. The service estimates where their feet touch
   the floor using the camera pose and the bottom of each box.
3. **Choose an action.** The local interpreter matches one supported phrase.
   In Raon mode, Zoicode asks Raon Mini for a single JSON command. The service
   checks the action, target, speed and duration. A rabbit must be visible
   before an approach can start.
4. **Walk.** Each control tick steers toward the estimated position. The
   walking policy chooses 14 joint targets. MuJoCo calculates how the motors,
   feet, gravity and ground interact. The robot aims to stop about 0.65 m
   from the estimated target. Measured distance varies with the camera view.
5. **Watch.** Godot receives the positions and rotations of 15 moving bodies
   over a WebSocket. It smooths movement between updates. Both shells follow
   these same body poses. Switching shells leaves the sensor in place.

## System diagram

```mermaid
flowchart TB
    subgraph Godot["Godot client · forest viewer"]
        UI["Text box and Talk button<br/>Stop and Reset"]
        Cam["Robot head camera<br/>320 × 240 grayscale"]
        View["Robot model + forest<br/>100 × 100 m"]
    end

    subgraph Service["Python service · 127.0.0.1:8765"]
        Mic["Microphone capture"]
        Whisper["Whisper tiny<br/>speech → text"]
        Vision["Pip woodland detector<br/>~1 frame/s"]
        Scene["Scene description<br/>rabbit · fox · deer"]
        Raon["Local phrases or Raon Mini<br/>text → one intent"]
        Validate["Intent validator<br/>type and range checks"]
        Runtime["Command runtime<br/>timers · routes · approach<br/>obstacle look-ahead"]
        Adapter["Command adapter<br/>5 fitted settings"]
        Policy["Walking policy<br/>velstand.onnx · 50 Hz"]
        Physics["MuJoCo + BAM motors<br/>shared tree trunks"]
    end

    UI -- "/voice/start, /voice/stop" --> Mic
    UI -- "/command (typed text)" --> Raon
    Mic --> Whisper --> Raon
    Cam -- "/vision/frame (PGM)" --> Vision --> Scene
    Scene -- "fresh labels and description" --> Raon
    Raon --> Validate --> Runtime
    Scene -- "estimated target position" --> Runtime
    Runtime -- "vx, vy, yaw" --> Adapter --> Policy
    Policy -- "joint targets" --> Physics
    Physics -- "joint & body state" --> Policy
    Physics -- "/ws link transforms, 50 Hz" --> View
    UI -- "/stop (bypasses Raon)" --> Runtime
```

## What keeps it responsive

- Only the physics thread steps MuJoCo. Its 20 ms loop continues while speech,
  camera inference or a remote model is busy. The camera worker holds at most
  one waiting image. Newer frames replace queued ones. Godot likewise uses the
  newest complete pose when several updates arrive together.
- The inset previews up to 15 frames a second. About once a second, the viewer
  waits for the [normal draw](https://docs.godotengine.org/en/stable/classes/class_renderingserver.html#class-renderingserver-signal-frame-post-draw)
  and reads a 320 × 240 image. The service receives one lossless intensity byte
  per pixel as binary PGM in a base64 JSON field. A hidden window that stops
  drawing can request a fallback draw. Camera images stay on loopback.
- A stop, reset or newer instruction invalidates earlier work. A late reply
  cannot resume an old walk. Turning off the camera stops a visual approach.
  The last viewer disconnect also stops movement and cancels recording.
- The service checks a new detection against the previous estimated position.
  A missing target or observation older than 3.5 seconds ends the approach.
  It never reads animal coordinates to steer. The offline scorer uses known
  positions only to measure the final distance.
- Landmark routes use A* on a half-metre grid. Before motion, the controller
  looks up nearby trunks in a spatial index and checks four positions up to
  0.75 seconds ahead. A stop is issued near a trunk or the forest edge.

This design suits one local demo. A useful way to evaluate it is to measure
both response delays and the age of the observations used for control.
Related reading includes
[Asynchronous Fast-Slow Vision-Language-Action Policies](https://arxiv.org/abs/2512.20188)
and [Towards Streaming Perception](https://arxiv.org/abs/2005.10420).
These papers describe related ideas. The demo uses its own controller.

## Command limits

Use one action at a time. Local mode accepts forward or backward walks,
left or right turns, named destinations, approaches and stops. Timed phrases
take seconds written as a number or as one through ten. Add “slowly” after
the walking direction for a slower walk. Try “go home” or “approach the fox”.

Raon can also interpret curved walks and languages such as Korean. Try
“앞으로 3초 동안 걸어가”. The game asks for a single action. A validator
rejects malformed replies, unknown targets, extra fields and out-of-range
values. A language model can still misunderstand a valid sentence. Use
**Stop** whenever the result differs from what you intended.

Timed walks and turns default to five seconds. Destination and animal commands
allow up to 60 seconds. Speeds are approximate. The limits are 0.30 m/s
forward, 0.25 m/s backward and 1 rad/s for a turn. Precise distances, angles,
side steps, jumps and sequences are outside the supported controls. Try a
destination again if the timer expires. Animals and decorations are visual
scenery. Only the ground and tree trunks have physical contact geometry.

## Local interface

To run the two processes separately, start the service in one terminal and
Godot in another. Import the assets once after setup.

```bash
uv run microduck serve --local
```

```bash
godot --headless --path godot --editor --import
godot --path godot
```

Use a third terminal to send `uv run microduck say "turn left for two seconds"`,
`uv run microduck stop` or `uv run microduck reset`. For a visual preview without
a service, run `godot --path godot -- --preview` after importing.

| Method | Routes |
| --- | --- |
| GET | `/health`, `/state`, `/vision` |
| POST | `/command`, `/stop`, `/reset`, `/voice/start`, `/voice/stop`, `/voice` |
| POST | `/vision/control`, `/vision/frame` |
| WebSocket | `/ws` for poses, command status and detections |

Keep the service on loopback. It has no user authentication. Native local
programs can submit commands, start the microphone and use a configured model.
The service checks Host, rejects browser Origin headers and limits upload
sizes. Only use a trusted computer, trusted command input and a trusted
Zoicode installation. Do not forward the port or expose it as a network service.
Zoicode is a general coding agent. The command prompt asks for JSON without tool
use, and the service validates the answer. These instructions are not a sandbox.
See [WebSocket origin checks](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html),
[FastAPI WebSockets](https://fastapi.tiangolo.com/advanced/websockets/) and
[Python worker threads](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread).

## Troubleshooting

- **Controls hidden** can be reversed with **Esc**, **F10** or the
  **Show controls** button. **Enter** brings the command box back and starts
  editing. The box stays ready after sending so letters in the next sentence
  cannot trigger shortcuts. Press **Esc** to use shortcuts again.
- **Offline preview** means the service is absent or reconnecting. Launch
  `uv run microduck demo --local` for movement. If port 8765 is occupied by
  your existing simulation, open only the Godot viewer.
- **Robot missing** means setup or import has not finished. Run
  `uv run microduck setup`, then start `demo` again. Use
  `uv run microduck doctor` to check local dependencies.
- **Raon unavailable** can mean Zoicode needs a key or an updated model ID.
  Use `zoicode --setup` in a terminal. The game invokes non-interactive mode,
  so it cannot prompt for a key. Restart with `--local` for offline controls.
- **Camera waiting** usually clears after the first scan. Press **V** to
  enable the camera. Orbiting the spectator view does not turn the robot.
- **Microphone unavailable** can indicate missing PortAudio, missing FFmpeg
  with PulseAudio, or missing OS permission. Typed commands still work.
  Logs stay under `artifacts/logs/`. Avoid publishing logs or transcripts.
