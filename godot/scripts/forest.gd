extends "res://scripts/woodland.gd"
## Visual client only: every robot link pose comes from CPU MuJoCo.

const API := "http://127.0.0.1:8765"
const SOCKET_URL := "ws://127.0.0.1:8765/ws"
const CREAM := Color("fff8e7")
const MUTED := Color("bdd4ca")
const GOLD := Color("ffbd65")
const PANEL := Color("102c2aef")
const BORDER := Color("9ec9b940")

var robot_root := Node3D.new()
var pip := preload("res://scripts/pip.gd").new()
var pip_enabled := false
var classic_parts: Array[MeshInstance3D] = []
var foot_contacts: Array[Dictionary] = []
var model_button: Button
var wildlife_button: Button
var view_button: Button
var last_map_update_ms := 0
var online_state := -1
var interpreter := ""
var request_generation := 0
var robot_bodies: Dictionary = {}
var pose_targets: Dictionary = {}
var animals: Array[Dictionary] = []
var camera := Camera3D.new()
var socket := WebSocketPeer.new()
var preview_only := false
var retry_clock := 0.0
var last_state_ms := 0
var robot_position := Vector3(0.0, 0.12, 0.0)
var orbit_yaw := 0.64
var orbit_pitch := 0.19
var camera_distance := 0.93
var overview := false
var focus_index := -1
var closeup_yaw := 0.52
var closeup_pitch := 0.11
var closeup_zoom := 1.0
var hud := CanvasLayer.new()
var camera_initialized := false
var status_label: Label
var telemetry_label: Label
var transcript_label: Label
var connection_label: Label
var input_field: LineEdit
var controls_hint: Label
var restore_button: Button
var stop_button: Button
var voice_button: Button
var minimap: Control
var voice_recording := false
var voice_pending := false
var pending_requests := 0
var elapsed := 0.0
var screenshots_path := ""
var screenshot_frames := 0
var measured_frames := 0
var measured_seconds := 0.0
var frame_times_ms := PackedFloat32Array()
var previous_frame_us := 0
var peak_primitives := 0.0
var peak_draw_calls := 0.0
var robot_camera: Node
var robot_camera_button: Button
var camera_enabled_at_start := true
var raw_camera_capture := ""
var screenshot_after_seconds := 0.0
var screenshot_started := false
var started_ms := 0
var previous_process_ms := 0
var keep_open_after_capture := false
var camera_debug_directory := ""

func _ready() -> void:
	started_ms = Time.get_ticks_msec()
	previous_process_ms = started_ms
	# Compositors can block vsync for covered/minimized windows. Perception and
	# websocket polling must continue even when the spectator view is not visible.
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	Engine.max_fps = 60
	for argument in OS.get_cmdline_user_args():
		if argument == "--preview":
			preview_only = true
		if argument == "--pip":
			pip_enabled = true
		if argument.begins_with("--distance="):
			camera_distance = clampf(float(argument.trim_prefix("--distance=")), 0.45, 12.0)
		if argument.begins_with("--yaw="):
			orbit_yaw = float(argument.trim_prefix("--yaw="))
		if argument.begins_with("--focus="):
			focus_index = int(argument.trim_prefix("--focus="))
		if argument == "--hide-hud":
			hud.hide()
		if argument.begins_with("--camera-debug-dir="):
			camera_debug_directory = argument.trim_prefix("--camera-debug-dir=")
		if argument == "--keep-open-after-capture":
			keep_open_after_capture = true
		if argument.begins_with("--screenshot="):
			screenshots_path = argument.trim_prefix("--screenshot=")
		if argument == "--overview":
			overview = true
		if argument == "--no-camera":
			camera_enabled_at_start = false
		if argument == "--camera":
			camera_enabled_at_start = true
		if argument.begins_with("--camera-frame="):
			raw_camera_capture = argument.trim_prefix("--camera-frame=")
		if argument.begins_with("--capture-after="):
			screenshot_after_seconds = float(argument.trim_prefix("--capture-after="))
	world = _read_json("res://assets/world.json")
	rng.seed = int(world.get("seed", 42))
	_build_lighting()
	_build_ground()
	_build_trees()
	_build_grass()
	_build_ferns()
	_build_detail()
	_build_animals()
	if focus_index >= animals.size():
		focus_index = -1
	_build_robot()
	_build_camera()
	_build_interface()
	if not preview_only:
		socket.connect_to_url(SOCKET_URL)
	if not FileAccess.file_exists("res://assets/robot/robot.json"):
		status_label.text = "Robot assets missing · run microduck setup"
	print("FOREST_READY size_m=", world.get("size_m", 100), " trees=", world.get("trees", []).size(), " bodies=", robot_bodies.size())

