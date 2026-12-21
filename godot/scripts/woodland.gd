extends Node3D
## Geometry is deterministic and shared with the offline camera scenes.
## Positions match the metre-scale MuJoCo world, with Y and Z exchanged.

var world: Dictionary = {}
var rng := RandomNumberGenerator.new()
var annotations := Node3D.new()
var ground_noise: ImageTexture


func _build_lighting() -> void:
	var environment := Environment.new()
	environment.background_mode = Environment.BG_SKY
	var sky := Sky.new()
	var material := ProceduralSkyMaterial.new()
	material.sky_top_color = Color("489ec2")
	material.sky_horizon_color = Color("d3dec0")
	material.ground_bottom_color = Color("779478")
	material.ground_horizon_color = Color("bacfa9")
	material.sun_angle_max = 8.0
	sky.sky_material = material
	environment.sky = sky
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color("c6d5e0")
	environment.ambient_light_energy = 0.365
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.fog_enabled = true
	environment.fog_light_color = Color("779c93")
	environment.fog_density = 0.028
	environment.fog_sky_affect = 0.36
	environment.fog_sun_scatter = 0.05
	var we := WorldEnvironment.new()
	we.environment = environment
	add_child(we)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-50, 38, 0)
	sun.light_color = Color("ffe6c5")
	sun.light_energy = 0.284
	sun.shadow_enabled = true
	sun.shadow_bias = 0.035
	sun.shadow_normal_bias = 0.7
	sun.directional_shadow_max_distance = 14.0
	sun.directional_shadow_split_1 = 0.16
	sun.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
	add_child(sun)
	var fill := DirectionalLight3D.new()
	fill.rotation_degrees = Vector3(-32, -135, 0)
	fill.light_color = Color("c0deff")
	fill.light_energy = 0.136
	add_child(fill)
	# One small seamless mip chain drives dirt grain, dapple and leaf mottling.
	var noise := FastNoiseLite.new()
	noise.seed = int(world.get("seed", 42))
	noise.frequency = 0.044
	noise.fractal_octaves = 4
	var pixels := noise.get_seamless_image(256, 256)
	pixels.generate_mipmaps()
	ground_noise = ImageTexture.create_from_image(pixels)


func _material(color: Color, roughness := 0.85) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = roughness
	return material


func _painted() -> StandardMaterial3D:
	var material := _material(Color.WHITE)
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	return material


func _mesh(parent: Node3D, mesh: Mesh, at: Vector3, scale_value: Vector3, material: Material) -> MeshInstance3D:
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	instance.position = at
	instance.scale = scale_value
	instance.material_override = material
	parent.add_child(instance)
	return instance


func _build_ground() -> void:
	var plane := PlaneMesh.new()
	var size_m := float(world.get("size_m", 100.0))
	plane.size = Vector2(size_m, size_m)
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/ground.gdshader")
	material.set_shader_parameter("grain", ground_noise)
	var ground := _mesh(self, plane, Vector3.ZERO, Vector3.ONE, material)
	ground.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var edge := BoxMesh.new()
	edge.size = Vector3(size_m, 0.1, size_m)
	_mesh(self, edge, Vector3(0, -0.06, 0), Vector3.ONE, _material(Color("273524")))


func _contact(at: Vector3, width: float, depth: float, density: float) -> MeshInstance3D:
	var plane := PlaneMesh.new()
	plane.size = Vector2(width, depth)
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/contact.gdshader")
	material.set_shader_parameter("density", density)
	var blob := _mesh(self, plane, at, Vector3.ONE, material)
	blob.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	return blob


func _multimesh(mesh: Mesh, poses: Array[Transform3D], material: Material, colors: Array[Color] = [], shadows := false, distance := 0.0, tile_size := 0.0) -> void:
	# Godot culls a MultiMesh as a single box. Keep distant tree groups coarse,
	# but cull ground cover in small tiles outside both cameras' useful range.
	var cells := {}
	for i in poses.size():
		var p := poses[i].origin
		var key := Vector2i.ZERO
		if tile_size > 0:
			key = Vector2i(floori(p.x / tile_size), floori(p.z / tile_size))
		if not cells.has(key):
			cells[key] = []
		cells[key].append(i)
	for ids in cells.values():
		var batch := MultiMesh.new()
		batch.transform_format = MultiMesh.TRANSFORM_3D
		batch.use_colors = not colors.is_empty()
		batch.mesh = mesh
		batch.instance_count = ids.size()
		for j in ids.size():
			batch.set_instance_transform(j, poses[ids[j]])
			if batch.use_colors:
				batch.set_instance_color(j, colors[ids[j]])
		var node := MultiMeshInstance3D.new()
		node.multimesh = batch
		node.material_override = material
		node.visibility_range_end = distance
		if not shadows:
			node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(node)


