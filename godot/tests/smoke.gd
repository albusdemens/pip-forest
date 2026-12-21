extends SceneTree
## Run after setup and import with --headless --script res://tests/smoke.gd -- --preview

var failures := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(ok: bool, message: String) -> void:
	if not ok:
		failures += 1
		push_error(message)


func _key(scene: Node, code: Key) -> void:
	var event := InputEventKey.new()
	event.keycode = code
	event.pressed = true
	scene._unhandled_input(event)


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
	_check(not scene.pip_enabled and scene.model_button.text.contains("Pip"), "Wrong default shell")
	if not scene.classic_parts.is_empty() and not scene.pip.pieces.is_empty():
		var head = scene.robot_bodies["jaw_soft"]
		_key(scene, KEY_M)
		_check(scene.pip_enabled and not scene.classic_parts[0].visible, "M did not hide Microduck")
		_check(scene.pip.pieces[0].visible and scene.model_button.text.contains("Microduck"), "M did not show Pip")
		_check(head == scene.robot_camera.head, "Cosmetic switch moved the sensor to a new link")
		scene.model_button.pressed.emit()
		_check(not scene.pip_enabled and scene.classic_parts[0].visible, "Shell button failed")
	else:
		_check(false, "A robot shell is missing")
	for i in 4:
		_key(scene, KEY_F)
		await process_frame
		_check(scene.focus_index == i, "Animal selection failed")
		_check(scene.camera.global_transform.is_finite(), "Invalid close-up camera transform")
	_key(scene, KEY_C)
	_check(scene.focus_index == -1 and not scene.overview, "C did not restore follow mode")
	_key(scene, KEY_C)
	_check(scene.overview, "Overview not selected")
	_key(scene, KEY_V)
	_check(not scene.robot_camera.enabled and not scene.robot_camera.panel.visible, "V did not hide camera")
	_key(scene, KEY_H)
	_check(not scene.hud.visible, "HUD toggle failed")
	_key(scene, KEY_H)
	scene.input_field.grab_focus()
	await process_frame
	_key(scene, KEY_M)
	_check(not scene.pip_enabled, "Typing changed the shell")
	print("VIEWER_CHECKS failures=", failures)
	scene.queue_free()
	await process_frame
	quit(1 if failures else 0)
