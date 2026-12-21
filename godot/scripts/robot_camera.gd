extends Node
## Pixel-only robot perception feed. No world object identities or positions leave here.

const API := "http://127.0.0.1:8765"
const IMAGE_SIZE := Vector2i(320, 240)
const VERTICAL_FOV := 70.0
const PREVIEW_PERIOD := 1.0 / 15.0

var viewport := SubViewport.new()
var sensor := Camera3D.new()
var head: Node3D
var neutral_head_basis := Basis.IDENTITY
var panel := PanelContainer.new()
var display := TextureRect.new()
var caption := Label.new()
var diagnostics := Label.new()
var toggle_button: Button
var detector_overlay: Control
var enabled := true
var preview_only := false
var stream_id := ""
var frame_id := 0
var simulation_time := 0.0
var service_seen := false
var last_state_ms := 0
var upload_busy := false
var capture_started_ms := -1
var capture_payload: Dictionary = {}
var forced_captures := 0
var control_busy := false
var frame_clock := 0.0
var preview_clock := 0.0
var control_clock := 3.0
var display_update_ms := -200
var service_enabled := false
var latest_vision: Dictionary = {}
var raw_capture_path := ""
var raw_capture_done := false
var elapsed := 0.0
var debug_capture_directory := ""
var debug_directory_ready := false
var source_state_timestamp := 0.0
var state_received_timestamp := 0.0
var capture_timings: Dictionary = {}

func setup(host: Node3D, ui_root: Control, camera_head: Node3D, button: Button, initial_enabled: bool = true) -> void:
	head = camera_head
	neutral_head_basis = head.global_basis.orthonormalized()
	toggle_button = button
	enabled = initial_enabled
	stream_id = "%s-%s" % [OS.get_process_id(), Time.get_ticks_usec()]
	viewport.name = "RobotCameraViewport"
	viewport.size = IMAGE_SIZE
	viewport.world_3d = host.get_world_3d()
	viewport.render_target_update_mode = SubViewport.UPDATE_DISABLED
	viewport.msaa_3d = Viewport.MSAA_DISABLED
	viewport.disable_3d = false
	add_child(viewport)
	sensor.fov = VERTICAL_FOV
	sensor.keep_aspect = Camera3D.KEEP_HEIGHT
	sensor.near = 0.025
	sensor.far = 100.0
	sensor.cull_mask = 1
	viewport.add_child(sensor)
	sensor.current = true
	# Sensor processing happens inside the captured viewport, so the displayed
	# low-saturation feed and the pixels sent to the model are exactly the same.
	var sensor_layer := CanvasLayer.new()
	sensor_layer.layer = 100
	viewport.add_child(sensor_layer)
	var desaturate := ColorRect.new()
	desaturate.size = Vector2(IMAGE_SIZE)
	desaturate.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var sensor_shader := Shader.new()
	sensor_shader.code = """shader_type canvas_item;
render_mode unshaded;
uniform sampler2D screen_texture : hint_screen_texture, repeat_disable, filter_nearest;
void fragment() {
    vec3 rgb = texture(screen_texture, SCREEN_UV).rgb;
    float luminance = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
    COLOR = vec4(mix(vec3(luminance), rgb, 0.1), 1.0);
}
"""
	var sensor_material := ShaderMaterial.new()
	sensor_material.shader = sensor_shader
	desaturate.material = sensor_material
	sensor_layer.add_child(desaturate)
	panel.set_anchors_and_offsets_preset(Control.PRESET_TOP_LEFT)
	panel.position = Vector2(24, 102)
	panel.custom_minimum_size = Vector2(344, 0)
	var style := StyleBoxFlat.new()
	style.bg_color = Color("102c2aee")
	style.border_color = Color("9ec9b940")
	style.set_border_width_all(1)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(12)
	panel.add_theme_stylebox_override("panel", style)
	ui_root.add_child(panel)
	var column := VBoxContainer.new()
	column.add_theme_constant_override("separation", 8)
	panel.add_child(column)
	var title := Label.new()
	title.text = "HEAD CAMERA      /      320 × 240"
	title.add_theme_font_size_override("font_size", 13)
	title.add_theme_color_override("font_color", Color("ffbd65"))
	column.add_child(title)
	display.clip_contents = true
	display.texture = viewport.get_texture()
	display.custom_minimum_size = Vector2(320, 240)
	display.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	display.stretch_mode = TextureRect.STRETCH_SCALE
	display.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	column.add_child(display)
	detector_overlay = load("res://scripts/camera_detections.gd").new()
	detector_overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	detector_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	display.add_child(detector_overlay)
	caption.text = "Waiting for a live camera reading…"
	caption.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	caption.max_lines_visible = 3
	caption.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	caption.custom_minimum_size = Vector2(320, 36)
	caption.add_theme_font_size_override("font_size", 13)
	caption.add_theme_color_override("font_color", Color("eee9d8"))
	column.add_child(caption)
	diagnostics.text = "Local animal detection  ·  1 scan per second"
	diagnostics.add_theme_font_size_override("font_size", 11)
	diagnostics.add_theme_color_override("font_color", Color("bdd4ca"))
	column.add_child(diagnostics)
	_apply_enabled()
	_update_pose()

