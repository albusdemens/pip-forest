extends "res://scripts/forest.gd"
## OFFLINE DATASET TOOL ONLY. Ground-truth geometry never enters runtime perception.
## Run: godot --path godot res://scenes/vision_dataset.tscn

var dataset_camera: Node
var dataset_rows: Array[Dictionary] = []

func _ready() -> void:
	world = _read_json("res://assets/world.json")
	rng.seed = int(world.get("seed", 42))
	_build_lighting()
	_build_ground()
	_build_trees()
	_build_grass()
	_build_ferns()
	_build_detail()
	_build_animals()
	# The training and validation frames contain only the original woodland.
	add_child(robot_root)
	add_child(hud)
	add_child(camera)  # Own the inherited spectator camera so it is freed on exit.
	camera.current = false
	var ui := Control.new()
	add_child(ui)
	var button := Button.new()
	ui.add_child(button)
	dataset_camera = load("res://scripts/robot_camera.gd").new()
	add_child(dataset_camera)
	dataset_camera.setup(self, ui, robot_root, button, true)
	# Offline poses are selected below, independently of the preview scheduler.
	dataset_camera.viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	ui.hide()
	set_process(false)
	set_process_unhandled_input(false)
	call_deferred("_render_dataset")

func _render_dataset() -> void:
	var output := ProjectSettings.globalize_path("res://../artifacts/cache/fieldwork-evaluation")
	DirAccess.make_dir_recursive_absolute(output + "/vision-reference")
	DirAccess.make_dir_recursive_absolute(output + "/validation/vision-views")
	# Reference camera poses differ from every validation pose. Camera height is
	# always the physical head height; only offline optical pose is varied.
	var first_by_kind: Dictionary = {}
	for animal in animals:
		var kind := str(animal.kind)
		if kind == "fawn":
			kind = "deer"
		if not first_by_kind.has(kind):
			first_by_kind[kind] = animal
	for kind in ["rabbit", "fox", "deer"]:
		var animal: Dictionary = first_by_kind[kind]
		var origin: Vector3 = animal.root.global_position
		var distance := 1.35 if kind != "deer" else 2.4
		for index in 6:
			var angle := float(index) * TAU / 6.0 + 0.13
			var position := origin + Vector3(cos(angle) * distance, 0.25, sin(angle) * distance)
			var target := origin + Vector3(0, 0.23 if kind == "rabbit" else (0.3 if kind == "fox" else 0.65), 0)
			await _capture(output + "/vision-reference/%s_%02d.png" % [kind, index], position, target, "reference", kind)
	# Starting and moved robot views, deliberately independent of reference poses.
	var validation := [
		[Vector3(0.0643, 0.2481, 0), Vector3(1.0643, 0.19576, 0)],
		[Vector3(0.7, 0.25, -0.2), Vector3(1.6689, 0.19766, -0.4474)],
		[Vector3(0.35, 0.25, 0.5), Vector3(1.2, 0.22, -0.7)],
		[Vector3(1.2, 0.25, -0.1), Vector3(2.1, 0.22, -1.4)],
		[Vector3(-0.8, 0.25, -0.4), Vector3(2.1, 0.22, -1.4)],
	]
	for index in validation.size():
		await _capture(output + "/validation/vision-views/clearing_%02d.png" % index, validation[index][0], validation[index][1], "validation", "")
	for kind in ["fox", "deer"]:
		var origin: Vector3 = first_by_kind[kind].root.global_position
		await _capture(output + "/validation/vision-views/%s_independent.png" % kind, origin + Vector3(-2.8, 0.25, 0.7), origin + Vector3(0, 0.45, 0), "validation", "")
	# Render the same forest with animal roots hidden for true empty negatives.
	for animal in animals:
		animal.root.hide()
	for index in 3:
		var position := Vector3(-0.7, 0.25, float(index) * 0.3)
		await _capture(output + "/validation/vision-views/negative_%02d.png" % index, position, position + Vector3(-1, -0.03, float(index - 1) * 0.4), "validation", "")
	var file := FileAccess.open(output + "/vision-reference/manifest.json", FileAccess.WRITE)
	file.store_string(JSON.stringify({"purpose": "Offline visual reference and held-out validation only; ground-truth labels must never enter runtime perception.", "image_size": [320, 240], "rows": dataset_rows}, "\t"))
	print("VISION_DATASET_READY images=", dataset_rows.size(), " manifest=", output + "/vision-reference/manifest.json")
	get_tree().quit()

func _capture(path: String, position: Vector3, target: Vector3, split: String, reference_kind: String) -> void:
	var sensor: Camera3D = dataset_camera.sensor
	sensor.global_position = position
	sensor.look_at(target, Vector3.UP)
	# Two completed renders ensure screen-texture postprocessing sees this pose.
	await RenderingServer.frame_post_draw
	await RenderingServer.frame_post_draw
	var pixels: Image = dataset_camera.viewport.get_texture().get_image()
	pixels.save_png(path)
	var labels: Array[Dictionary] = []
	for animal in animals:
		if not animal.root.visible:
			continue
		var box := _animal_bbox(animal.root, sensor)
		if box.size.x < 6 or box.size.y < 8:
			continue
		labels.append({"label": "deer" if animal.kind == "fawn" else animal.kind, "bbox": [box.position.x, box.position.y, box.end.x, box.end.y], "bbox_normalized": [box.position.x / 320, box.position.y / 240, box.end.x / 320, box.end.y / 240]})
	var row := {"path": path.get_file(), "split": split, "reference_kind": reference_kind, "labels": labels, "camera": dataset_camera._calibration()}
	dataset_rows.append(row)
	var file := FileAccess.open(path + ".json", FileAccess.WRITE)
	file.store_string(JSON.stringify(row, "\t"))
	print("VISION_DATASET_FRAME ", path, " ", JSON.stringify(labels))

func _animal_bbox(root: Node3D, sensor: Camera3D) -> Rect2:
	var points: Array[Vector2] = []
	_collect_mesh_points(root, sensor, points)
	if points.is_empty():
		return Rect2()
	var box := Rect2(points[0], Vector2.ZERO)
	for point in points:
		box = box.expand(point)
	# Reject clipped animals: reference annotations must describe a whole animal.
	if box.position.x < 0 or box.position.y < 0 or box.end.x > 320 or box.end.y > 240:
		return Rect2()
	return box

# Project vertices of the shaped meshes, avoiding oversized boxes from the
# corners of a rotated tail or torso. Subsample the regular rings for speed.
var samples := {}

func _collect_mesh_points(node: Node, sensor: Camera3D, points: Array[Vector2]) -> void:
	if node is MeshInstance3D:
		var part := node as MeshInstance3D
		if not samples.has(part):
			var vertices: PackedVector3Array = part.mesh.surface_get_arrays(0)[Mesh.ARRAY_VERTEX]
			var subset := PackedVector3Array()
			for i in range(0, vertices.size(), 3):
				subset.append(vertices[i])
			samples[part] = subset
		var transform_to_eye := sensor.global_transform.affine_inverse() * part.global_transform
		var focal := 120.0 / tan(deg_to_rad(sensor.fov) * 0.5)
		var source: PackedVector3Array = samples[part]
		for p in source:
			var v := transform_to_eye * p
			if v.z < -sensor.near:
				points.append(Vector2(160, 120) + Vector2(-v.x, v.y) * (focal / v.z))
	for child in node.get_children():
		_collect_mesh_points(child, sensor, points)
