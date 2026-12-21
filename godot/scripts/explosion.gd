extends Node3D
## Deterministic 20-second exploded assembly, suitable for Godot Movie Maker.
## Source geometry and its compiled poses are preserved exactly.

const DURATION := 20.0
const LIFT := Vector3(0, 0.20, 0)
const UP_AXIS := Basis(Vector3.RIGHT, -PI / 2.0)
var parts: Array[Dictionary] = []
var camera := Camera3D.new()
var clock := 0.0
var amount := 0.0
var still_time := -1.0
var still_path := ""
var capture_frames := 0
var overlay: Control
var mesh_cache: Dictionary = {}

func _ready() -> void:
	get_window().size = Vector2i(1920, 1080)
	get_viewport().content_scale_size = Vector2i(1920, 1080)
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--at="):
			still_time = float(arg.trim_prefix("--at="))
		if arg.begins_with("--still="):
			still_path = arg.trim_prefix("--still=")
	_build_stage()
	_build_model()
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.near = 0.01
	camera.far = 20
	add_child(camera)
	camera.current = true
	var canvas := CanvasLayer.new()
	add_child(canvas)
	overlay = Control.new()
	overlay.set_script(load("res://scripts/explosion_overlay.gd"))
	overlay.film = self
	canvas.add_child(overlay)
	print("EXPLOSION_READY components=", parts.size(), " duration=", DURATION)
	_pose(0.0 if still_time < 0.0 else still_time)

func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])

func _q(a: Array) -> Quaternion:
	return Quaternion(a[1], a[2], a[3], a[0]).normalized()

func _mat(color: Color, metallic := 0.0, roughness := 0.4) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = color
	m.metallic = metallic
	m.roughness = roughness
	return m

func _build_model() -> void:
	var model: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://assets/robot/robot.json"))
	for body in model.bodies:
		var body_pose := Transform3D(Basis(_q(body.quaternion)), _v(body.position))
		for geom in body.geoms:
			var node := MeshInstance3D.new()
			var mesh_name: String = str(geom.mesh).get_file().get_basename()
			node.name = str(body.name) + "_" + mesh_name + "_" + str(parts.size())
			if not mesh_cache.has(geom.mesh):
				mesh_cache[geom.mesh] = _cad_normals(load(geom.mesh))
			node.mesh = mesh_cache[geom.mesh]
			assert(node.mesh != null, "Missing mesh: " + str(geom.mesh))
			var local_pose := Transform3D(Basis(_q(geom.quaternion)), _v(geom.position))
			if geom.has("scale"):
				local_pose.basis = local_pose.basis.scaled(_v(geom.scale))
			var pose := Transform3D(UP_AXIS, LIFT) * body_pose * local_pose
			var rgba: Array = geom.rgba
			var metal := 0.65 if "bearing" in mesh_name else 0.08
			var material := _mat(Color(rgba[0], rgba[1], rgba[2]), metal)
			if mesh_name == "lens":
				material = _mat(Color("172b38"), 0.6, 0.12)
			node.material_override = material
			add_child(node)
			node.transform = pose
			var center := pose * node.mesh.get_aabb().get_center()
			var offset := _separation(str(body.name), mesh_name, center)
			parts.append({"node": node, "pose": pose, "center": center, "offset": offset, "name": mesh_name})

func _cad_normals(source: Mesh) -> ArrayMesh:
	# Imported STL vertices are shared across hard edges. Face normals preserve
	# machined corners instead of giving flat panels a melted appearance.
	var result := ArrayMesh.new()
	for surface in source.get_surface_count():
		var arrays := source.surface_get_arrays(surface)
		var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
		var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
		var output := PackedVector3Array()
		var output_normals := PackedVector3Array()
		var count := indices.size() if not indices.is_empty() else vertices.size()
		for triangle in range(0, count, 3):
			var a := indices[triangle] if not indices.is_empty() else triangle
			var b := indices[triangle + 1] if not indices.is_empty() else triangle + 1
			var c := indices[triangle + 2] if not indices.is_empty() else triangle + 2
			var normal := (vertices[b] - vertices[a]).cross(vertices[c] - vertices[a]).normalized()
			if normal.dot(normals[a] + normals[b] + normals[c]) < 0:
				normal = -normal
			for index in [a, b, c]:
				output.append(vertices[index])
				output_normals.append(normal)
		var clean: Array = []
		clean.resize(Mesh.ARRAY_MAX)
		clean[Mesh.ARRAY_VERTEX] = output
		clean[Mesh.ARRAY_NORMAL] = output_normals
		result.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, clean)
	return result

