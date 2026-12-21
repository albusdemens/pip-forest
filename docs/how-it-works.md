# How Pip Forest works

Godot draws the woodland and handles buttons and keys. A Python service on
`127.0.0.1:8765` runs speech recognition, command interpretation, vision and
the physical simulation. Both processes run on the same computer.

## What goes to Raon?

The head camera feeds a local detector. Python turns its boxes into animal
names, directions and approximate ground positions. Codex has no role in
gameplay. The camera runs without calling any language model.

In Raon mode the service sends a typed sentence or Whisper transcript through
Zoicode, together with the movement rules and a snapshot of the simulation.
That snapshot includes the robot's position and heading, the distance and
turn to each landmark, nearby path directions and the latest camera summary.
Camera observations include visible labels, scores and box coordinates.
Raw images and audio stay on the computer.

Raon Mini chooses up to six steps in one reply. The game sends the original
wording to the model, except for immediate stop words. There is no table of
sentences or prewritten trips in Raon mode. Local mode is a separate offline
option with a small phrase matcher for single actions.

## How does the robot follow a path?

The forest map contains the path's centerline. Both the minimap and the robot
use it. The robot gets its position from the simulator, so this is map-assisted
navigation. It does not have to identify the trail from pixels. The map given
to Raon omits animal locations.

For a request like “Turn left and follow the path”, Raon can choose a relative
turn and a path. Python measures the turn as the feet and body rotate. When
that step ends, the navigator finds the nearest point on the path from the
new pose. It can join from either side and follow either direction. If the
request leaves the direction open, the robot chooses the one closest to its
current heading. The controller keeps adjusting its steps to stay on the curve.

“Go to the trail” visits the point labeled **Trail**. “Follow the path” keeps
walking along the curve for up to a minute. The gold line previews the next
part of the route. The command bar shows the step number and next action.
Joining the path counts toward the time limit. If time runs out before the
robot gets there, it stops and cancels the remaining steps.

## Follow one instruction

Suppose you say “Move towards a rabbit.”

1. **Listen.** While you hold Talk, the service records a short audio clip.
   Whisper transcribes it on the CPU. A typed instruction skips this step.
2. **Look.** Godot renders a small image from the robot's head. A local detector
   finds animals in the pixels. The service estimates where their feet touch
   the floor using the camera pose and the bottom of each box.
3. **Choose an action.** The service checks every action, target, speed
   and duration before it starts. A rabbit must be visible when the model
   plans the approach and when that step starts.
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
        Map["Forest map + robot pose"]
        Raon["Local phrase or Raon Mini<br/>text → movement plan"]
        Validate["Check every step<br/>targets, types and limits"]
        Runtime["Run one step at a time<br/>measure motion and steer"]
        Adapter["Command adapter<br/>5 fitted settings"]
        Policy["Walking policy<br/>velstand.onnx · 50 Hz"]
        Physics["MuJoCo + BAM motors<br/>shared tree trunks"]
    end

    UI -- "/voice/start, /voice/stop" --> Mic
    UI -- "/command (typed text)" --> Raon
    Mic --> Whisper --> Raon
    Cam -- "/vision/frame (PGM)" --> Vision --> Scene
    Scene -- "fresh labels and description" --> Raon
    Map -- "directions and distances" --> Raon
    Map -- "paths and obstacles" --> Runtime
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

Local mode accepts one action at a time. Use forward or backward walks,
left or right turns, named destinations, approaches and stops. Timed phrases
take seconds written as a number or as one through ten. Add “slowly” after
the walking direction for a slower walk. Try “go home” or “approach the fox”.

Raon accepts free wording and languages such as Korean. Try “앞으로 3초 동안 걸어가”.
It can combine walks, turns, visits to landmarks, approaches to visible
animals, path following, waits and stops. A request can include distances,
angles or durations. The robot estimates distance from its displacement and
angle from its body and feet. Foot slip, balance and stopping can change the
result. It cannot jump, sidestep or perform arbitrary actions.

Each step has a 60-second limit. Walks can request up to 15 m, turns up to
one revolution. Some destinations and distances take longer than one step
allows. Speed requests are limited to 0.30 m/s forward, 0.25 m/s backward
and 1 rad/s for a turn. At low speeds the walking policy may need brief
bursts of movement. Animals and decorations are visual scenery.

The service rejects a malformed plan in full. It cancels the remaining steps
on a missed goal, lost visual target, obstacle, fall, reset, new instruction
or last viewer disconnect. Turning the camera off cancels any plan that still
needs vision. Raon can misunderstand an instruction. Check the status line
and use **Stop** if the plan differs from what you meant.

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

The command response includes the first action in `intent` and the full plan
in `steps`. During motion, `/state` and `/ws` report the current `intent`,
`plan_step`, `plan_length`, `next_action` and a short `route` preview.
`command_remaining` is the time limit left on the current step.
`steps` in a state update counts physics ticks.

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