func _read_json(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		push_warning("Missing asset manifest: " + path)
		return {}
	var parsed = JSON.parse_string(FileAccess.get_file_as_string(path))
	return parsed if parsed is Dictionary else {}

func _build_animals() -> void:
	for data in world.get("animals", []):
		var animal := preload("res://scripts/wildlife.gd").new()
		animal.setup(data, rng.randf() * TAU)
		add_child(animal)
		animals.append({"root": animal, "kind": animal.kind})
		var size_value := Vector2(0.53, 0.67)
		match animal.kind:
			"fox": size_value = Vector2(0.67, 1.3)
			"deer", "fawn": size_value = Vector2(1.03, 1.69)
		var contact := _contact(animal.position + Vector3.UP * 0.002, size_value.x, size_value.y, 0.50)
		contact.rotation.y = animal.rotation.y
		contact.layers = 2

func _build_robot() -> void:
	robot_root.name = "Robot"
	robot_root.rotation.x = -PI / 2.0
	add_child(robot_root)
	var model := _read_json("res://assets/robot/robot.json")
	for body_data in model.get("bodies", []):
		var body := Node3D.new()
		body.name = str(body_data.name)
		body.position = _vector(body_data.position)
		body.quaternion = _quaternion(body_data.quaternion)
		robot_root.add_child(body)
		robot_bodies[body.name] = body
		for geometry in body_data.get("geoms", []):
			var mesh_path := str(geometry.mesh)
			if not ResourceLoader.exists(mesh_path):
				push_warning("Missing robot mesh: " + mesh_path)
				continue
			var color: Array = geometry.get("rgba", [0.75, 0.75, 0.7, 1.0])
			var paint := Color(float(color[0]), float(color[1]), float(color[2]), float(color[3]))
			# Keep surface detail on the light top panels under the warm key light.
			if paint.get_luminance() > 0.65:
				paint = paint.darkened(0.13)
			var material := _material(paint, 0.51)
			var part := _mesh(body, load(mesh_path), _vector(geometry.position), Vector3.ONE, material)
			classic_parts.append(part)
			part.layers = 2  # Spectator sees the robot; its head camera does not see its own shell.
			part.quaternion = _quaternion(geometry.quaternion)
			if geometry.has("scale"):
				part.scale = _vector(geometry.scale)

	if not robot_bodies.has("jaw_soft"):
		return
	pip.build(robot_bodies)
	_show_model()
	for side in [-1, 1]:
		var ankle: Node3D = robot_bodies["ankle_left" if side < 0 else "ankle_right"]
		var contact := _contact(Vector3.ZERO, 0.123, 0.094, 0.53)
		contact.layers = 2
		foot_contacts.append({
			"node": contact, "ankle": ankle,
			"offset": ankle.to_local(Vector3(0.007, 0.003, side * 0.042)),
		})

func _show_model() -> void:
	for part in classic_parts:
		part.visible = not pip_enabled
	pip.set_visible(pip_enabled)
	if model_button:
		model_button.text = "Use Microduck   M" if pip_enabled else "Use Pip   M"

func _toggle_model() -> void:
	pip_enabled = not pip_enabled
	_show_model()

func _vector(values: Array) -> Vector3:
	return Vector3(float(values[0]), float(values[1]), float(values[2]))

func _quaternion(values: Array) -> Quaternion:
	return Quaternion(float(values[1]), float(values[2]), float(values[3]), float(values[0])).normalized()

func _build_camera() -> void:
	camera.fov = 52.0
	camera.near = 0.01
	camera.far = 160.0
	add_child(camera)
	camera.current = true

func _style(color: Color, radius := 12, border := Color.TRANSPARENT, padding := 12) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = color
	style.set_corner_radius_all(radius)
	style.set_content_margin_all(padding)
	style.content_margin_left = padding + 4
	style.content_margin_right = padding + 4
	style.border_color = border
	style.set_border_width_all(1)
	return style


func _label(text_value: String, font_size: int, color := CREAM) -> Label:
	var label := Label.new()
	label.text = text_value
	label.add_theme_font_size_override("font_size", font_size)
	label.add_theme_color_override("font_color", color)
	return label


func _button(text_value: String, callback: Callable, accent := false) -> Button:
	var button := Button.new()
	button.text = text_value
	button.focus_mode = Control.FOCUS_NONE
	button.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	button.add_theme_stylebox_override("normal", _style(GOLD if accent else PANEL, 10, BORDER))
	button.add_theme_stylebox_override("hover", _style(Color("ffda92") if accent else Color("315552"), 10, GOLD))
	button.add_theme_stylebox_override("pressed", _style(Color("eca858") if accent else Color("28615c"), 10))
	for key in ["font_color", "font_hover_color", "font_pressed_color"]:
		button.add_theme_color_override(key, Color("132d2e") if accent else CREAM)
	button.add_theme_font_size_override("font_size", 16)
	button.pressed.connect(callback)
	return button


func _build_interface() -> void:
	add_child(hud)
	var root := Control.new()
	root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hud.add_child(root)
	var header := HBoxContainer.new()
	header.set_anchors_and_offsets_preset(Control.PRESET_TOP_WIDE)
	header.offset_left = 24
	header.offset_right = -24
	header.offset_top = 22
	header.add_theme_constant_override("separation", 9)
	root.add_child(header)
	var identity := PanelContainer.new()
	identity.add_theme_stylebox_override("panel", _style(PANEL, 14, BORDER, 10))
	header.add_child(identity)
	var title_row := HBoxContainer.new()
	title_row.add_theme_constant_override("separation", 12)
	identity.add_child(title_row)
	var mark := Control.new()
	mark.custom_minimum_size = Vector2(44, 44)
	mark.draw.connect(_draw_mark.bind(mark))
	title_row.add_child(mark)
	var title := VBoxContainer.new()
	title.add_theme_constant_override("separation", 0)
	title_row.add_child(title)
	title.add_child(_label("Pip Forest", 22))
	connection_label = _label("Connecting…", 12, GOLD)
	connection_label.custom_minimum_size.x = 132
	title.add_child(connection_label)
	var spacer := Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(spacer)
	model_button = _button("", _toggle_model)
	model_button.tooltip_text = "Press M to switch shells. The walking policy and camera stay the same.\nMicroduck © Pollen Robotics · CC BY-NC-SA 4.0 · Unofficial demo"
	header.add_child(model_button)
	_show_model()
	wildlife_button = _button("Wildlife   F", _next_animal)
	wildlife_button.tooltip_text = "Cycle through the four animals, then return to the robot."
	header.add_child(wildlife_button)
	view_button = _button("Overview   C", _toggle_camera)
	header.add_child(view_button)
	robot_camera_button = _button("Camera on   V", func(): robot_camera.toggle())
	header.add_child(robot_camera_button)
	for button in [model_button, wildlife_button, view_button, robot_camera_button]:
		button.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	_update_view_labels()
	minimap = preload("res://scripts/minimap.gd").new()
	minimap.set_anchors_and_offsets_preset(Control.PRESET_TOP_RIGHT)
	minimap.offset_left = -214
	minimap.offset_right = -24
	minimap.offset_top = 104
	minimap.offset_bottom = 294
	minimap.trees = world.get("trees", [])
	minimap.landmarks = world.get("landmarks", {})
	minimap.paths = world.get("paths", {})
	root.add_child(minimap)

	var bottom := PanelContainer.new()
	bottom.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
	bottom.offset_left = 24
	bottom.offset_right = -24
	bottom.offset_top = -168
	bottom.offset_bottom = -22
	bottom.add_theme_stylebox_override("panel", _style(PANEL, 16, BORDER, 14))
	root.add_child(bottom)
	var column := VBoxContainer.new()
	column.add_theme_constant_override("separation", 10)
	bottom.add_child(column)
	var info := HBoxContainer.new()
	column.add_child(info)
	status_label = _label("Preview · start the service to walk", 19)
	status_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	status_label.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	info.add_child(status_label)
	telemetry_label = _label("Microduck © Pollen Robotics  ·  CC BY-NC-SA 4.0", 14, MUTED)
	info.add_child(telemetry_label)
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	column.add_child(row)
	input_field = LineEdit.new()
	input_field.keep_editing_on_text_submit = true
	input_field.max_length = 2000
	input_field.placeholder_text = "Describe where to go or how to move"
	input_field.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	input_field.add_theme_font_size_override("font_size", 17)
	input_field.add_theme_color_override("font_color", CREAM)
	input_field.add_theme_color_override("font_placeholder_color", MUTED)
	input_field.add_theme_stylebox_override("normal", _style(Color("203d3b"), 9, BORDER))
	input_field.add_theme_stylebox_override("focus", _style(Color("254440"), 9, GOLD))
	input_field.text_submitted.connect(_submit_text)
	row.add_child(input_field)
	var send_button := _button("Send  ↗", func(): _submit_text(input_field.text), true)
	send_button.name = "SendCommand"
	row.add_child(send_button)
	voice_button = _button("Hold to talk", func(): pass)
	voice_button.button_down.connect(_voice_start)
	voice_button.button_up.connect(_voice_stop)
	row.add_child(voice_button)
	stop_button = _button("■  Stop   Space", _stop)
	stop_button.custom_minimum_size.x = stop_button.get_minimum_size().x
	stop_button.add_theme_stylebox_override("normal", _style(Color("6f3932"), 10, Color("ae6754")))
	row.add_child(stop_button)
	row.add_child(_button("Reset   R", func(): _request("/reset", {})))
	var hints := HBoxContainer.new()
	hints.add_theme_constant_override("separation", 16)
	column.add_child(hints)
	transcript_label = _label("Type a command or hold the talk button to speak.", 14, MUTED)
	transcript_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	transcript_label.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	hints.add_child(transcript_label)
	hints.add_child(_label("M  ·  Switch shell", 14, GOLD))
	controls_hint = _label("", 14, MUTED)
	hints.add_child(controls_hint)
	input_field.editing_toggled.connect(_update_typing_hint)
	_update_typing_hint(false)
	# This recovery button is independent of the layer it brings back.
	var recovery := CanvasLayer.new()
	recovery.layer = hud.layer + 1
	add_child(recovery)
	restore_button = _button("Show controls   Esc", _show_controls)
	recovery.add_child(restore_button)
	restore_button.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_RIGHT)
	restore_button.offset_left = -236
	restore_button.offset_right = -24
	restore_button.offset_top = -72
	restore_button.offset_bottom = -22
	restore_button.hide()  # Preserve clean captures started with --hide-hud.
	robot_camera = preload("res://scripts/robot_camera.gd").new()
	add_child(robot_camera)
	var has_head := robot_bodies.has("jaw_soft")
	robot_camera.preview_only = preview_only
	robot_camera.setup(self, root, robot_bodies.get("jaw_soft", robot_root), robot_camera_button, camera_enabled_at_start and has_head)
	robot_camera_button.disabled = not has_head
	model_button.disabled = not has_head
	robot_camera.raw_capture_path = raw_camera_capture
	robot_camera.debug_capture_directory = camera_debug_directory


