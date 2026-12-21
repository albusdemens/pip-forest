# Robot geometry and walking

## Where the model comes from

The [Microduck simulation repository](https://github.com/pollen-robotics/microduck_rl)
supplies mesh geometry, joint locations, masses, motor settings and the observation
layout. [Setup](../src/microduck/assets.py) checks out the pinned revision in
`vendor/microduck_rl`, downloads the [walking policy](https://huggingface.co/pollen-robotics/microduck-policies)
and checks its SHA-256 against the [source record](sources/provenance.json).

MuJoCo compiles the STL parts into a consistent coordinate system. The exporter
pairs these vertices with the matching geometry transforms. Godot applies a
single rotation from `(x, y, z)` to `(x, z, -y)`. The model stays in metres.
The compiled assembly has 15 moving bodies, 70 visible parts, 38 unique meshes,
14 actuated joints and about 0.737 kg of simulated mass.

After setup, `godot/assets/robot/microduck.glb` is the standalone assembly.
Individual OBJ parts and `robot.json` let Godot articulate each link.
The optional Pip appearance is built by [pip.gd](../godot/scripts/pip.gd).
Press **M** to change the visible shell while keeping the same balance,
contacts, motion and head camera.

**Microduck © Pollen Robotics.** Original and converted meshes, the Pip model
and depictions of the robot remain [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Keep the export's credits and license when sharing it. See
[the adaptations and attribution](../THIRD_PARTY_NOTICES.md).

## What training changes

The controller uses the published `velstand.onnx` network. Each 20 ms control
step uses the robot's observations and requested velocity to compute joint
targets. [BAM](https://github.com/Rhoban/bam) models motor response and
[MuJoCo](https://mujoco.readthedocs.io/en/stable/python.html) simulates motion.

[Local training](../src/microduck/training.py) searches for better settings
around that fixed walking policy. It evaluates candidate settings in simulated
episodes and uses the better performers to generate new candidates.

- The first search adjusts the forward speed gain, turning gain and smoothing
  time constant. The lateral gain stays at one. Side steps are disabled.
- A second search fits separate left and right gains for stationary turns.
- Holdout trials compare tracking, stopping and falls before promotion.
  The [selected settings](../artifacts/training/adapter.json) load at service
  startup. A stop bypasses smoothing.

To evaluate the supplied settings without retraining, run

```bash
uv run microduck evaluate --split release --seconds 20 \
  --adapter artifacts/training/adapter.json --output artifacts/validation/walking.json
```

To train in a separate directory, run

```bash
uv run microduck train --generations 6 --population 16 --workers 3 \
  --output artifacts/cache/new-gait
uv run python -m microduck.training calibrate-turns --output artifacts/cache/new-gait
uv run microduck evaluate --split release --seconds 20 \
  --adapter artifacts/cache/new-gait/adapter.json --output artifacts/validation/new-gait.json
```

Use `train --resume` with the same output directory and a higher total
generation count to continue a checkpoint. Review the reports before replacing
the bundled adapter. Restart the service to load different settings.

Training the neural policy itself is a separate upstream task. See
[Pollen Robotics' training instructions](https://github.com/pollen-robotics/microduck_rl/tree/b02fdea4902c2b93b7d34a83a6f05da4ececb7d3).
This demo has only been evaluated in simulation.

## Exploded assembly

After setup and a Godot import, view the 20-second animation or render it
locally with FFmpeg. The movie script also produces an attribution file.

```bash
godot --path godot --scene res://scenes/explosion.tscn
python3 scripts/render_explosion.py --output artifacts/video/assembly.mp4
```