func toggle() -> void:
	enabled = not enabled
	_apply_enabled()
	_send_control()

func _apply_enabled() -> void:
	if not enabled and capture_started_ms >= 0:
		RenderingServer.frame_post_draw.disconnect(_capture_pixels)
		capture_started_ms = -1
		upload_busy = false
		capture_payload.clear()
	panel.visible = enabled
	viewport.render_target_update_mode = SubViewport.UPDATE_ONCE if enabled else SubViewport.UPDATE_DISABLED
	toggle_button.text = "Camera on   V" if enabled else "Camera off   V"
	frame_clock = 0.0

func receive_state(state: Dictionary) -> void:
	service_seen = true
	last_state_ms = Time.get_ticks_msec()
	source_state_timestamp = float(state.get("state_timestamp", 0.0))
	state_received_timestamp = Time.get_unix_time_from_system()
	simulation_time = float(state.get("time", simulation_time))
	latest_vision = state.get("vision", {})
	service_enabled = bool(latest_vision.get("enabled", false))
	if not latest_vision.is_empty() and last_state_ms - display_update_ms >= 150:
		display_update_ms = last_state_ms
		caption.text = str(latest_vision.get("description", "Waiting for the scene description…"))
		var age_value = latest_vision.get("age_seconds", -1.0)
		var age := float(age_value) if age_value != null else -1.0
		var status := str(latest_vision.get("status", "Waiting"))
		var inference_value = latest_vision.get("inference_seconds", 0.0)
		var inference := float(inference_value) if inference_value != null else 0.0
		diagnostics.text = "%s  ·  %.1f ms%s" % [status.capitalize(), inference * 1000, "  ·  %.1f s ago" % age if age >= 0 else ""]
		diagnostics.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		var detections: Array = latest_vision.get("detections", [])
		if detector_overlay.detections != detections:
			detector_overlay.detections = detections
			detector_overlay.queue_redraw()

func tick(delta: float) -> void:
	elapsed += delta
	if not enabled:
		return
	if service_seen and Time.get_ticks_msec() - last_state_ms >= 2000:
		service_seen = false
		detector_overlay.detections = []
		detector_overlay.queue_redraw()
		caption.text = "Preview only · waiting for the service"
		diagnostics.text = "Local animal detection paused"
	preview_clock += delta
	if capture_started_ms >= 0 and Time.get_ticks_msec() - capture_started_ms > 175:
		# Hidden windows can suppress the ordinary draw. Force one only then.
		forced_captures += 1
		RenderingServer.force_draw(false)
	if preview_clock >= PREVIEW_PERIOD and panel.is_visible_in_tree() and capture_started_ms < 0:
		preview_clock = fmod(preview_clock, PREVIEW_PERIOD)
		_update_pose()
		viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	control_clock += delta
	if service_seen and not service_enabled and control_clock >= 3.0 and not control_busy:
		control_clock = 0.0
		_send_control()
	frame_clock += delta
	if frame_clock >= 1.0 and not upload_busy and service_seen and Time.get_ticks_msec() - last_state_ms < 2000:
		frame_clock = fmod(frame_clock, 1.0)
		_send_frame()
	if not raw_capture_path.is_empty() and not raw_capture_done and elapsed >= 2.5:
		raw_capture_done = true
		_save_raw_capture()

func _update_pose() -> void:
	# Calibrate the CAD head frame once. Thereafter its real pitch/yaw/roll changes
	# rotate this optical frame, rather than using the spectator camera's position.
	var delta := head.global_basis.orthonormalized() * neutral_head_basis.inverse()
	var forward := (delta * Vector3(1.0, -0.052336, 0.0)).normalized()
	var up := (delta * Vector3(0.052336, 0.99863, 0.0)).normalized()
	var right := forward.cross(up).normalized()
	up = right.cross(forward).normalized()
	# Official MJCF head_camera mount, expressed in jaw_soft's local CAD frame.
	var mount := head.to_global(Vector3(0.0155, -0.0000913778, -0.0733))
	sensor.global_transform = Transform3D(Basis(right, up, -forward), mount)

func _to_mujoco(v: Vector3) -> Array:
	return [v.x, -v.z, v.y]

func _calibration() -> Dictionary:
	var basis := sensor.global_basis.orthonormalized()
	return {"position": _to_mujoco(sensor.global_position), "forward": _to_mujoco(-basis.z), "right": _to_mujoco(basis.x), "up": _to_mujoco(basis.y), "vertical_fov_deg": VERTICAL_FOV}

func _send_control() -> void:
	if preview_only or control_busy:
		return
	control_busy = true
	var requested_enabled := enabled
	var request := HTTPRequest.new()
	request.timeout = 5.0
	add_child(request)
	request.request_completed.connect(func(result: int, code: int, _headers: PackedStringArray, _body: PackedByteArray):
		control_busy = false
		if result != HTTPRequest.RESULT_SUCCESS or code >= 400:
			diagnostics.text = "Camera preview · vision service unavailable"
		request.queue_free()
		if requested_enabled != enabled:
			_send_control()
	)
	var error := request.request(API + "/vision/control", ["Content-Type: application/json"], HTTPClient.METHOD_POST, JSON.stringify({"enabled": requested_enabled}))
	if error != OK:
		control_busy = false
		request.queue_free()