func _draw_mark(mark: Control) -> void:
	var c := mark.size / 2
	mark.draw_circle(c, 22, GOLD, true, -1, true)
	mark.draw_line(c + Vector2(0, 4), c + Vector2(0, -8), PANEL, 2.5, true)
	for s in [-1, 1]:
		var leaf := PackedVector2Array()
		for i in 18:
			var a := TAU * i / 18.0
			var p := Vector2(6.3 * cos(a), 3.5 * sin(a)).rotated(s * -0.66)
			leaf.append(c + Vector2(s * 4.7, -9.8) + p)
		mark.draw_colored_polygon(leaf, PANEL)
	mark.draw_style_box(_style(PANEL, 7, Color.TRANSPARENT, 0), Rect2(c - Vector2(14, 4), Vector2(28, 17)))
	for s in [-1, 1]:
		mark.draw_line(c + Vector2(s * 5, 2), c + Vector2(s * 5, 7), CREAM, 3.5, true)


func _update_view_labels() -> void:
	view_button.text = "Follow   C" if overview or focus_index >= 0 else "Overview   C"
	wildlife_button.text = "Wildlife   F"
	if focus_index >= 0:
		wildlife_button.text = "%s   F" % str(animals[focus_index].root.name).capitalize()

func _toggle_camera() -> void:
	if focus_index >= 0:
		focus_index = -1
		overview = false
		camera_initialized = false
		_update_view_labels()
		return
	overview = not overview
	_update_view_labels()