func _sphere(sides := 9, rings := 4) -> SphereMesh:
	var mesh := SphereMesh.new()
	mesh.radius = 1.0
	mesh.height = 2.0
	mesh.radial_segments = sides
	mesh.rings = rings
	return mesh


func _pine_skirt() -> ArrayMesh:
	# An uneven, upturned skirt of boughs, shaded from the centre outward.
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	const N := 24
	var rows := [[0.0, 0.03], [0.63, -0.21], [1.0, -0.32], [0.68, -0.01], [0.32, 0.26], [0.0, 0.6]]
	for j in rows.size():
		for i in N:
			var a := TAU * i / N + 0.055 * j
			var tip := j == 2 and i % 2 == 0
			var radius := float(rows[j][0]) * (1.16 if tip else 0.94) * (0.96 + 0.09 * sin(5 * a))
			var y := float(rows[j][1]) + (0.11 * sin(3 * a) - 0.11 if tip else 0.0)
			var radial := Vector3(cos(a), 0, sin(a))
			st.set_normal((radial + Vector3.UP * (-1.6 if j < 2 else 0.91)).normalized())
			st.add_vertex(radial * radius + Vector3.UP * y)
			if j > 0:
				var index := j * N + i
				var next := j * N + (i + 1) % N
				for v in [index - N, next - N, index, index, next - N, next]:
					st.add_index(v)
	return st.commit()


func _build_trees() -> void:
	var trunks: Array[Transform3D] = []
	var trunk_colors: Array[Color] = []
	var branches: Array[Transform3D] = []
	var leaves: Array[Transform3D] = []
	var colors: Array[Color] = []
	var pine_leaves: Array[Transform3D] = []
	var pine_colors: Array[Color] = []
	var shrubs: Array[Transform3D] = []
	var shrub_colors: Array[Color] = []
	for tree in world.get("trees", []):
		var p := Vector3(tree.x, 0, -tree.y)
		var r := float(tree.radius)
		var h := float(tree.height)
		var birch: bool = tree.kind == "birch"
		var pine: bool = tree.kind == "pine"
		var trunk_h := h * (0.97 if pine else 0.86)
		trunks.append(Transform3D(Basis.from_scale(Vector3(r, trunk_h, r)), p + Vector3.UP * trunk_h * 0.5))
		trunk_colors.append(Color("aeaa94") if birch else (Color("624032") if pine else Color("74503a")))
		if pine:
			var spread := h * rng.randf_range(0.16, 0.24)
			for layer in 6:
				var t := float(layer) / 5
				var span := spread * (1.0 - 0.65 * t)
				var size_value := Vector3(span, h * (0.235 - 0.08 * t), span)
				var axis := Basis(Vector3.UP, rng.randf() * TAU) * Basis.from_scale(size_value)
				pine_leaves.append(Transform3D(axis, p + Vector3.UP * h * (0.33 + 0.12 * layer)))
				pine_colors.append(Color("235343").lerp(Color("669556"), t * 0.80 + rng.randf() * 0.20))
		else:
			var tint := Color("8b983b") if birch else Color("508342")
			tint = tint.lerp(Color("e5b449"), rng.randf_range(0.0, 0.32))
			for cluster in 7:
				var a := cluster * 2.4 + rng.randf_range(-0.16, 0.16)
				var tier := float(cluster) / 6
				var offset := Vector3(cos(a), 0, sin(a)) * h * (0.21 - 0.18 * tier)
				var crown := p + offset + Vector3.UP * h * (0.60 + 0.40 * tier)
				var span := h * rng.randf_range(0.16, 0.25) * (0.84 if birch else 1.0)
				var size_value := Vector3(span, span * (1.1 if birch else 0.77), span)
				leaves.append(Transform3D(Basis.from_scale(size_value), crown))
				colors.append(tint * rng.randf_range(0.83, 1.07))
				var start := p + Vector3.UP * h * (0.39 + 0.24 * tier)
				var direction := crown - start
				var rotation_axis := Basis(Quaternion(Vector3.UP, direction.normalized()))
				var branch_basis := rotation_axis * Basis.from_scale(Vector3(r * 0.52, direction.length(), r * 0.52))
				branches.append(Transform3D(branch_basis, start.lerp(crown, 0.5)))
		for cluster in rng.randi_range(3, 7):
			var a := rng.randf() * TAU
			var origin := p + Vector3(cos(a), 0, sin(a)) * rng.randf_range(0.35, 1.5)
			if _on_path(Vector2(origin.x, origin.z), 0.65) or origin.length() < 4.5:
				continue
			var span := rng.randf_range(0.43, 1.16)
			var shape := Vector3(span, span * rng.randf_range(0.49, 0.95), span * 0.8)
			shrubs.append(Transform3D(Basis.from_scale(shape), origin + Vector3.UP * span * 0.18))
			shrub_colors.append(Color("234e40").lerp(Color("669339"), rng.randf()))
	var cylinder := CylinderMesh.new()
	cylinder.top_radius = 0.54
	cylinder.bottom_radius = 1
	cylinder.height = 1
	cylinder.radial_segments = 10
	var bark := ShaderMaterial.new()
	bark.shader = preload("res://shaders/bark.gdshader")
	bark.set_shader_parameter("grain", ground_noise)
	_multimesh(cylinder, trunks, bark, trunk_colors, true, 0, 25)
	var twigs := _material(Color("543e32"))
	_multimesh(cylinder, branches, twigs, [], false, 0, 25)
	var leaf := ShaderMaterial.new()
	leaf.shader = preload("res://shaders/foliage.gdshader")
	leaf.set_shader_parameter("grain", ground_noise)
	_multimesh(_sphere(), leaves, leaf, colors, false, 0, 25)
	_multimesh(_pine_skirt(), pine_leaves, leaf, pine_colors, false, 0, 25)
	_multimesh(_sphere(), shrubs, leaf, shrub_colors, false, 0, 20)


