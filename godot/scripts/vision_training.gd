extends "res://scripts/vision_dataset.gd"
## Offline only. The sensor never sees the robot, labels or interface.
## The model is trained exclusively on these project-generated images.

const SEED := 281073
const PER_SPECIES := 480
const PAIRS := 120
const NEGATIVES := 270
const DIRECTORY := "res://../artifacts/cache/fieldwork-camera-v2"
var random := RandomNumberGenerator.new()
var base: String
var progress := Label.new()
var rows: Array[Dictionary] = []
var resume := "--resume-frames" in OS.get_cmdline_user_args()


func _render_dataset() -> void:
	get_viewport().disable_3d = true
	get_window().size = Vector2i(400, 344)
	get_window().content_scale_size = Vector2i(400, 344)
	get_window().title = "Pip Forest · Building camera training images"
	var preview := TextureRect.new()
	preview.texture = dataset_camera.viewport.get_texture()
	preview.size = Vector2(400, 300)
	add_child(preview)
	progress.position = Vector2(12, 308)
	progress.add_theme_color_override("font_color", Color("163d33"))
	progress.text = "Preparing camera views…"
	add_child(progress)
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	base = ProjectSettings.globalize_path(DIRECTORY)
	if DirAccess.make_dir_recursive_absolute(base) != OK:
		push_error("Cannot create training directory")
		get_tree().quit(1)
		return
	random.seed = SEED
	var sensor: Camera3D = dataset_camera.sensor
	# Random azimuths, standing poses and the pitched/rolled views of walking.
	for animal in animals:
		animal.root.hide()
	for kind in ["rabbit", "fox", "deer"]:
		for index in PER_SPECIES:
			var which := (1 if index % 5 == 0 else 0) if kind == "rabbit" else (2 if kind == "fox" else 3)
			var animal: Node3D = animals[which].root
			var home := animal.position
			var heading := animal.rotation.y
			animal.show()
			var rect := Rect2()
			for attempt in 60:
				var natural := index % 3 != 0
				animal.position = home if natural else Vector3(random.randf_range(-0.8, 0.8), 0, random.randf_range(-0.8, 0.8))
				animal.rotation.y = heading if natural else random.randf() * TAU
				animal.pose(random.randf() * 16.0)
				var bearing := atan2(-home.z, -home.x)
				var angle := bearing + random.randf_range(-0.97, 0.97) if natural else random.randf() * TAU
				var closest := 0.66 if kind == "rabbit" else (1.0 if kind == "fox" else 1.65)
				var distance := random.randf_range(closest, 3.1) if index % 2 == 0 else random.randf_range(2.3, 5.3)
				var direction := Vector3(cos(angle), 0, sin(angle))
				sensor.global_position = animal.position + direction * distance + Vector3.UP * random.randf_range(0.217, 0.277)
				var aim := (-direction).rotated(Vector3.UP, random.randf_range(-0.70, 0.70))
				aim.y = random.randf_range(-0.29, 0.32)
				sensor.look_at(sensor.global_position + aim, Vector3.UP)
				sensor.rotate_object_local(Vector3.FORWARD, random.randf_range(-0.13, 0.13))
				rect = _animal_bbox(animal, sensor)
				if rect.size.x > 7 and rect.size.y > 10:
					break
			if rect.size.x <= 7 or rect.size.y <= 10:
				push_error("Cannot frame %s example %d" % [kind, index])
				get_tree().quit(1)
				return
			await _save(kind, index, [_label_box(kind, rect)])
			animal.position = home
			animal.rotation.y = heading
			animal.hide()
		print("FIELDWORK_FRAMES ", kind, " ", rows.size())
	# Two fully visible animals in a wide view, with independent pose jitter.
	var rabbit: Node3D = animals[0].root
	var fox: Node3D = animals[2].root
	rabbit.show()
	fox.show()
	for index in PAIRS:
		var labels := []
		for attempt in 40:
			rabbit.pose(random.randf() * 10)
			fox.pose(random.randf() * 10)
			sensor.position = Vector3(random.randf_range(-1.8, 0.15), random.randf_range(0.22, 0.27), random.randf_range(-0.55, 0.6))
			sensor.look_at(sensor.position + Vector3(1, random.randf_range(-0.2, 0.17), random.randf_range(-0.24, 0.27)))
			sensor.rotate_object_local(Vector3.FORWARD, random.randf_range(-0.11, 0.11))
			var a := _animal_bbox(rabbit, sensor)
			var b := _animal_bbox(fox, sensor)
			if a.has_area() and b.has_area():
				labels = [_label_box("rabbit", a), _label_box("fox", b)]
				break
		if labels.is_empty():
			push_error("Cannot frame pair")
			get_tree().quit(1)
			return
		await _save("pair", index, labels)
	rabbit.hide()
	fox.hide()
	for index in NEGATIVES:
		var angle := random.randf() * TAU
		sensor.global_position = Vector3(random.randf_range(-5, 5), 0.25, random.randf_range(-3, 3))
		sensor.look_at(sensor.global_position + Vector3(cos(angle), random.randf_range(-0.35, 0.35), sin(angle)), Vector3.UP)
		await _save("empty", index, [])
	var file := FileAccess.open(base + "/manifest.json", FileAccess.WRITE)
	file.store_string(JSON.stringify({"seed": SEED, "frames": rows}, "  "))
	file.close()
	print("FIELDWORK_DATASET_READY ", rows.size())
	get_tree().quit()


func _label_box(kind: String, box: Rect2) -> Dictionary:
	return {"label": kind, "box": [box.position.x, box.position.y, box.end.x, box.end.y]}


func _save(group: String, index: int, labels: Array) -> void:
	progress.text = "Rendering %s views   ·   %d / %d" % [group, rows.size() + 1, PER_SPECIES * 3 + PAIRS + NEGATIVES]
	var path := "%s_%04d.png" % [group, index]
	var split := "val" if index % 9 == 0 else "train"
	# Opt-in recovery of an interrupted run with the same seed and scene.
	# Recreate all poses so resuming consumes exactly the same random stream.
	if resume and FileAccess.file_exists(base.path_join(path)):
		var existing := Image.load_from_file(base.path_join(path))
		if existing and existing.get_size() == Vector2i(320, 240):
			rows.append({"path": path, "split": split, "labels": labels})
			return
	# Wait for the changed transforms to reach the renderer before readback.
	# A forced draw in the same process tick can reuse the previous pose.
	await RenderingServer.frame_post_draw
	await RenderingServer.frame_post_draw
	var frame: Image = dataset_camera.viewport.get_texture().get_image()
	if not frame or frame.save_png(base.path_join(path)) != OK:
		push_error("Failed to save training frame")
		get_tree().quit(1)
		return
	rows.append({"path": path, "split": split, "labels": labels})