func _next_animal() -> void:
	focus_index = focus_index + 1 if focus_index + 1 < animals.size() else -1
	overview = false
	camera_initialized = false
	closeup_yaw = 0.52
	closeup_pitch = 0.11
	closeup_zoom = 1.0
	_update_view_labels()

func _update_typing_hint(editing: bool) -> void:
	controls_hint.text = "Enter to send    /    Esc for shortcuts" if editing else "Enter to type    /    Right-drag to orbit    /    Scroll to zoom    /    F10 to hide"
	stop_button.text = "■  Stop" if editing else "■  Stop   Space"


func _show_controls() -> void:
	hud.show()
	restore_button.hide()


func _focus_command() -> void:
	_show_controls()
	input_field.grab_focus()
	input_field.edit()


func _submit_text(text_value: String) -> void:
	if text_value.strip_edges().is_empty():
		return
	# Keep editing for the next sentence. Otherwise letters trigger game actions.
	input_field.clear()
	_focus_command()
	transcript_label.text = "You: “" + text_value + "”"
	status_label.add_theme_color_override("font_color", CREAM)
	status_label.text = "Raon is planning…" if interpreter == "Raon" else "Reading your command…"
	_request("/command", {"text": text_value})

func _stop() -> void:
	status_label.text = "Stopping…"
	voice_recording = false
	voice_pending = false
	voice_button.text = "Hold to talk"
	_request("/stop", {})