func _on_path(point: Vector2, extra := 0.0) -> bool:
	return point.length() < 2.0 + extra or absf(point.y + sin(point.x * 0.10) * 3.0) < 1.03 + extra


func _near_wildlife(p: Vector2) -> bool:
	for animal in world.get("animals", []):
		var q := Vector2(animal.x, -animal.y)
		if p.distance_squared_to(q) < (0.16 if animal.kind == "rabbit" else 0.40):
			return true
	return false


func _build_grass() -> void:
	var surface := SurfaceTool.new()
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	for i in 7:
		var a := i * 2.4
		var out := Vector3(cos(a), 0, sin(a))
		var side := Vector3(-sin(a), 0, cos(a))
		var foot := out * (i * 0.007)
		var tip := foot + out * (0.022 + i * 0.016) + Vector3.UP * (0.19 - 0.014 * i)
		var mid := foot.lerp(tip, 0.6) + Vector3.UP * 0.025
		var w := 0.010 + 0.0009 * i
		var l := foot - side * w
		var r := foot + side * w
		var a1 := mid - side * w * 0.61
		var a2 := mid + side * w * 0.61
		for v in [l, a1, r, r, a1, a2, a1, tip, a2]:
			surface.set_uv(Vector2(0.5, v.y / tip.y))
			surface.set_normal((Vector3.UP + out * 0.35).normalized())
			surface.add_vertex(v)
	var poses: Array[Transform3D] = []
	var colors: Array[Color] = []
	for i in 28000:
		var span := 16.0 if i < 14500 else 49.5
		var p := Vector2(rng.randf_range(-span, span), rng.randf_range(-span, span))
		if _on_path(p, rng.randf_range(-0.18, 0.26)):
			continue
		var h := rng.randf_range(0.29, 1.02)
		if p.length_squared() < 27.0 and _near_wildlife(p):
			h *= 0.22
		var orientation := Basis(Vector3.UP, rng.randf() * TAU).scaled(Vector3.ONE * h)
		poses.append(Transform3D(orientation, Vector3(p.x, 0.0, p.y)))
		colors.append(Color("588242").lerp(Color("d5cf5a"), rng.randf()))
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/grass.gdshader")
	_multimesh(surface.commit(), poses, material, colors, false, 18, 7)


func _scatter(mesh: Mesh, count: int, radius: float, min_scale: float, max_scale: float, material: Material, extra := 0.0) -> void:
	var poses: Array[Transform3D] = []
	for i in count:
		var p := Vector2(rng.randf_range(-radius, radius), rng.randf_range(-radius, radius))
		if extra > -1.0 and (_on_path(p, extra) or _near_wildlife(p)):
			continue
		if p.length() < 0.31:
			continue
		var scale_value := Vector3.ONE * rng.randf_range(min_scale, max_scale)
		var axis := Basis(Vector3.UP, rng.randf() * TAU).scaled(scale_value)
		poses.append(Transform3D(axis, Vector3(p.x, 0.001, p.y)))
	_multimesh(mesh, poses, material, [], false, 13.0, 8.0)


