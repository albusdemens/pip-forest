# Which models does Pip Forest use?

Playing the demo runs existing models. Learning happens offline, only when
you request training. The game never learns from your microphone or commands.

| Job | What runs | Where it runs | What we trained |
| --- | --- | --- | --- |
| Interpret a command | Built-in phrases or [Raon-1 Mini](https://raon-mini.krafton.ai/en/docs/models) through Zoicode | Local phrases or hosted text API | No language training |
| Hear a sentence | [Whisper tiny](https://huggingface.co/Systran/faster-whisper-tiny) through faster-whisper | CPU, int8 | No speech training |
| Find an animal | Pip woodland camera v1 | CPU, ONNX Runtime | A new detector trained from random weights |
| Adapt speeds | Five fitted control settings | CPU | Physical simulation trials |
| Balance and walk | [Pollen Robotics velstand](https://huggingface.co/pollen-robotics/microduck-policies) | CPU, ONNX Runtime, 50 Hz | The upstream neural weights stay fixed |

MuJoCo calculates contact, gravity and motor dynamics. Godot draws the
result. Neither the language model nor the camera model controls a motor.

## Text and voice

The Raon mode requests **`raon-1-mini`**. The released Mini is the default.
You can set `RAON_MODEL` in the launching environment to request another
model supported by your account. The program passes the model ID explicitly
to Zoicode. It sends the instruction, simulated pose, map summary and fresh
camera observations through standard input. One reply can contain up to
six actions. Python checks the whole plan and steers from live measurements.
The game makes no language model calls while executing those steps.

Use `zoicode --setup` separately in a terminal. The demo never asks you to
paste a key. Stop words including “stop”, “halt” and “멈춰” bypass the model.
The Stop button also bypasses speech recognition. For a completely local
command path run `uv run microduck demo --local`.

The Talk button records at most 20 seconds. Whisper transcribes the audio
locally, and the resulting text follows the same path as a typed command.
To try a larger model, set `MICRODUCK_WHISPER_MODEL=base` in your shell before
both `prepare-voice` and `demo`. The first use downloads missing speech weights.
Only use trusted model sources.

## Camera training

| Rabbit | Fox | Deer |
| --- | --- | --- |
| ![Grey rabbit in the clearing](images/rabbit.png) | ![Red fox with a white-tipped tail](images/fox.png) | ![Spotted deer on the path](images/deer.png) |

The [offline generator](../godot/scripts/vision_training.gd) renders the
original Godot woodland from varied viewpoints. It creates 480 views per
species, 120 rabbit–fox pairs and 270 background views. Robot meshes and
interface elements are excluded. Only the offline generator uses animal
geometry to produce labels.

A small convolutional network takes one 320 × 240 grayscale image. It predicts
three animal score maps and four numbers for the center and size of each
box. The decoder keeps strong local peaks and removes overlapping duplicates.
A score is a detector output, not a calibrated probability. The model can miss
tiny, distant, partially hidden or unfamiliar animals. It was built for this
forest. Its scores do not establish accuracy on photographs or other games.

[Training](../scripts/vision_prepare.py) uses 1,624 images for learning and 206
for validation. Each group holds out every ninth frame starting at index zero.
The 229,819-parameter model started from random weights. Horizontal flips,
small brightness and contrast changes and pixel noise vary the training data.
Of 24 epochs, epoch 22 had the lowest validation loss. The [manifest](../artifacts/policies/pip-camera.json)
records the split, seed, selected epoch and checksums. The inference service
loads the bundled ONNX file without PyTorch.

## Verify or retrain

```bash
uv run microduck prepare-vision
uv run python scripts/vision_evaluate.py
```

The first command checks the bundled model against the manifest. The second
scores the separate [rendered fixtures](../tests/fixtures/vision) and three
blank frames. Offline box projections can include animals hidden by scenery.
Review the images alongside any overlap metrics.

Training needs a graphical display, Godot and the optional CPU training
dependencies. To generate a candidate without replacing the bundled model, run

```bash
uv run --group camera-training python scripts/vision_prepare.py --retrain \
  --output artifacts/cache/candidate/artifacts/policies/pip-camera.onnx
uv run python scripts/vision_evaluate.py --model-root artifacts/cache/candidate
```

For an intentional rebuild in place use
`uv run --group camera-training microduck prepare-vision --retrain`. This replaces
the ONNX file and its JSON manifest. The training script also accepts
`--resume` for an interrupted training run with the same images and epoch count.
The cache under `artifacts/cache/` is local. Rendering and training can differ
slightly across machines. Repeat the [moving checks](checks.md) before using
new weights. See [robot training](robot-and-training.md) for the separate
walking adapter and [third-party notices](../THIRD_PARTY_NOTICES.md) for terms.