func _voice_start() -> void:
	if voice_recording or voice_pending:
		return
	voice_pending = true
	voice_button.text = "Starting mic…"
	_request("/voice/start", {}, func(success: bool):
		voice_pending = false
		voice_recording = success
		voice_button.text = "● Listening…" if success else "Hold to talk"
		if success and not voice_button.button_pressed:
			_voice_stop()
	)

func _voice_stop() -> void:
	if not voice_recording:
		return
	voice_recording = false
	voice_button.text = "Transcribing…"
	voice_pending = true
	_request("/voice/stop", {}, func(_success: bool):
		voice_pending = false
		voice_button.text = "Hold to talk"
	)

func _request(path: String, payload: Dictionary, completion: Callable = Callable()) -> void:
	if preview_only:
		status_label.text = "Preview only · run microduck demo to walk"
		if completion.is_valid():
			completion.call(false)
		return
	request_generation += 1
	var generation := request_generation
	var request := HTTPRequest.new()
	request.timeout = 120.0 if path in ["/command", "/voice/stop"] else 10.0
	add_child(request)
	pending_requests += 1
	request.request_completed.connect(func(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray):
		pending_requests -= 1
		var response = JSON.parse_string(body.get_string_from_utf8())
		var success := result == HTTPRequest.RESULT_SUCCESS and response_code >= 200 and response_code < 300
		if generation != request_generation:
			# A newer request owns the status and transcript.
			if completion.is_valid():
				completion.call(false)
			request.queue_free()
			return
		if not success:
			var message := "Service unavailable · run microduck serve"
			if response is Dictionary:
				message = str(response.get("detail", response.get("error", message)))
			status_label.text = message
			status_label.tooltip_text = message
		elif response is Dictionary:
			if response.has("transcript"):
				transcript_label.text = "Heard: “" + str(response.transcript) + "”"
			status_label.text = str(response.get("status", response.get("message", "Command received")))
		if completion.is_valid():
			completion.call(success)
		request.queue_free()
	)
	var error := request.request(API + path, ["Content-Type: application/json"], HTTPClient.METHOD_POST, JSON.stringify(payload))
	if error != OK:
		pending_requests -= 1
		status_label.text = "Cannot reach simulation service"
		if completion.is_valid():
			completion.call(false)
		request.queue_free()