func _separation(body: String, part: String, center: Vector3) -> Vector3:
	var p := center - LIFT
	var side := 1.0 if p.z >= 0.0 else -1.0
	var d := Vector3(p.x * 0.65, (p.y - 0.14) * 0.9, p.z * 1.6)
	if body == "jaw_soft":
		d += Vector3(0.0, 0.13, 0.0)
		match part:
			"top_head_shell": d += Vector3(-0.035, 0.15, 0)
			"bottom_head_shell": d += Vector3(-0.045, -0.035, 0.09)
			"lens", "noenoeil": d += Vector3(0.18, 0.025, 0)
			"face_part": d += Vector3(0.12, 0.025, 0)
			"m12_lens_holder": d += Vector3(0.075, 0.025, 0)
			"pcb__raspberry_pi_zero_2_w": d += Vector3(-0.06, 0.10, -0.105)
			"elec_rpi_robot_hat_pcb": d += Vector3(-0.065, 0.055, -0.105)
			"speaker": d += Vector3(-0.135, 0.08, 0.02)
			"jaw", "jaw_soft", "soft_mouth_top":
				d += Vector3(0.12, -0.045 if part == "jaw" else -0.025, 0)
			"xl330": d += Vector3(-0.025, 0, side * 0.075)
			_: d += Vector3(0, 0, side * 0.025)
	elif "ankle" in body:
		d += Vector3(0.02, -0.045, side * 0.05)
		if "sole" in part: d.y -= 0.035
		elif "foot" in part: d.y -= 0.005
		else: d += Vector3(-0.03, 0.02, side * 0.04)
	elif "upper_leg" in body or body in ["leg", "leg_2"]:
		d += Vector3(-0.02, -0.01, side * 0.05)
		if "upper_leg_" in part: d.z += side * 0.07
		if part == "xl330": d.x += 0.025
	elif body == "trunk_base":
		match part:
			"left_shell", "right_shell": d += Vector3(0, 0.025, side * 0.19)
			"np_f970": d += Vector3(-0.19, 0.01, 0)
			"power_support": d += Vector3(-0.10, 0.01, 0)
			"banana_pcb_locker": d += Vector3(-0.13, 0.08, 0)
			_: d += Vector3(0, 0, side * 0.025)
	else:
		d += Vector3(0, 0.015, side * 0.035)
		if "bearing" in part: d.z += side * 0.025
	return d

func _build_stage() -> void:
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color("101923")
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color("b4c8dc")
	env.ambient_light_energy = 0.65
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	var world := WorldEnvironment.new()
	world.environment = env
	add_child(world)
	for config in [[Vector3(-45, -35, 0), Color("fff0da"), 1.5], [Vector3(-30, 140, 0), Color("9ccfff"), 0.9], [Vector3(-75, 40, 0), Color("ffffff"), 0.4]]:
		var light := DirectionalLight3D.new()
		light.rotation_degrees = config[0]
		light.light_color = config[1]
		light.light_energy = config[2]
		light.shadow_enabled = false
		add_child(light)
	var floor_mesh := PlaneMesh.new()
	floor_mesh.size = Vector2(200, 200)
	var floor_node := MeshInstance3D.new()
	floor_node.mesh = floor_mesh
	var floor_material := _mat(Color("111c28"), 0.0, 0.7)
	floor_material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	floor_node.material_override = floor_material
	floor_node.position.y = -0.055
	add_child(floor_node)
	# Fine reference grid, drawn as real geometry in the Godot scene.
	var grid := ImmediateMesh.new()
	var grid_material := _mat(Color("243341"))
	grid_material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	grid.surface_begin(Mesh.PRIMITIVE_LINES, grid_material)
	for i in range(-12, 13):
		var k := i * 0.1
		grid.surface_add_vertex(Vector3(k, -0.054, -1.2))
		grid.surface_add_vertex(Vector3(k, -0.054, 1.2))
		grid.surface_add_vertex(Vector3(-1.2, -0.054, k))
		grid.surface_add_vertex(Vector3(1.2, -0.054, k))
	grid.surface_end()
	var grid_node := MeshInstance3D.new()
	grid_node.mesh = grid
	add_child(grid_node)

func _ease(a: float, b: float, t: float) -> float:
	var u := clampf((t - a) / (b - a), 0, 1)
	return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)

func _pose(t: float) -> void:
	amount = _ease(3.0, 7.5, t) * (1.0 - _ease(13.0, 17.5, t))
	for part in parts:
		var pose: Transform3D = part.pose
		pose.origin += part.offset * amount
		part.node.transform = pose
	var orbit := 0.60 + 0.28 * sin((t / DURATION) * TAU - 0.8)
	var target := Vector3(0.0, 0.35 + amount * 0.045, 0)
	camera.position = target + Vector3(cos(orbit) * 1.7, 0.48, sin(orbit) * 1.7)
	camera.look_at(target)
	# Fit all transformed mesh bounds inside the title-safe picture area.
	# This also handles the off-center local origins in compiled CAD meshes.
	var inverse := camera.global_transform.affine_inverse()
	var low := Vector2(INF, INF)
	var high := Vector2(-INF, -INF)
	for part in parts:
		var box: AABB = part.node.mesh.get_aabb()
		for corner in 8:
			var p: Vector3 = inverse * (part.node.transform * box.get_endpoint(corner))
			low = low.min(Vector2(p.x, p.y))
			high = high.max(Vector2(p.x, p.y))
	var middle := (low + high) * 0.5
	camera.position += camera.basis.x * middle.x + camera.basis.y * middle.y
	camera.size = maxf((high.y - low.y) * 1080.0 / 650.0, (high.x - low.x) * 1080.0 / 1200.0)
	overlay.queue_redraw()

func anchor(mesh_name: String) -> Vector2:
	for part in parts:
		if part.name == mesh_name:
			return camera.unproject_position(part.center + part.offset * amount)
	return Vector2.ZERO

func _process(delta: float) -> void:
	if still_time >= 0:
		clock = still_time
	else:
		clock += delta
	_pose(clock)
	if still_path != "":
		capture_frames += 1
		if capture_frames == 8:
			await RenderingServer.frame_post_draw
			var result := get_viewport().get_texture().get_image().save_png(still_path)
			assert(result == OK, "Could not write preview")
			get_tree().quit()
	elif clock >= DURATION:
		if OS.has_feature("movie"):
			get_tree().quit()
		else:
			clock = 0.0
