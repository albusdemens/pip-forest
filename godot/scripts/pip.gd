extends RefCounted
## Pip's optional shell follows the same fifteen MuJoCo body transforms.
## Code Apache-2.0. The resulting Microduck adaptation is CC BY-NC-SA 4.0.
## Original mechanical design © Pollen Robotics. See THIRD_PARTY_NOTICES.md.

const Sculpt = preload("res://scripts/sculpt.gd")
const IVORY := Color("f6efd7")
const ENAMEL := Color("13736c")
const DARK := Color("103738")
const RUBBER := Color("222d38")
const COPPER := Color("bb632b")
const HONEY := Color("ffae33")
const GLOW := Color(0.53, 1.0, 0.90, 0.1)
const SIDE := [-1.0, 1.0]
const FORWARD := Basis(Vector3.RIGHT, PI / 2)

var pieces: Array[MeshInstance3D] = []
var eyes: MeshInstance3D
var finish := ShaderMaterial.new()


func build(bodies: Dictionary) -> void:
	finish.shader = preload("res://shaders/enamel.gdshader")
	_helmet(bodies.jaw_soft)
	_torso(bodies.trunk_base)
	_neck(bodies)
	for s in SIDE:
		_leg(bodies, s)


func set_visible(enabled: bool) -> void:
	for part in pieces:
		part.visible = enabled


func blink(seconds: float) -> void:
	var t := fposmod(seconds, 5.4)
	eyes.scale.y = clampf(absf(t - 3.5) / 0.11, 0.08, 1.0)


func _bind(shape: Sculpt, bone: Node3D, title: String, at := Vector3.ZERO) -> MeshInstance3D:
	# The profiles are authored in a single standing frame, facing local +Z.
	# Bind once in the rest pose so each parent carries its part from then on.
	var part := shape.attach(bone, finish, title, 2)
	var upright := Basis(Vector3.UP, PI / 2)
	part.global_transform = Transform3D(upright, upright * at * 0.001)
	pieces.append(part)
	return part


func _helmet(bone: Node3D) -> void:
	var shell := Sculpt.new()
	shell.loft(Vector3(0, 250, 10), [
		[-41, 0, 0], [-40, 40, 31, 0, 0, DARK], [-37, 54, 41, 0, 0, DARK],
		[-34, 63, 46], [-29, 69, 49], [-16, 73, 52], [9, 73, 52],
		[23, 69, 49], [34, 61, 44], [40, 46, 33], [43, 18, 14], [43.3, 0, 0],
	], ENAMEL, 32, Basis.IDENTITY, 0.63)
	# Porcelain bezel, narrow brass seal, smoked glass and camera aperture.
	shell.loft(Vector3(0, 251, 11), [
		[0, 0, 0], [15, 74, 43], [32, 73, 42], [42, 69, 40],
		[49, 63, 36], [51, 60, 33, 0, 0, HONEY], [52, 57, 31, 0, 0, COPPER],
		[52.1, 55, 30, 0, 0, DARK], [53, 51, 28, 0, 0, RUBBER],
		[55, 38, 21, 0, 0, Color("122c36")], [55.8, 0, 0, 0, 0, Color("0b1f2a")],
	], IVORY, 36, FORWARD, 0.69)
	shell.rod(Vector3(0, 249, 66), Vector3(0, 249, 67), 5.2, 4.8, Color("0c171f"), 14)
	shell.oval(Vector3(1, 250, 67), Vector3(1.8, 1.8, 0.6), Color("367c86"))
	for s in SIDE:
		var axis := Basis(Vector3.BACK, -s * PI / 2)
		shell.loft(Vector3(69 * s, 249, 0), [
			[-3, 0, 0], [-2, 25, 25], [4, 25, 25], [6, 23, 23, 0, 0, HONEY],
			[9, 22, 22, 0, 0, HONEY], [11, 19, 19, 0, 0, COPPER],
			[11, 18, 18, 0, 0, DARK], [12, 15, 15, 0, 0, ENAMEL], [12, 0, 0, 0, 0, ENAMEL],
		], DARK, 24, axis)
		for i in [-1, 0, 1]:
			shell.oval(Vector3(81 * s, 249, 6 * i), Vector3(1.3, 10 - 3 * abs(i), 1.6), DARK)
		shell.oval(Vector3(38 * s, 241, 65), Vector3(7.4, 2.4, 1.3), Color("fc9b53"))
		shell.rod(Vector3(25 * s, 259, -39), Vector3(25 * s, 259, -43), 6, 5, DARK)
	for i in range(-2, 3):
		shell.oval(Vector3(i * 8, 245, -42), Vector3(2.4, 8.2, 1.2), DARK)
	# A two-leaf receiver replaces the long duck bill in silhouette.
	shell.rod(Vector3(-18, 288, -2), Vector3(-18, 297, -2), 10, 8, HONEY, 16)
	shell.rod(Vector3(-18, 294, -2), Vector3(-21, 316, -5), 3, 2.3, DARK)
	for s in SIDE:
		var at := Vector3(-21, 311, -5)
		var tilt := Basis(Vector3.BACK, -s * (0.91 if s > 0 else 0.6))
		var h := 32.0 if s > 0 else 46.0
		var green := Color("9ad653") if s > 0 else Color("60ad48")
		shell.loft(at, [
			[0, 0, 0], [h * 0.24, 9, 3, 3], [h * 0.55, 12, 4, 4],
			[h * 0.79, 8, 3, 1], [h, 0, 0, -4],
		], green, 12, tilt)
		shell.rod(at, at + tilt * Vector3(0, h * 0.63, 8), 1.6, 0.25, Color("d7e77c"))
	_bind(shell, bone, "Sprout")
	var lights := Sculpt.new()
	for s in SIDE:
		lights.oval(Vector3(s * 23, 0, 0), Vector3(7.4, 12.8, 2.55), GLOW, Basis.IDENTITY, 18)
		lights.oval(Vector3(s * 23 + 1, 5, 2), Vector3(3.5, 4.4, 0.8), Color(1, 1, 0.94, 0.05))
	eyes = _bind(lights, bone, "Eyes", Vector3(0, 252, 66))