func _input(event: InputEvent) -> void:
	if not input_field:
		return
	if event is InputEventMouseButton and event.pressed and input_field.has_focus():
		if event.button_index == MOUSE_BUTTON_LEFT and not input_field.get_global_rect().has_point(event.position):
			input_field.release_focus()
	if not event is InputEventKey or not event.pressed or event.echo:
		return
	# Handle Escape before the line editor can consume it.
	if event.keycode == KEY_ESCAPE:
		input_field.release_focus()
		_show_controls()
		get_viewport().set_input_as_handled()
	elif event.keycode == KEY_F10:
		if hud.visible:
			input_field.release_focus()
			hud.hide()
			restore_button.show()
		else:
			_show_controls()
		get_viewport().set_input_as_handled()


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.is_mouse_button_pressed(MOUSE_BUTTON_RIGHT):
		if focus_index >= 0:
			closeup_yaw -= event.relative.x * 0.006
			closeup_pitch = clampf(closeup_pitch + event.relative.y * 0.004, -0.12, 1.3)
			return
		orbit_yaw -= event.relative.x * 0.006
		orbit_pitch = clampf(orbit_pitch + event.relative.y * 0.004, 0.05, 1.3)
	if event is InputEventMouseButton and event.pressed:
		if focus_index >= 0:
			if event.button_index in [MOUSE_BUTTON_WHEEL_UP, MOUSE_BUTTON_WHEEL_DOWN]:
				closeup_zoom = clampf(closeup_zoom * (0.9 if event.button_index == MOUSE_BUTTON_WHEEL_UP else 1.1), 0.57, 4.0)
			return
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			camera_distance = maxf(0.45, camera_distance * 0.9)
		if event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			camera_distance = minf(12.0, camera_distance * 1.1)
	if event is InputEventKey and event.pressed and not event.echo:
		if input_field.has_focus() or event.ctrl_pressed or event.alt_pressed or event.meta_pressed:
			return
		match event.keycode:
			KEY_ENTER, KEY_KP_ENTER: _focus_command()
			KEY_SPACE: _stop()
			KEY_R: _request("/reset", {})
			KEY_C: _toggle_camera()
			KEY_F: _next_animal()
			KEY_M:
				if not model_button.disabled:
					_toggle_model()
			KEY_H:
				if not hud.visible:
					_show_controls()
			KEY_V:
				if not robot_camera_button.disabled:
					robot_camera.toggle()

func _show_command(state: Dictionary) -> void:
	# Keep the explanation on the main line. The smaller line can still show
	# exactly what was typed or transcribed, even if a plan was rejected.
	var message := str(state.get("status", "Exploring the woodland"))
	var problem := str(state.get("error", ""))
	var intent = state.get("intent")
	var step := int(state.get("plan_step", 0))
	var count := int(state.get("plan_length", 0))
	var warning: bool = not problem.is_empty() or (intent is Dictionary and intent.has("reason"))
	if not problem.is_empty():
		message = problem
	elif step > 0 and intent is Dictionary:
		if count > 1:
			message = "Step %d/%d   ·   %s" % [step, count, message]
		if intent.action in ["turn", "walk", "wait", "follow"] and not intent.has("angle_deg") and not intent.has("distance_m"):
			message += "   ·   %d s" % ceili(float(state.get("command_remaining", 0)))
		var next := str(state.get("next_action", ""))
		if not next.is_empty():
			message += "   →   " + next
	status_label.text = message
	status_label.tooltip_text = message
	var tint := GOLD if warning else CREAM
	if status_label.get_theme_color("font_color") != tint:
		status_label.add_theme_color_override("font_color", tint)
	var transcript := str(state.get("transcript", ""))
	if not transcript.is_empty():
		transcript_label.text = "Heard: “" + transcript + "”"
	else:
		transcript_label.text = "Type a command or hold the talk button to speak."
	transcript_label.tooltip_text = transcript


