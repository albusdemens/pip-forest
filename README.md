# Pip Forest

**Who spots the rabbit first, you or the robot?** 🐇

Pip Forest is a small Godot demo for game developers experimenting with
robot companions. Type a command or hold **Talk** to guide a simulated
Microduck through the forest.

**Unofficial, independent, non-commercial demo.** Microduck was designed by
[Pollen Robotics](https://github.com/pollen-robotics/microduck_rl).
This project is unaffiliated with Pollen Robotics and does not control hardware.

<p>
  <a href="docs/video/pip-forest.mp4">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/demo.png">
      <img src="docs/video/pip-forest.webp" width="800" alt="Microduck walks toward a fox, turns left, spots a rabbit in its head camera and walks over to it.">
    </picture>
  </a>
</p>

**[15s demo (MP4)](docs/video/pip-forest.mp4)** · 4× highlights · [Still image](docs/images/demo.png)

Watch the camera in the top left. The robot spots the rabbit before it
appears in the main view. The clip shows three separate commands in Raon
Mini mode, with waits and retries cut for time.

## How it works

The robot knows the paths and landmarks. To find an animal, it has to see
one. A small model on your computer checks the robot’s camera once a second.
The demo turns what it finds into a short description, like “rabbit on the
right”. The images stay on your computer.

When you type **“oooh a rabbit. go meet it”**, Raon Mini uses your command,
the description and a map summary to plan the robot’s next move.

```mermaid
flowchart TB
    A["Head camera"] --> B["Local vision"]
    B -- "Description" --> C["Raon Mini"]
    D["Your command"] --> C
    E["Map + position"] --> C
    C -- "Plan" --> F["Local controller"]
    F --> G["Simulated robot"]
```

Python checks the plan and steers toward the rabbit. A walking policy adjusts
the joints 50 times a second to keep the robot balanced. MuJoCo simulates the
physics and Godot draws the forest. For voice commands, Whisper turns speech
into text. Offline mode supports a small set of single actions without Raon.
[Follow a command through the system](docs/how-it-works.md).

## Play

Use Linux, Python 3.12, Git, [uv](https://docs.astral.sh/uv/) and
[Godot 4](https://godotengine.org/download/linux/) on your PATH as `godot` or
`godot4`. Tested with Godot 4.7.2 and Intel integrated graphics. From the
repository root, run

```bash
uv sync --locked
uv run microduck setup
uv run microduck demo --local
```

Setup needs internet access to fetch the pinned robot and walking policy.
The first launch imports the meshes. In local mode, typed commands work
without an API key. Closing the viewer shuts down the service it started.

Try **“Walk forward for five seconds”**, **“Turn left for two seconds”**,
**“Go to the clearing”**, **“Move towards a rabbit”** or **“Stop”**. An approach
needs a current camera detection. The robot stops when it gets close or loses
the target. Named destinations are `home`, `clearing`, `trail` and `lookout`.

With **Raon Mini** enabled, put several actions in your own words.
Try **“Turn slightly left and follow the path”** or **“Visit the clearing,
wait two seconds, then come home.”** The command bar shows the current step
and what comes next. The gold line on the minimap shows the planned route.
**Stop**, **Reset** or a new instruction cancels the rest of the plan.

The robot uses the same path and landmarks as the minimap. It steers from
its current position and heading. It finds animals through its own camera.

| Control | What it does |
| --- | --- |
| **M** or **Use Pip** / **Use Microduck** | Switch the shell without resetting the robot |
| **F** | Visit each animal close up, then return to the robot |
| **C** | Switch follow and overview, or leave an animal close-up |
| **V** | Toggle the head camera and detection |
| **Space** / **R** | Stop immediately / reset |
| **Right-drag** / **Scroll** | Orbit / zoom |
| **F10** | Hide or show the controls |
| **Esc** / **Show controls** | Bring the interface back or leave the text box |
| **Enter** | Start typing, or send the current command while editing |

After **Enter** or **Send**, you can type your next command straight away.
While typing, Space inserts a space. Use the on-screen **Stop** button to stop.
Press **Esc** or click outside the box to use keyboard shortcuts again.

| Microduck · default | Pip · press M or launch with `--pip` |
| --- | --- |
| ![White and orange Microduck](docs/images/microduck.png) | ![Teal and ivory Pip with a visor and leaf ornament](docs/images/pip.png) |

## Optional voice and Raon Mini

- **Voice** runs on the CPU. Run `uv run microduck prepare-voice` once to
  download Whisper tiny. Hold **Talk** while speaking, then release. Microphone
  capture uses PortAudio or FFmpeg with PulseAudio. Audio stays on this computer.
- **Raon Mini** supports freer instructions, including Korean, through a
  separately installed [Zoicode](https://github.com/albusdemens/zoicode).
  Run `zoicode --setup` in your terminal, then `uv run microduck demo --raon`.
  Use a [Raon key](https://raon-mini.krafton.ai/en/docs) only in Zoicode's
  private setup. Never put a key in this repository or the game text box.
- Without a mode flag, `demo` uses Zoicode if installed and local phrases
  otherwise. The mode is shown at the top left. Raon mode gives Zoicode the
  command or transcript, the simulated robot's position and heading, and
  short summaries of the map and camera observations.
  Zoicode may store sessions and send this text to the provider. The game
  sends no audio or camera pixels to Raon. Use `--local` to avoid API calls.

## Learn more

- [Architecture, command safety and troubleshooting](docs/how-it-works.md)
- [Which models run and which ones were trained](docs/models.md)
- [Robot geometry, training and assembly rendering](docs/robot-and-training.md)
- [Measured performance and reproducible checks](docs/checks.md)
- [Attribution and third-party licenses](THIRD_PARTY_NOTICES.md)

## License and credits

Original project source code is licensed under [Apache-2.0](LICENSE).
**Microduck 3D assets © Pollen Robotics** come from
[microduck_rl](https://github.com/pollen-robotics/microduck_rl) under the
[upstream model terms](https://github.com/pollen-robotics/microduck_rl/blob/b02fdea4902c2b93b7d34a83a6f05da4ececb7d3/LICENSE-MODELS.md).

We converted the STL parts to OBJ and glTF, preserved scale and joint placement,
adjusted materials and added the optional Pip appearance with its rounded visor,
teal panels, light-up eyes and leaf ornament. The original and modified models,
Pip shell, robot images, demo video and animated preview are covered by
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Credit Pollen Robotics, identify changes, keep reuse non-commercial and share
adapted models under the same license. See the [full license](LICENSES/CC-BY-NC-SA-4.0.txt)
and [third-party notices](THIRD_PARTY_NOTICES.md).