func _torso(bone: Node3D) -> void:
	var torso := Sculpt.new()
	torso.loft(Vector3(0, 137, -2), [
		[-26, 0, 0], [-25, 32, 29, 0, 0, DARK], [-22, 38, 33, 0, 0, DARK],
		[-17, 42, 36], [3, 46, 42], [18, 44, 38], [25, 34, 27], [26, 0, 0],
	], IVORY, 24, Basis.IDENTITY, 0.75)
	torso.loft(Vector3(0, 132, -39), [
		[-40, 0, 0], [-38, 22, 14], [-33, 31, 19], [16, 31, 20],
		[23, 28, 18], [26, 0, 0],
	], ENAMEL, 20, Basis.IDENTITY, 0.52)
	torso.rod(Vector3(-33, 152, -50), Vector3(33, 152, -50), 12, 12, HONEY, 16)
	for s in SIDE:
		var x: float = s * 20
		torso.rod(Vector3(x - 3, 152, -50), Vector3(x + 3, 152, -50), 13, 13, COPPER, 16)
		torso.rod(Vector3(0, 140, 0), Vector3(45 * s, 140, 0), 15, 15, ENAMEL, 16)
		torso.rod(Vector3(44 * s, 140, 0), Vector3(47 * s, 140, 0), 7, 7, HONEY, 16)
	torso.rod(Vector3(0, 139, 37), Vector3(0, 139, 41), 13, 12, DARK, 20)
	torso.rod(Vector3(0, 139, 41), Vector3(0, 139, 42), 10, 9, HONEY, 20)
	torso.oval(Vector3(0, 139, 42), Vector3(5, 5, 2), GLOW)
	_bind(torso, bone, "Satchel")