func _receive_state() -> void:
	socket.poll()
	if socket.get_ready_state() == WebSocketPeer.STATE_OPEN:
		while socket.get_available_packet_count() > 0:
			var packet := socket.get_packet()
			if socket.get_available_packet_count() > 0:
				continue  # Only apply the newest state after a delayed render frame.
			var state = JSON.parse_string(packet.get_string_from_utf8())
			if not state is Dictionary:
				continue
			last_state_ms = Time.get_ticks_msec()
			var next_interpreter := str(state.get("interpreter", ""))
			if next_interpreter != interpreter:
				interpreter = next_interpreter
				online_state = -1
				input_field.placeholder_text = "Describe a move or a sequence of moves" if interpreter == "Raon" else "Try “walk forward for five seconds”"
			robot_camera.receive_state(state)
			pose_targets = state.get("bodies", {})
			if state.has("position"):
				var position_value := _vector(state.position)
				robot_position = Vector3(position_value.x, position_value.z, -position_value.y)
				minimap.robot_position = Vector2(position_value.x, -position_value.y)
			if state.has("quaternion"):
				var q := _quaternion(state.quaternion)
				var forward := Basis(q) * Vector3.RIGHT
				minimap.robot_heading = atan2(forward.y, forward.x)
			var refresh := last_state_ms - last_map_update_ms >= 100
			if refresh:
				last_map_update_ms = last_state_ms
				minimap.route = state.get("route", [])
				minimap.queue_redraw()
			if refresh and state.has("velocity"):
				var velocity := _vector(state.velocity)
				telemetry_label.text = "%.2f m/s  ·  %.1f, %.1f m  ·  %s" % [Vector2(velocity.x, velocity.y).length(), robot_position.x, -robot_position.z, "Upright" if state.get("upright", true) else "Recovering / reset available"]
			if pending_requests == 0 and refresh:
				_show_command(state)
	var online := last_state_ms > 0 and Time.get_ticks_msec() - last_state_ms < 2000
	if online_state != int(online):
		online_state = int(online)
		var mode := "Raon commands" if interpreter == "Raon" else "Local commands"
		connection_label.text = "●  " + mode if online else "○  Offline preview"
		connection_label.tooltip_text = "Raon receives text, camera descriptions and a map summary through Zoicode." if online and interpreter == "Raon" else "Commands stay on this computer."
		connection_label.add_theme_color_override("font_color", Color("9aebbd") if online else GOLD)
	if not online and pending_requests == 0 and last_state_ms > 0:
		status_label.text = "Connection lost · movement display paused"

func _process(delta: float) -> void:
	var now_ms := Time.get_ticks_msec()
	var wall_delta := maxf(0.0, float(now_ms - previous_process_ms) / 1000.0)
	previous_process_ms = now_ms
	elapsed = float(now_ms - started_ms) / 1000.0
	var now_us := Time.get_ticks_usec()
	if elapsed > 2.0 and previous_frame_us > 0 and not screenshot_started and not screenshots_path.is_empty():
		var frame_ms := (now_us - previous_frame_us) / 1000.0
		measured_frames += 1
		measured_seconds += frame_ms / 1000.0
		frame_times_ms.append(frame_ms)
		peak_primitives = maxf(peak_primitives, Performance.get_monitor(Performance.RENDER_TOTAL_PRIMITIVES_IN_FRAME))
		peak_draw_calls = maxf(peak_draw_calls, Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME))
	previous_frame_us = now_us if elapsed > 2.0 else 0
	_receive_state()
	retry_clock += wall_delta
	var connection_stale := last_state_ms > 0 and now_ms - last_state_ms > 8000
	if not preview_only and retry_clock > 3.0 and (socket.get_ready_state() == WebSocketPeer.STATE_CLOSED or connection_stale):
		socket.close()
		socket = WebSocketPeer.new()
		socket.connect_to_url(SOCKET_URL)
		retry_clock = 0.0
	for body_name in pose_targets:
		if not robot_bodies.has(body_name):
			continue
		var body: Node3D = robot_bodies[body_name]
		var target: Dictionary = pose_targets[body_name]
		var blend := 1.0 - exp(-35.0 * delta)
		body.position = body.position.lerp(_vector(target.position), blend)
		body.quaternion = body.quaternion.slerp(_quaternion(target.quaternion), blend)
	if pip_enabled and pip.eyes:
		pip.blink(elapsed)
	for foot in foot_contacts:
		var at: Vector3 = foot.ankle.to_global(foot.offset)
		foot.node.position = Vector3(at.x, 0.001, at.z)
		foot.node.visible = at.y < 0.047
		foot.node.rotation.y = atan2(-foot.ankle.global_basis.x.z, foot.ankle.global_basis.x.x)
	for animal in animals:
		animal.root.pose(elapsed)
	_update_camera(delta)
	robot_camera.tick(wall_delta)
	if not screenshots_path.is_empty():
		screenshot_frames += 1
		if not screenshot_started and ((screenshot_after_seconds > 0.0 and elapsed >= screenshot_after_seconds) or (screenshot_after_seconds <= 0.0 and screenshot_frames >= 180)):
			screenshot_started = true
			_capture_screenshot()

