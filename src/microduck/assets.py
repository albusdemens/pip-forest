"""Reproducible upstream acquisition and exact compiled-mesh export.

Mesh vertices and geom poses come from the same MuJoCo compiler. This avoids
double-applying the centering/principal-axis transform MuJoCo applies to STL.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import mujoco
import numpy as np
import trimesh

from microduck.world import write_world

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM_REV = "b02fdea4902c2b93b7d34a83a6f05da4ececb7d3"
POLICY_REV = "665ae4eb20bfe13bca1ef4ea6d4bb6b4a096e448"
POLICY_SHA = "2fc7f8ee6acd7d0d3f66a99927b5d5a56589aeed02ec714de329b252d5ccf492"


ROBOT_SOURCE = "https://github.com/pollen-robotics/microduck_rl"
MODEL_LICENSE = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
MODEL_CREDIT = (
    f"Microduck 3D model copyright Pollen Robotics. {ROBOT_SOURCE}\n"
    f"Source revision {UPSTREAM_REV}. CC BY-NC-SA 4.0. {MODEL_LICENSE}\n"
    "Adapted for Pip Forest. Compiled STL geometry converted to OBJ and glTF in metres, "
    "with link transforms and viewer materials. Converted models and adaptations remain "
    "CC BY-NC-SA 4.0. Independent, unofficial, non-commercial demonstration.\n"
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(root: Path = ROOT) -> None:
    vendor = root / "vendor/microduck_rl"
    if not (vendor / ".git").exists():
        vendor.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "git",
                "clone",
                "--no-checkout",
                "--filter=blob:none",
                "https://github.com/pollen-robotics/microduck_rl.git",
                str(vendor),
            ],
            check=True,
        )
        subprocess.run(["git", "-C", str(vendor), "checkout", "--detach", UPSTREAM_REV], check=True)
    revision = subprocess.check_output(
        ["git", "-C", str(vendor), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != UPSTREAM_REV:
        raise RuntimeError(
            f"Upstream revision {revision} differs from pinned {UPSTREAM_REV}. "
            "Use a separate clean checkout; existing files were preserved."
        )
    output = root / "artifacts/policies"
    output.mkdir(parents=True, exist_ok=True)
    with httpx.Client(follow_redirects=True, timeout=120) as client:
        for name in ("velstand.onnx", "manifest.json", "README.md"):
            dest = output / name
            if not dest.exists():
                url = (
                    "https://huggingface.co/pollen-robotics/microduck-policies/"
                    f"resolve/{POLICY_REV}/{name}"
                )
                response = client.get(url)
                response.raise_for_status()
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                tmp.write_bytes(response.content)
                tmp.replace(dest)
    if sha256(output / "velstand.onnx") != POLICY_SHA:
        raise RuntimeError("Walking policy checksum mismatch; refusing to use it.")
    info = root / "docs/sources"
    info.mkdir(parents=True, exist_ok=True)
    for name in ("LICENSE", "LICENSE-MODELS.md"):
        shutil.copyfile(vendor / name, info / name)
    (info / "provenance.json").write_text(
        json.dumps(
            {
                "robot_repository": "https://github.com/pollen-robotics/microduck_rl",
                "robot_revision": UPSTREAM_REV,
                "policy_repository": "https://huggingface.co/pollen-robotics/microduck-policies",
                "policy_revision": POLICY_REV,
                "policy_sha256": POLICY_SHA,
                "model_license": "CC-BY-NC-SA-4.0",
                "code_mjcf_policy_license": "Apache-2.0",
                "bam_revision": "62bd8ce12154340be97e06f7f41a0ca8f116d967",
            },
            indent=2,
        )
        + "\n"
    )


def transform(position, quaternion) -> np.ndarray:
    matrix = trimesh.transformations.quaternion_matrix(quaternion)
    matrix[:3, 3] = position
    return matrix


def export_robot(root: Path = ROOT) -> dict:
    source = root / "vendor/microduck_rl/src/mjlab_microduck/robot/microduck/scene.xml"
    model = mujoco.MjModel.from_xml_path(str(source))
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, model.key("STAND").id)
    mujoco.mj_forward(model, data)
    output = root / "godot/assets/robot"
    output.mkdir(parents=True, exist_ok=True)
    scene = trimesh.Scene()
    scene.graph.update(
        frame_to="Microduck", matrix=trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0])
    )
    meshes = {}
    mesh_paths = {}
    for i in range(model.nmesh):
        va, vn = model.mesh_vertadr[i], model.mesh_vertnum[i]
        fa, fn = model.mesh_faceadr[i], model.mesh_facenum[i]
        mesh = trimesh.Trimesh(
            vertices=model.mesh_vert[va : va + vn].copy(),
            faces=model.mesh_face[fa : fa + fn].copy(),
            process=False,
        )
        name = model.mesh(i).name
        mesh.export(
            output / f"{name}.obj",
            include_normals=True,
            header=" ".join(MODEL_CREDIT.splitlines()),
        )
        meshes[i] = mesh
        mesh_paths[i] = f"res://assets/robot/{name}.obj"
    bodies = []
    for body_id in range(1, model.nbody):
        body = {
            "name": model.body(body_id).name,
            "position": data.xpos[body_id].tolist(),
            "quaternion": data.xquat[body_id].tolist(),
            "geoms": [],
        }
        scene.graph.update(
            frame_from="Microduck",
            frame_to=body["name"],
            matrix=transform(data.xpos[body_id], data.xquat[body_id]),
        )
        for geom_id in np.flatnonzero((model.geom_bodyid == body_id) & (model.geom_group == 2)):
            mesh_id = int(model.geom_dataid[geom_id])
            if mesh_id < 0:
                continue
            material_id = int(model.geom_matid[geom_id])
            rgba = model.mat_rgba[material_id] if material_id >= 0 else model.geom_rgba[geom_id]
            geom = {
                "mesh": mesh_paths[mesh_id],
                "position": model.geom_pos[geom_id].tolist(),
                "quaternion": model.geom_quat[geom_id].tolist(),
                "rgba": rgba.tolist(),
            }
            body["geoms"].append(geom)
            mesh = meshes[mesh_id].copy()
            mesh.visual = trimesh.visual.TextureVisuals(
                material=trimesh.visual.material.PBRMaterial(
                    baseColorFactor=np.round(rgba * 255).astype(np.uint8),
                    metallicFactor=0.15,
                    roughnessFactor=0.5,
                )
            )
            scene.add_geometry(
                mesh,
                node_name=f"geom_{geom_id}",
                parent_node_name=body["name"],
                transform=transform(model.geom_pos[geom_id], model.geom_quat[geom_id]),
            )
        bodies.append(body)
    manifest = {
        "bodies": bodies,
        "units": "meters",
        "mass_kg": float(model.body_mass.sum()),
        "actuated_joints": [model.actuator(i).name for i in range(model.nu)],
        "source_revision": UPSTREAM_REV,
        "source": str(source.relative_to(root)),
        "license": "CC-BY-NC-SA-4.0",
        "attribution": "Pollen Robotics",
        "source_url": ROBOT_SOURCE,
        "license_url": MODEL_LICENSE,
        "conversion": "Compiled mesh vertices and body/geom transforms; no scale change",
    }
    (output / "robot.json").write_text(json.dumps(manifest, indent=2) + "\n")

    def credit_glb(tree):
        tree["asset"]["copyright"] = "Microduck © Pollen Robotics, CC BY-NC-SA 4.0"
        tree["asset"]["extras"] = {
            "attribution": MODEL_CREDIT.strip(),
            "license": MODEL_LICENSE,
            "source": ROBOT_SOURCE,
        }

    glb = trimesh.exchange.gltf.export_glb(scene, tree_postprocessor=credit_glb)
    (output / "microduck.glb").write_bytes(glb)
    (output / "ATTRIBUTION.txt").write_text(MODEL_CREDIT)
    license_name = "CC-BY-NC-SA-4.0.txt"
    shutil.copyfile(root / "LICENSES" / license_name, output / license_name)
    print(
        f"Exported {len(bodies)} bodies, {sum(len(b['geoms']) for b in bodies)} visual parts; "
        f"{manifest['mass_kg']:.3f} kg. Standalone model: {output / 'microduck.glb'}"
    )
    return manifest


def setup(root: Path = ROOT) -> None:
    fetch(root)
    export_robot(root)
    write_world(root)


if __name__ == "__main__":
    setup()
