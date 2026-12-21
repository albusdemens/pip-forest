extends SceneTree
## Run after setup and import with --headless --script res://tests/smoke.gd -- --preview

var failures := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(ok: bool, message: String) -> void:
	if not ok:
		failures += 1
		push_error(message)


func _key(code: Key, letter := "") -> void:
	# Dispatch through Godot's actual GUI and shortcut handling.
	for down in [true, false]:
		var event := InputEventKey.new()
		event.keycode = code
		event.physical_keycode = code
		event.pressed = down
		if letter:
			event.unicode = letter.unicode_at(0)
		root.push_input(event, true)


func _click(control: Control) -> void:
	var motion := InputEventMouseMotion.new()
	motion.position = control.get_global_rect().get_center()
	root.push_input(motion, true)
	for down in [true, false]:
		var event := InputEventMouseButton.new()
		event.position = motion.position
		event.button_index = MOUSE_BUTTON_LEFT
		event.pressed = down
		root.push_input(event, true)


func _type_command() -> void:
	for letter in "home rfcv":
		_key(letter.to_upper().unicode_at(0) as Key, letter)


func _run() -> void:
	if not "--preview" in OS.get_cmdline_user_args():
		push_error("This test requires --preview to avoid contacting a running simulation")
		quit(1)
		return
	var scene = load("res://scenes/forest.tscn").instantiate()
	root.add_child(scene)
	await process_frame
	_check(scene.robot_bodies.size() == 15, "Expected 15 bodies")
	_check(scene.classic_parts.size() == 70, "Expected 70 Microduck parts")
	_check(scene.animals.size() == 4, "Missing wildlife")
	_check(not scene.minimap.paths.is_empty(), "The local map has no path geometry")
	scene._show_command({
		"plan_step": 1, "plan_length": 3, "status": "Waiting", "intent": {"action": "wait"},
		"next_action": "Walking forward", "command_remaining": 2.5, "transcript": "Example"
	})
	_check(scene.status_label.text.contains("1/3") and scene.status_label.text.contains("Walking forward"), "Plan progress is missing")
	scene._show_command({"status": "Stopped", "error": "Camera disabled", "transcript": "Approach"})
	_check(scene.status_label.text == "Camera disabled" and scene.transcript_label.text.contains("Approach"), "Missing reason or transcript")
	scene._show_command({"status": "Stopped", "transcript": ""})
	_check(not scene.transcript_label.text.contains("Approach"), "Stale command after stopping")
	_check(not scene.pip_enabled and scene.model_button.text.contains("Pip"), "Wrong default shell")
	if not scene.classic_parts.is_empty() and not scene.pip.pieces.is_empty():
		var head = scene.robot_bodies["jaw_soft"]
		_key(KEY_M)
		_check(scene.pip_enabled and not scene.classic_parts[0].visible, "M did not hide Microduck")
		_check(scene.pip.pieces[0].visible and scene.model_button.text.contains("Microduck"), "M did not show Pip")
		_check(head == scene.robot_camera.head, "Cosmetic switch moved the sensor to a new link")
		scene.model_button.pressed.emit()
		_check(not scene.pip_enabled and scene.classic_parts[0].visible, "Shell button failed")
	else:
		_check(false, "A robot shell is missing")
	for i in 4:
		_key(KEY_F)
		await process_frame
		_check(scene.focus_index == i, "Animal selection failed")
		_check(scene.camera.global_transform.is_finite(), "Invalid close-up camera transform")
	_key(KEY_C)
	_check(scene.focus_index == -1 and not scene.overview, "C did not restore follow mode")
	_key(KEY_C)
	_check(scene.overview, "Overview not selected")
	_key(KEY_V)
	_check(not scene.robot_camera.enabled and not scene.robot_camera.panel.visible, "V did not hide camera")
	_key(KEY_H, "h")
	_check(scene.hud.visible, "A letter hid the interface")
	_key(KEY_F10)
	_check(not scene.hud.visible and scene.restore_button.is_visible_in_tree(), "Missing recovery button")
	_key(KEY_ESCAPE)
	_check(scene.hud.visible and not scene.restore_button.visible, "Escape did not restore controls")
	_key(KEY_F10)
	await process_frame
	_click(scene.restore_button)
	_check(scene.hud.visible and not scene.restore_button.visible, "Click did not restore controls")
	_key(KEY_F10)
	_key(KEY_ENTER)
	_check(scene.hud.visible and scene.input_field.is_editing(), "Enter did not restore the editor")
	scene.input_field.text = "Go home"
	for via_keyboard in [true, false]:
		if via_keyboard:
			_key(KEY_ENTER)
		else:
			_click(scene.find_child("SendCommand", true, false))
		await process_frame
		_check(scene.input_field.is_editing() and scene.input_field.text.is_empty(), "Submission lost focus or kept old text")
		scene.status_label.text = "Typing"
		_type_command()
		_check(scene.input_field.text == "home rfcv", "Next command was lost")
		_check(scene.hud.visible and not scene.pip_enabled, "Typing changed the shell or hid the UI")
		_check(scene.overview and scene.focus_index == -1 and not scene.robot_camera.enabled, "Typing changed the view")
		_check(scene.status_label.text == "Typing", "Typing triggered Stop or Reset")
	_key(KEY_ESCAPE)
	_check(not scene.input_field.has_focus(), "Escape did not leave the editor")
	_key(KEY_M)
	_check(scene.pip_enabled, "Shortcuts did not return after Escape")
	_key(KEY_ENTER)
	_key(KEY_F10)
	_key(KEY_ENTER)
	_check(scene.input_field.is_editing() and scene.input_field.text == "home rfcv", "Restoring lost a draft")
	print("VIEWER_CHECKS failures=", failures)
	scene.queue_free()
	await process_frame
	quit(1 if failures else 0)