func _update_camera(delta: float) -> void:
	annotations.visible = hud.visible and focus_index < 0
	if focus_index >= 0:
		var animal: Node3D = animals[focus_index].root
		var height := 0.46
		match animals[focus_index].kind:
			"fox": height = 0.69
			"deer", "fawn": height = 1.41
		var center := animal.position + Vector3.UP * height * (0.43 if hud.visible else 0.51)
		var yaw := animal.rotation.y + closeup_yaw
		var direction := Vector3(sin(yaw) * cos(closeup_pitch), sin(closeup_pitch), cos(yaw) * cos(closeup_pitch))
		camera.position = center + direction * height * closeup_zoom * (1.88 if hud.visible else 1.58)
		camera.look_at(center)
		return
	var target := robot_position + Vector3(0.0, 0.053 if pip_enabled else 0.027, 0.0)
	var distance := camera_distance
	var pitch := orbit_pitch
	if overview:
		distance = 5.0
		pitch = 0.30
		target.y = 0.15
	var offset := Vector3(cos(orbit_yaw) * cos(pitch), sin(pitch), sin(orbit_yaw) * cos(pitch)) * distance
	var wanted := target + offset
	if not camera_initialized or not screenshots_path.is_empty():
		camera.position = wanted
		camera_initialized = true
	else:
		camera.position = camera.position.lerp(wanted, 1.0 - exp(-6.0 * delta))
	camera.look_at(target)

func _capture_screenshot() -> void:
	# Render explicitly so capture works while the desktop window is minimized.
	RenderingServer.force_draw(false)
	var image := get_viewport().get_texture().get_image()
	if image == null or image.is_empty():
		push_error("Screenshot unavailable in headless renderer")
		get_tree().quit(1)
		return
	var error := image.save_png(screenshots_path)
	var metrics := {
		"average_fps": measured_frames / maxf(measured_seconds, 0.001),
		"measured_seconds": measured_seconds, "frames": measured_frames,
		"peak_draw_calls": peak_draw_calls, "peak_primitives": peak_primitives,
		"uploaded_frames": robot_camera.frame_id,
		"forced_captures": robot_camera.forced_captures,
		"capture_pack_ms": robot_camera.capture_timings.get("pixel_pack_ms", 0),
		"resolution": [get_viewport().size.x, get_viewport().size.y],
		"renderer": RenderingServer.get_current_rendering_method(),
		"device": RenderingServer.get_video_adapter_name(),
		"draw_calls": Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME),
		"primitives": Performance.get_monitor(Performance.RENDER_TOTAL_PRIMITIVES_IN_FRAME),
		"live_simulation": last_state_ms > 0 and Time.get_ticks_msec() - last_state_ms < 2000,
		"trees": world.get("trees", []).size(), "bodies": robot_bodies.size(),
		"camera": robot_camera.enabled, "overview": overview, "pip": pip_enabled,
	}
	if not frame_times_ms.is_empty():
		frame_times_ms.sort()
		metrics["median_ms"] = frame_times_ms[frame_times_ms.size() / 2]
		metrics["p95_ms"] = frame_times_ms[floori(frame_times_ms.size() * 0.95)]
	var metrics_file := FileAccess.open(screenshots_path + ".json", FileAccess.WRITE)
	if metrics_file:
		metrics_file.store_string(JSON.stringify(metrics, "  ") + "\n")
	print("RENDER_METRICS ", JSON.stringify(metrics))
	print("SCREENSHOT_SAVED ", screenshots_path, " result=", error)
	if not keep_open_after_capture:
		get_tree().quit(0 if error == OK else 1)