func _send_frame() -> void:
	upload_busy = true
	capture_started_ms = Time.get_ticks_msec()
	_update_pose()
	sensor.force_update_transform()
	viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	capture_payload = {"frame_id": frame_id + 1, "stream_id": stream_id, "simulation_time": simulation_time, "width": IMAGE_SIZE.x, "height": IMAGE_SIZE.y, "camera": _calibration()}
	# A readback before the next draw returns the previous camera pose. Wait for
	# the normal spectator draw so that capture doesn't force a second scene pass.
	RenderingServer.frame_post_draw.connect(_capture_pixels, CONNECT_ONE_SHOT)


func _capture_pixels() -> void:
	var drawn_ms := Time.get_ticks_msec()
	var started := capture_started_ms
	capture_started_ms = -1
	var pixels := viewport.get_texture().get_image()
	var read_ms := Time.get_ticks_msec()
	if not enabled or pixels == null or pixels.is_empty() or drawn_ms - started > 1200:
		upload_busy = false
		return
	# The network uses one intensity per pixel. Binary PGM carries those bytes
	# unchanged without stalling the main thread for image compression.
	pixels.convert(Image.FORMAT_L8)
	var buffer := "P5\n320 240\n255\n".to_ascii_buffer()
	buffer.append_array(pixels.get_data())
	frame_id += 1
	var payload := capture_payload
	capture_payload = {}
	payload["image_base64"] = Marshalls.raw_to_base64(buffer)
	capture_timings = {"draw_ms": drawn_ms - started, "readback_ms": read_ms - drawn_ms, "pixel_pack_ms": Time.get_ticks_msec() - read_ms, "forced_captures": forced_captures, "capture_start_ticks_ms": started, "last_state_ticks_ms": last_state_ms, "source_state_timestamp": source_state_timestamp, "state_received_timestamp": state_received_timestamp, "capture_timestamp": Time.get_unix_time_from_system()}
	if not debug_capture_directory.is_empty():
		_save_debug_frame(pixels.save_png_to_buffer(), payload)
	_upload_frame.call_deferred(payload)


func _upload_frame(payload: Dictionary) -> void:
	if not enabled:
		upload_busy = false
		return
	var request := HTTPRequest.new()
	request.timeout = 5.0
	add_child(request)
	request.request_completed.connect(func(result: int, code: int, _headers: PackedStringArray, body: PackedByteArray):
		upload_busy = false
		if result != HTTPRequest.RESULT_SUCCESS or code >= 400:
			var response = JSON.parse_string(body.get_string_from_utf8())
			var detail := str(response.get("detail", "vision service unavailable")) if response is Dictionary else "vision service unavailable"
			diagnostics.text = "Camera HTTP %d · %s" % [code, detail.left(90)]
			print("CAMERA_FRAME_REJECTED frame=", frame_id, " http=", code, " result=", result, " detail=", detail.left(200))
		request.queue_free()
	)
	var error := request.request(API + "/vision/frame", ["Content-Type: application/json"], HTTPClient.METHOD_POST, JSON.stringify(payload))
	if error != OK:
		upload_busy = false
		request.queue_free()

func _save_debug_frame(png_bytes: PackedByteArray, payload: Dictionary) -> void:
	if debug_capture_directory.is_empty():
		return
	if not debug_directory_ready:
		debug_directory_ready = DirAccess.make_dir_recursive_absolute(debug_capture_directory) == OK
		if not debug_directory_ready:
			return
	# Explicit diagnostic mode: bounded ring of the exact uploaded sensor bytes,
	# never spectator pixels or world labels. Sidecars retain the real frame id.
	var stem := debug_capture_directory.path_join("frame_%03d" % (frame_id % 240))
	var output := FileAccess.open(stem + ".png", FileAccess.WRITE)
	if output:
		output.store_buffer(png_bytes)
	var metadata := payload.duplicate()
	metadata.erase("image_base64")
	metadata["capture_ticks_ms"] = Time.get_ticks_msec()
	metadata["byte_count"] = png_bytes.size()
	metadata["timings"] = capture_timings
	var sidecar := FileAccess.open(stem + ".json", FileAccess.WRITE)
	if sidecar:
		sidecar.store_string(JSON.stringify(metadata, "\t"))

func _save_raw_capture() -> void:
	_update_pose()
	viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	sensor.force_update_transform()
	RenderingServer.force_draw(false)
	var pixels := viewport.get_texture().get_image()
	if pixels and not pixels.is_empty():
		pixels.save_png(raw_capture_path)
		var sidecar := FileAccess.open(raw_capture_path + ".json", FileAccess.WRITE)
		if sidecar:
			sidecar.store_string(JSON.stringify({"camera": _calibration(), "width": 320, "height": 240, "simulation_time": simulation_time}, "  "))
		print("ROBOT_CAMERA_SAVED ", raw_capture_path)
