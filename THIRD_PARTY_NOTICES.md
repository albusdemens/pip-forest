# Third-party notices

Pip Forest is an **unofficial, independent, non-commercial simulation**. Pollen
Robotics designed Microduck. Pollen Robotics has not sponsored or endorsed this
demo. References to other projects identify the software or models used.

## What each license covers

| Material | Terms |
| --- | --- |
| Original Python and Godot source, shaders, tests, documentation text and procedural woodland | [Apache License 2.0](LICENSE) |
| Original woodland camera detector, its training code, animal-only test views and fitted command parameters | [Apache License 2.0](LICENSE) |
| Microduck 3D assets, adaptations, the generated Pip shell and robot depictions distributed here | [CC BY-NC-SA 4.0](LICENSES/CC-BY-NC-SA-4.0.txt) |
| Downloaded software, model weights and upstream notices | Their respective licenses, described below |

The root license grants permissions for the project's original code. Those
permissions do not relicense any third-party material. The non-commercial
condition applies to the Microduck models and their adaptations, including their
use in the complete demo. There is no additional non-commercial restriction on
independent use of the Apache-licensed code.

## Microduck mechanical design and 3D assets

**Microduck © Pollen Robotics.** Original project at
[pollen-robotics/microduck_rl](https://github.com/pollen-robotics/microduck_rl).
The setup command uses [revision b02fdea](https://github.com/pollen-robotics/microduck_rl/tree/b02fdea4902c2b93b7d34a83a6f05da4ececb7d3).
See the [original model terms](https://github.com/pollen-robotics/microduck_rl/blob/b02fdea4902c2b93b7d34a83a6f05da4ececb7d3/LICENSE-MODELS.md)
and the [unchanged copy](docs/sources/LICENSE-MODELS.md).

Pollen identifies the STL files under both
`src/mjlab_microduck/robot/microduck/assets/` and
`src/mjlab_microduck/robot/xl330_test_bench/assets/` as
[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-nc-sa/4.0/).
See the [legal code](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode)
and the [local license text](LICENSES/CC-BY-NC-SA-4.0.txt).

The original STL files stay in a local upstream checkout. Setup uses MuJoCo's
compiled vertices and link placements to export metre-scale OBJ parts, a glTF
binary assembly and an articulation manifest. The viewer rotates the coordinate
system, adjusts the surface finishes and animates the parts with simulated joint
poses. The optional Pip appearance replaces the visible shell with a rounded
visor, light-up eyes, a leaf ornament and teal and amber panels on the same
joints. Switching shells preserves the physical model and camera geometry.

The converted OBJ, GLB, generated robot geometry and manifest under
`godot/assets/robot/`, the resulting Pip model, and the robot screenshots
`docs/images/demo.png`, `docs/images/microduck.png` and `docs/images/pip.png`
remain **CC BY-NC-SA 4.0**. The same terms cover the optional exploded assembly
renders, which separate and reassemble the parts. The generator source is code.
An export includes attribution and a copy of the model license. Keep these
credits with any redistribution, identify your changes, link to the source and
license, use the assets only for non-commercial purposes and share adaptations
under the same license. Do not imply endorsement or add restrictions that
prevent recipients from exercising these rights.

The [demo video](docs/video/pip-forest.mp4) and its
[animated preview](docs/video/pip-forest.webp) show Pollen Robotics’ Microduck
in the Pip Forest simulation. Both are licensed under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
We selected three excerpts from a screen recording, sped them up 4×, replaced
the command bar with captions quoting the typed commands, and held the final
frame for the credits. The preview is a smaller, lower frame rate copy.

## Simulation and walking

- Pollen Robotics licenses its [remaining repository material](docs/sources/LICENSE)
  under Apache-2.0, including MJCF descriptions, configuration, metadata and the
  inference script. The demo loads the pinned script locally and configures its
  ONNX sessions for CPU use. The upstream files are left unchanged.
- The [Pollen Robotics walking policy](https://huggingface.co/pollen-robotics/microduck-policies/tree/665ae4eb20bfe13bca1ef4ea6d4bb6b4a096e448)
  is Apache-2.0. Setup downloads `velstand.onnx` and verifies its SHA-256.
  [Pinned revisions and checksum](docs/sources/provenance.json) identify the inputs.
- [Rhoban BAM](https://github.com/Rhoban/bam/tree/62bd8ce12154340be97e06f7f41a0ca8f116d967)
  supplies the motor model. It is installed separately under
  [Apache-2.0](https://github.com/Rhoban/bam/blob/62bd8ce12154340be97e06f7f41a0ca8f116d967/LICENSE).

## Camera, speech and language

- The bundled [camera model](artifacts/policies/pip-camera.json) was trained from
  random initialization on this project's procedural animals and scenery. Its
  training frames exclude robot meshes and UI. No third-party detector checkpoint
  is included or used to initialize it.
- [Whisper](https://github.com/openai/whisper#license),
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and the default
  [converted tiny model](https://huggingface.co/Systran/faster-whisper-tiny)
  use MIT licenses. Speech model files are downloaded separately. If you select
  different weights, check their terms before sharing them.
- [Zoicode](https://github.com/albusdemens/zoicode) is an optional external CLI.
  [Krafton's Raon API](https://raon-mini.krafton.ai/en/docs) requires a separate
  account and is subject to the provider's terms and limits. The demo includes
  no API credentials, hosted model weights, CLI installation or user sessions.

## Other software

Run the source with a separately installed [Godot Engine](https://godotengine.org/license/)
(MIT). Python dependencies include [MuJoCo](https://github.com/google-deepmind/mujoco/blob/main/LICENSE)
(Apache-2.0) and [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE)
(MIT). See [pyproject.toml](pyproject.toml) and [uv.lock](uv.lock) for the
dependency list. Optional system programs such as FFmpeg and eSpeak NG are
installed separately. Their original licenses continue to apply. A packaged
binary containing the engine or dependencies needs their applicable notices.