func _neck(bodies: Dictionary) -> void:
	var neck := Sculpt.new()
	neck.rod(Vector3(0, 152, 26), Vector3(0, 201, 9), 19, 17, RUBBER, 16)
	for i in 4:
		var base := Vector3(0, 161 + i * 9, 23 - i * 3)
		neck.rod(base, base + Vector3(0, 4, -1), 20 - i, 20 - i, ENAMEL, 16)
	# Small amber neckerchief with the ends swept back.
	neck.oval(Vector3(0, 173, 17), Vector3(30, 11, 31), HONEY)
	neck.oval(Vector3(19, 173, -7), Vector3(12, 10, 11), COPPER)
	neck.rod(Vector3(19, 173, -7), Vector3(28, 154, -37), 11, 5, HONEY)
	neck.rod(Vector3(19, 173, -7), Vector3(36, 161, -30), 8, 4, HONEY)
	_bind(neck, bodies.neck, "Collar")
	var pivot := Sculpt.new()
	pivot.rod(Vector3(-20, 199, 9), Vector3(20, 199, 9), 15, 15, DARK, 16)
	_bind(pivot, bodies.neck_pitch, "Pivot")
	var joint := Sculpt.new()
	joint.rod(Vector3(0, 198, 9), Vector3(0, 220, 9), 14, 21, COPPER, 16)
	_bind(joint, bodies.yaw_roll_motion, "Gimbal")


func _leg(bodies: Dictionary, side: float) -> void:
	var left := side > 0
	var x := side * 42
	var turn := Sculpt.new()
	turn.rod(Vector3(side * 17.5, 118, 6), Vector3(side * 17.5, 99, 6), 14, 13, RUBBER, 16)
	_bind(turn, bodies.yaw2roll if left else bodies.bearing_roll, "Turn")
	var hip := Sculpt.new()
	hip.rod(Vector3(side * 16, 102, 6), Vector3(x, 100, 4), 13, 13, COPPER, 16)
	_bind(hip, bodies.hip_l if left else bodies.hip_l_2, "Hip")
	var thigh := Sculpt.new()
	var top := Vector3(x, 100, 4)
	var knee := Vector3(x, 65, -18)
	thigh.rod(top, knee, 18, 15, ENAMEL, 16)
	for at in [top, knee]:
		thigh.oval(at, Vector3.ONE * 16.5, ENAMEL)
		thigh.rod(at + Vector3.RIGHT * side * 8, at + Vector3.RIGHT * side * 17, 14, 13, DARK, 16)
		thigh.rod(at + Vector3.RIGHT * side * 17, at + Vector3.RIGHT * side * 19, 8, 7, HONEY, 16)
	thigh.oval(top.lerp(knee, 0.5) + Vector3.RIGHT * side * 15, Vector3(5, 17, 13), IVORY, Basis(Vector3.RIGHT, 0.58))
	_bind(thigh, bodies.upper_leg_left if left else bodies.upper_leg_right, "Thigh")
	var shank := Sculpt.new()
	var ankle := Vector3(x, 26, 0)
	shank.rod(knee, ankle, 12, 10, RUBBER, 12)
	shank.rod(knee.lerp(ankle, 0.22), knee.lerp(ankle, 0.74), 13, 12, COPPER, 12)
	shank.rod(knee.lerp(ankle, 0.32), knee.lerp(ankle, 0.47), 13.5, 13.5, HONEY, 12)
	_bind(shank, bodies.leg if left else bodies.leg_2, "Shin")
	var boot := Sculpt.new()
	boot.loft(Vector3(x, 0, 6), [
		[2.4, 0, 0], [2.4, 20, 27, 0, 0, RUBBER], [6, 22, 29, 0, 0, RUBBER],
		[9, 22, 29], [13, 22, 29], [13.2, 22, 29, 0, 0, ENAMEL],
		[18, 21, 28, 0, 0, ENAMEL], [24, 19, 22, -3, 0, ENAMEL],
		[31, 17, 16, -6, 0, ENAMEL], [35, 0, 0, -6, 0, ENAMEL],
	], HONEY, 20, Basis.IDENTITY, 0.65)
	boot.rod(ankle + Vector3.RIGHT * side * 8, ankle + Vector3.RIGHT * side * 21, 11, 10, IVORY, 16)
	boot.rod(ankle + Vector3.RIGHT * side * 20, ankle + Vector3.RIGHT * side * 22, 6, 6, DARK, 16)
	_bind(boot, bodies.ankle_left if left else bodies.ankle_right, "Boot")