func _build_detail() -> void:
	var painted := _painted()
	var flower := preload("res://scripts/sculpt.gd").new()
	for i in 3:
		var a := i * 2.4
		var foot := Vector3(cos(a), 0, sin(a)) * 46.0
		var top := foot * 1.65 + Vector3.UP * (110 + 35 * i)
		var hue := [Color("fff4cc"), Color("ffbf31"), Color("ffefe4")]
		flower.rod(foot, top, 2.6, 1.8, Color("588236"), 4)
		flower.oval(top + Vector3.UP * 4, Vector3(9, 6, 9), Color("ee9420"), Basis.IDENTITY, 7, 4)
		for j in 6:
			var rot := Basis(Vector3.UP, TAU * j / 6)
			flower.oval(top + rot.z * 13, Vector3(7, 3, 12), hue[i], rot, 6, 4)
	_scatter(flower.build(), 445, 10.0, 0.52, 1.15, painted, -0.16)
	var stone := preload("res://scripts/sculpt.gd").new()
	stone.oval(Vector3.ZERO, Vector3(23, 9, 16), Color("aa8f6b"), Basis.IDENTITY, 7, 4)
	stone.oval(Vector3(25, 0, 20), Vector3(11, 6, 10), Color("c5ab81"), Basis.IDENTITY, 6, 4)
	_scatter(stone.build(), 460, 10, 0.18, 1.28, painted, -1.0)
	var litter := preload("res://scripts/sculpt.gd").new()
	for i in 3:
		var a := i * 2.38
		var rot := Basis(Vector3.UP, a)
		var at := rot.x * (32 + i * 63)
		var hue := [Color("bc6e23"), Color("eab244"), Color("94942e")]
		litter.oval(at, Vector3(9, 2.5, 23), hue[i], rot, 6, 4)
		litter.rod(at + rot.z * 5, at - rot.z * 31, 1, 0.8, Color("885c32"), 4)
	_scatter(litter.build(), 360, 7.5, 0.56, 1.4, painted, -1.0)
	add_child(annotations)
	for landmark in world.get("landmarks", {}):
		if str(landmark) == "home":
			continue
		var point: Array = world.landmarks[landmark]
		var post := preload("res://scripts/sculpt.gd").new()
		post.rod(Vector3.ZERO, Vector3.UP * 528, 27, 23, Color("744328"))
		post.rod(Vector3.UP * 436, Vector3.UP * 483, 26, 25, Color("ffbe43"))
		var marker := post.attach(self, painted, "Marker")
		marker.position = Vector3(float(point[0]), 0, -float(point[1]))
		var label := Label3D.new()
		label.layers = 2
		label.text = str(landmark).capitalize()
		label.font_size = 40
		label.pixel_size = 0.00145
		label.position = marker.position + Vector3(0, 0.59, 0)
		label.modulate = Color("fff1bd")
		label.outline_modulate = Color("162e26")
		label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		annotations.add_child(label)


func _build_ferns() -> void:
	var plant := preload("res://scripts/sculpt.gd").new()
	for i in 9:
		var a := TAU * i / 9
		var out := Vector3(cos(a), 0, sin(a))
		var side := Vector3(-out.z, 0, out.x)
		var tip := out * rng.randf_range(180, 305) + Vector3.UP * rng.randf_range(102, 248)
		var previous := Vector3.ZERO
		var tint := Color("276342").lerp(Color("8dbd51"), rng.randf())
		for leaf in range(1, 8):
			var t := leaf / 7.0
			var point := tip * t + Vector3.UP * sin(t * PI) * 84
			plant.rod(previous, point, 3, 2, tint, 4)
			previous = point
			for d in [-1.0, 1.0]:
				var end: Vector3 = point + side * d * sin(t * PI) * 56 + out * 38
				plant.rod(point, end, 13 - t * 6, 0, tint, 4)
	_scatter(plant.build(), 172, 13, 0.5, 1.1, _painted(), 0.15)
	var shrooms := preload("res://scripts/sculpt.gd").new()
	for p in [Vector3(-1.8, 0, 0.9), Vector3(1.7, 0, -1.05), Vector3(-0.8, 0, -1.8), Vector3(-1.18, 0, 1.65)]:
		for i in 3:
			var base: Vector3 = p * 1000 + Vector3(i * 62, 0, sin(i * 3.73) * 90)
			var h := rng.randf_range(46, 94)
			var cap := base + Vector3.UP * h
			shrooms.rod(base, cap, h * 0.21, h * 0.13, Color("ffebbd"))
			shrooms.loft(cap, [
				[-h * 0.09, 0, 0, 0, 0, Color("ffdda2")], [0, h * 0.58, h * 0.58],
				[h * 0.21, h * 0.48, h * 0.48], [h * 0.39, h * 0.30, h * 0.30], [h * 0.45, 0, 0],
			], Color("e44e21"), 12)
			for spot in 6:
				var a := spot * TAU / 6
				shrooms.oval(cap + Vector3(cos(a) * 0.38, 0.30, sin(a) * 0.38) * h, Vector3.ONE * h * 0.065, Color("ffecbc"), Basis.IDENTITY, 6, 4)
	shrooms.attach(self, _painted(), "Mushrooms")
