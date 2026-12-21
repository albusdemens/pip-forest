"""One seeded, meter-scale world shared by MuJoCo, navigation and Godot."""

import json
import math
import random
from pathlib import Path


def trail_y(x: float) -> float:
    """Centre of the sandy strip drawn by Godot's ground shader, in world metres."""
    return 3 * math.sin(x * 0.10)


def generate_world(seed: int = 42, tree_count: int = 360) -> dict:
    rng = random.Random(seed)
    trees = []
    # Keep a meandering east/west footpath and a central viewing glade open.
    for _ in range(tree_count * 30):
        if len(trees) == tree_count:
            break
        x, y = rng.uniform(-48, 48), rng.uniform(-48, 48)
        radius = rng.uniform(0.16, 0.42)
        if math.hypot(x, y) < 5 or abs(y - trail_y(x)) < 1.6:
            continue
        if any(math.hypot(x - t["x"], y - t["y"]) < 2.1 for t in trees):
            continue
        trees.append(
            {
                "x": round(x, 4),
                "y": round(y, 4),
                "radius": round(radius, 4),
                "height": round(rng.uniform(5.5, 11.5), 3),
                "kind": rng.choice(["pine", "birch", "oak"]),
            }
        )
    return {
        "schema_version": 2,
        "seed": seed,
        "size_m": 100,
        "coordinates": "MuJoCo: x forward, y left, z up; Godot: (x,z,-y)",
        "trees": trees,
        "animals": [
            {"id": "hazel", "kind": "rabbit", "x": 2.1, "y": 1.4, "heading": -0.53},
            {"id": "fern", "kind": "rabbit", "x": -2.2, "y": 2.5, "heading": 0.7},
            {"id": "rusty", "kind": "fox", "x": 3.2, "y": -2.0, "heading": -1.35},
            {"id": "willow", "kind": "deer", "x": -3.2, "y": -1.0, "heading": 1.07},
        ],
        "landmarks": {
            "home": [0.0, 0.0],
            "clearing": [2.5, 0.5],
            "trail": [7.0, 1.93],
            "lookout": [-7.0, -1.93],
        },
        # The map and navigator share geometry. No route or starting pose is prescribed.
        "paths": {"woodland": [[i / 2, round(trail_y(i / 2), 4)] for i in range(-99, 100)]},
    }


def load_world(root: Path | None = None) -> dict:
    root = root or Path(__file__).resolve().parents[2]
    path = root / "godot/assets/world.json"
    return json.loads(path.read_text()) if path.exists() else generate_world()


def write_world(root: Path, seed: int = 42) -> dict:
    world = generate_world(seed)
    path = root / "godot/assets/world.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(world, indent=2) + "\n")
    return world
