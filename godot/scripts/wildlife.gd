extends Node3D
## Fixed habitat positions. Local pivots let an animal listen, blink and
## sniff while its paws stay planted. All profile measurements are in mm.

const Sculpt = preload("res://scripts/sculpt.gd")
const CREAM := Color("fff2d5")
const SOOT := Color("291e25")
const GLINT := Color(1.0, 0.98, 0.87, 0.0)
const SIDES := [-1.0, 1.0]

var kind: String
var phase: float
var head := Node3D.new()
var ears: Array[Node3D] = []
var eyes: Array[Node3D] = []
var tail := Node3D.new()
var coat := ShaderMaterial.new()


func setup(data: Dictionary, offset: float) -> void:
	name = str(data.id)
	kind = str(data.kind)
	phase = offset
	position = Vector3(data.x, 0, -data.y)
	rotation.y = data.heading
	coat.shader = preload("res://shaders/fur.gdshader")
	head.name = "Head"
	tail.name = "Tail"
	add_child(head)
	add_child(tail)
	match kind:
		"fox": _fox()
		"deer", "fawn": _deer()
		_: _rabbit(data.id == "fern")
	pose(0.0)


func pose(seconds: float) -> void:
	var t := seconds + phase
	var breath := sin(2.1 * t)
	var alert := pow(maxf(0.0, cos(0.83 * t)), 6.0)
	var look := sin(0.73 * t) * 0.15 + sin(1.1 * t) * 0.06
	var nod := breath * 0.027 - alert * 0.10
	if kind == "rabbit":
		nod += 0.035 * sin(11.0 * t) * alert
	elif kind == "fox":
		tail.rotation.y = 0.14 * sin(t * 1.22)
		tail.rotation.x = 0.05 * breath
	else:
		nod += 0.17 * pow(maxf(0.0, sin(t * 0.46)), 4.0)
		tail.rotation.y = 0.28 * sin(t * 13.0) * alert
	head.rotation = Vector3(nod, look, sin(t * 0.81) * 0.05)
	var blink := clampf(absf(fposmod(t, 4.37) - 2.2) / 0.085, 0.07, 1.0)
	for i in eyes.size():
		eyes[i].scale.y = blink
		var flick := pow(maxf(0.0, cos(t * 1.6 + i * 1.8)), 18.0)
		ears[i].rotation.z = SIDES[i] * (-0.08 - 0.34 * flick + 0.035 * breath)
		ears[i].rotation.x = -0.07 + 0.18 * flick + 0.025 * breath


func _ear(at: Vector3, mesh: Sculpt) -> void:
	var pivot := mesh.attach(head, coat, "Ear%d" % ears.size())
	pivot.position = at * 0.001
	ears.append(pivot)


func _eye(at: Vector3, radius: float, side: float, angle: float, lash := false) -> void:
	var mesh := Sculpt.new()
	var r := radius
	mesh.oval(Vector3.ZERO, Vector3(0.95, 1.2, 0.62) * r, SOOT, Basis.IDENTITY, 16)
	mesh.oval(Vector3(0, -0.30, 0.41) * r, Vector3(0.73, 0.82, 0.27) * r, Color("84442a"))
	mesh.oval(Vector3(0, 0.18, 0.52) * r, Vector3(0.74, 0.89, 0.29) * r, Color("160f1a"))
	mesh.oval(Vector3(0.29, 0.54, 0.79) * r, Vector3.ONE * r * 0.276, GLINT)
	mesh.oval(Vector3(-0.28, -0.49, 0.68) * r, Vector3.ONE * r * 0.11, GLINT)
	if lash:
		mesh.rod(Vector3(0.55 * side, 0.6, 0.2) * r, Vector3(1.52 * side, 1.07, 0) * r, r * 0.24, 0, SOOT)
	var eye := mesh.attach(head, coat, "Eye%d" % eyes.size())
	eye.position = at * 0.001
	eye.rotation.y = angle * side
	eyes.append(eye)


func _rabbit(silver: bool) -> void:
	var fur := Color("a7a1a4") if silver else Color("ca8750")
	var light := Color("d4c9bf") if silver else Color("e8b77f")
	var dark := Color("726978") if silver else Color("9e5636")
	var body := Sculpt.new()
	body.loft(Vector3.ZERO, [
		[8, 0, 0, -20], [14, 72, 89, -19], [40, 101, 124, -14],
		[82, 113, 141, -12], [122, 105, 130, -10], [157, 93, 110, 1],
		[192, 69, 78, 28], [211, 38, 42, 45], [218, 0, 0, 48],
	], fur, 24)
	body.oval(Vector3(0, 110, 109), Vector3(65, 87, 34), CREAM)
	for s in SIDES:
		body.oval(Vector3(76 * s, 76, -29), Vector3(55, 76, 89), fur, Basis(Vector3.RIGHT, -0.27), 16)
		body.oval(Vector3(87 * s, 23, 38), Vector3(43, 23, 72), light, Basis(Vector3.UP, s * 0.26))
		body.oval(Vector3(43 * s, 79, 116), Vector3(28, 70, 28), light, Basis(Vector3.RIGHT, -0.12))
		body.oval(Vector3(41 * s, 19, 138), Vector3(27, 19, 37), CREAM)
		for toe in [-1, 1]:
			body.oval(Vector3(41 * s + toe * 8, 22, 169), Vector3(1.3, 7, 5.0), light)
	body.attach(self, coat, "Coat")
	tail.position = Vector3(0, 0.081, -0.146)
	var puff := Sculpt.new()
	puff.oval(Vector3.ZERO, Vector3(48, 49, 43), CREAM)
	puff.attach(tail, coat, "Cotton")
	head.position = Vector3(0, 0.222, 0.074)
	var face := Sculpt.new()
	face.loft(Vector3.ZERO, [
		[-68, 0, 0, 27], [-59, 55, 52, 17, 0, CREAM],
		[-40, 90, 76, 10, 0, light], [-14, 98, 85, 5],
		[12, 93, 81, 1], [43, 77, 65], [66, 51, 44],
		[75, 30, 26], [80, 0, 0],
	], fur, 24)
	for s in SIDES:
		var ear := Sculpt.new()
		ear.loft(Vector3.ZERO, [
			[-9, 0, 0], [0, 19, 15], [52, 30, 20, -6, s * 5],
			[106, 29, 17, -21, s * 10], [142, 20, 13, -31, s * 16],
			[157, 11, 8, -38, s * 18, dark], [162, 0, 0, -41, s * 19],
		], fur, 16)
		ear.loft(Vector3.ZERO, [
			[11, 0, 0, 14], [44, 17, 6, 13, s * 5],
			[90, 20, 6, 2, s * 9, Color("ffb3a0")],
			[123, 13, 4, -11, s * 14], [144, 0, 0, -18, s * 17],
		], Color("df8076"))
		_ear(Vector3(37 * s, 55, -8), ear)
		face.oval(Vector3(20 * s, -31, 78), Vector3(32, 24, 23), CREAM, Basis.IDENTITY, 16)
		face.oval(Vector3(70 * s, -22, 60), Vector3(15, 7, 7), Color("ed9979"), Basis(Vector3.UP, s * 0.74))
		face.oval(Vector3(46 * s, 33, 59), Vector3(15, 5, 6), light, Basis(Vector3.UP, s * 0.59))
		_eye(Vector3(54 * s, 5, 68), 14.2, s, 0.52)
		for i in 3:
			var a := Vector3(s * (27 + i * 5), -39 + 7 * i, 100 - 2 * i)
			face.oval(a, Vector3.ONE * 1.6, dark, Basis.IDENTITY, 6, 4)
			face.rod(a, Vector3(s * (119 - 6 * i), -48 + 20 * i, 92), 0.82, 0.15, CREAM, 5)
		face.rod(Vector3(0, -34, 100), Vector3(s * 11, -39, 99), 1.45, 0.7, dark)
	face.rod(Vector3(0, -21, 101), Vector3(0, -34, 100), 1.4, 1.6, dark)
	face.loft(Vector3(0, -19, 102), [
		[-9, 0, 0], [-1, 10, 5], [5, 11, 5], [8, 0, 0],
	], Color("a84f51"))
	face.oval(Vector3(3, -16, 107), Vector3(3, 1.5, 1), Color("ffd3b7"))
	face.rod(Vector3(0, 63, 19), Vector3(20, 91, 15), 18, 0, fur)
	face.rod(Vector3(-11, 68, 12), Vector3(-7, 86, 14), 13, 0, light)
	face.attach(head, coat, "Face")


func _fox() -> void:
	var red := Color("da5420")
	var russet := Color("aa3518")
	var gold := Color("ff8a32")
	var boots := Color("432730")
	var body := Sculpt.new()
	# Curved back, tucked waist, deep breast and tapering dark socks.
	body.loft(Vector3.ZERO, [
		[-271, 0, 0, -3], [-236, 82, 90, -6], [-175, 107, 111, -14],
		[-40, 97, 96, -21], [65, 100, 111, -12], [151, 116, 137, -3],
		[216, 96, 114, -15], [263, 60, 67, -38], [285, 0, 0, -51],
	], red, 20, Basis(Vector3.RIGHT, PI * 0.5))
	# The preceding profile is centred on the shoulder line.
	var chest := body.attach(self, coat, "Coat")
	chest.position.y = 0.256
	var legs := Sculpt.new()
	for s in SIDES:
		for front in [false, true]:
			var z: float = (176 if front else -170) + s * 15
			legs.loft(Vector3(72 * s, 0, z), [
				[6, 0, 0], [22, 23, 29, 0, 0, boots], [65, 20, 20, -7, 0, boots],
				[107, 22, 23, -9 if front else -30, 0, boots],
				[139, 28, 29, -14 if front else -22, 0, russet],
				[193, 38, 47 if front else 64, -12 if front else 21],
				[251, 43, 57 if front else 78], [300, 29, 42], [321, 0, 0],
			], red)
			legs.oval(Vector3(72 * s, 19, z + 15), Vector3(28, 19, 43), boots)
			for toe in [-1, 1]:
				legs.oval(Vector3(72 * s + toe * 9, 16, z + 48), Vector3(1.8, 10, 9), SOOT)
	legs.loft(Vector3(0, 0, 223), [
		[137, 0, 0, 10], [191, 56, 55, 12], [272, 93, 73, 13],
		[332, 81, 70, 28], [370, 0, 0, 52],
	], CREAM)
	for s in SIDES:
		legs.rod(Vector3(s * 54, 271, 255), Vector3(s * 85, 201, 271), 37, 0, CREAM)
	legs.attach(self, coat, "Paws")
	tail.position = Vector3(0, 0.279, -0.225)
	var plume := Sculpt.new()
	plume.loft(Vector3.ZERO, [
		[0, 0, 0], [45, 53, 59, -9, 12, russet], [133, 85, 84, -54, 58],
		[225, 103, 104, -99, 128], [284, 95, 95, -111, 192, gold],
		[313, 88, 90, -110, 221, CREAM], [378, 61, 62, -79, 271, CREAM],
		[440, 25, 32, -27, 305, CREAM], [468, 0, 0, 12, 319, CREAM],
	], red, 20, Basis(Vector3.RIGHT, -PI * 0.5))
	plume.attach(tail, coat, "Brush")
	head.position = Vector3(0, 0.373, 0.247)
	var face := Sculpt.new()
	face.loft(Vector3.ZERO, [
		[-91, 0, 0, 46], [-76, 72, 82, 36, 0, CREAM],
		[-49, 117, 110, 18, 0, CREAM], [-15, 132, 111, 8, 0, gold],
		[21, 112, 99], [65, 89, 78, -11], [86, 54, 53, -12], [96, 0, 0, -9],
	], red, 24)
	for s in SIDES:
		var ear := Sculpt.new()
		ear.loft(Vector3.ZERO, [
			[-13, 0, 0], [3, 49, 32], [48, 43, 23, -7, 10 * s, boots],
			[99, 21, 12, -12, 21 * s, boots], [125, 0, 0, -16, 23 * s, SOOT],
		], red)
		ear.loft(Vector3.ZERO, [
			[5, 0, 0, 26], [23, 31, 9, 23, 5 * s, CREAM],
			[50, 26, 9, 14, 9 * s], [98, 0, 0, 1, 21 * s],
		], Color("f19e7d"))
		_ear(Vector3(s * 68, 48, -18), ear)
		face.rod(Vector3(s * 86, -2, 19), Vector3(s * 166, 13, -3), 45, 0, gold)
		face.rod(Vector3(s * 77, -29, 22), Vector3(s * 162, -40, -1), 40, 0, CREAM)
		face.rod(Vector3(s * 68, -48, 33), Vector3(s * 129, -75, 9), 28, 0, CREAM)
		face.oval(Vector3(67 * s, -35, 79), Vector3(64, 32, 24), CREAM, Basis(Vector3.UP, 0.63 * s))
		face.oval(Vector3(65 * s, 37, 73), Vector3(19, 7, 8), Color("ffbd67"), Basis(Vector3.UP, 0.55 * s))
		_eye(Vector3(65 * s, 5, 85), 15.5, s, 0.58, true)
	# Low white jaw, orange bridge and black button nose.
	face.loft(Vector3(0, -45, 67), [
		[0, 0, 0], [26, 64, 46], [82, 45, 34, 3], [106, 29, 21, 4], [114, 0, 0, 2],
	], CREAM, 16, Basis(Vector3.RIGHT, PI / 2))
	face.loft(Vector3(0, -8, 63), [
		[0, 0, 0], [34, 45, 37], [67, 34, 23, 14], [105, 22, 12, 28], [111, 0, 0, 30],
	], gold, 16, Basis(Vector3.RIGHT, PI / 2))
	face.oval(Vector3(0, -35, 171), Vector3(27, 17, 17), SOOT)
	face.oval(Vector3(7, -27, 184), Vector3(7, 3, 2), Color("9d7e72"))
	face.rod(Vector3(0, -47, 180), Vector3(0, -61, 178), 2.0, 1.7, SOOT)
	for s in SIDES:
		face.rod(Vector3(0, -61, 178), Vector3(27 * s, -58, 168), 2, 1, SOOT)
	face.attach(head, coat, "Face")


func _deer() -> void:
	var fawn := Color("ba703f")
	var ochre := Color("ca814b")
	var dark := Color("733e2b")
	var legs := Sculpt.new()
	for s in SIDES:
		for front in [true, false]:
			var z: float = (224 if front else -230) + (s * 29 if front else -s * 38)
			var at := Vector3(s * 110, 0, z)
			legs.loft(at, [
				[22, 0, 0], [38, 25, 27, -4, 0, dark], [85, 23, 27, -7, 0, dark],
				[128, 19, 24, -10], [234, 22, 25, -10 if front else -55],
				[262, 29, 32, -9 if front else -69], [304, 25, 29, -11 if front else -52],
				[427, 44, 51 if front else 67, -30 if front else 15],
				[490, 55, 80 if front else 90, -29 if front else 29],
				[586, 67, 106, -16 if front else 12],
				[680, 62, 93], [734, 28, 57], [757, 0, 0],
			], fawn)
			for toe in [-1, 1]:
				legs.loft(at + Vector3(toe * 14, 0, 7), [
					[0, 0, 0, 8], [0, 16, 38, 9], [12, 17, 39, 9],
					[38, 15, 26, -5], [47, 0, 0, -4],
				], Color("3a2930"), 10)
	legs.attach(self, coat, "Hooves")
	var body := Sculpt.new()
	# The back profile doubles as the surface on which to place the spots.
	var sections := [
		[-383, 0, 0, -11], [-343, 107, 135, -11],
		[-274, 161, 191, -14], [-171, 180, 202, -10],
		[0, 169, 191, -3], [156, 171, 205, 0],
		[259, 149, 180, -1], [332, 89, 115, -19], [370, 0, 0, -27],
	]
	body.loft(Vector3(0, 650, 0), sections, fawn, 28, Basis(Vector3.RIGHT, PI / 2))
	body.oval(Vector3(0, 503, 0), Vector3(120, 61, 234), CREAM)
	for s in SIDES:
		for i in range(1, sections.size() - 2):
			var a: Array = sections[i]
			var b: Array = sections[i + 1]
			for k in 4:
				var t := 0.18 + fposmod(i * 0.221 + k * 0.32, 0.7)
				var angle := 0.11 + k * 0.265 + sin(i * k + i) * 0.105
				var center := Vector3(
					s * cos(angle) * lerpf(a[1], b[1], t),
					650 - lerpf(a[3], b[3], t) + sin(angle) * lerpf(a[2], b[2], t),
					lerpf(a[0], b[0], t)
				)
				var radius := 10 + 5 * sin(i + k * 7)
				body.oval(center, Vector3(5, radius, radius * 1.36), CREAM, Basis(Vector3.BACK, s * angle), 10, 6)
	body.loft(Vector3(0, 0, 219), [
		[543, 0, 0], [603, 134, 131], [745, 136, 146, 20],
		[863, 102, 117, 67], [978, 79, 99, 112],
		[1090, 78, 85, 122], [1140, 0, 0, 133],
	], ochre)
	body.loft(Vector3(0, 0, 219), [
		[614, 0, 0, 132], [725, 56, 29, 144], [849, 63, 46, 155],
		[995, 49, 36, 190], [1050, 0, 0, 206],
	], CREAM)
	body.attach(self, coat, "Dapple")
	var flag := Sculpt.new()
	tail.position = Vector3(0, 0.738, -0.342)
	flag.oval(Vector3(0, 3, -54), Vector3(55, 58, 96), CREAM, Basis(Vector3.RIGHT, -0.28))
	flag.oval(Vector3(0, 29, -43), Vector3(49, 46, 89), fawn, Basis(Vector3.RIGHT, -0.35))
	flag.attach(tail, coat, "Flag")
	head.position = Vector3(0, 1.09, 0.374)
	var face := Sculpt.new()
	face.loft(Vector3.ZERO, [
		[-113, 0, 0, 46], [-99, 59, 87, 44, 0, CREAM],
		[-55, 93, 125, 33, 0, ochre], [-7, 116, 135, 11],
		[47, 123, 122, -6], [92, 104, 102, -20], [127, 69, 71, -27],
		[144, 0, 0, -26],
	], fawn, 24)
	for s in SIDES:
		var ear := Sculpt.new()
		ear.loft(Vector3.ZERO, [
			[-5, 0, 0], [10, 39, 28], [58, 59, 32, -10, 47 * s],
			[92, 55, 23, -23, 89 * s], [126, 27, 15, -36, 124 * s, dark],
			[145, 0, 0, -42, 143 * s, dark],
		], fawn)
		ear.loft(Vector3.ZERO, [
			[5, 0, 0, 22], [39, 39, 15, 20, 29 * s], [72, 44, 14, 10, 64 * s, Color("eea78c")],
			[114, 27, 10, -12, 108 * s], [133, 0, 0, -24, 125 * s],
		], CREAM)
		_ear(Vector3(s * 79, 74, -32), ear)
		face.oval(Vector3(s * 83, 23, 97), Vector3(39, 41, 12), Color("feda9c"), Basis(Vector3.UP, s * 0.77))
		face.oval(Vector3(s * 78, 75, 76), Vector3(28, 7, 9), CREAM, Basis(Vector3.UP, s * 0.72))
		_eye(Vector3(84 * s, 29, 102), 24, s, 0.72, true)
		face.rod(Vector3(0, 123, 10), Vector3(s * 51, 162, 12), 27, 0, fawn)
	face.loft(Vector3(0, -34, 92), [
		[0, 0, 0], [42, 79, 78, 10, 0, ochre], [96, 67, 56, 29, 0, CREAM],
		[132, 48, 39, 32, 0, CREAM], [145, 0, 0, 31, 0, CREAM],
	], fawn, 20, Basis(Vector3.RIGHT, PI / 2))
	face.oval(Vector3(0, -44, 218), Vector3(46, 29, 30), SOOT, Basis.IDENTITY, 20)
	face.oval(Vector3(9, -30, 244), Vector3(12, 5, 2), Color("af9687"))
	face.rod(Vector3(0, -66, 236), Vector3(0, -88, 232), 3, 2, dark)
	for s in SIDES:
		face.rod(Vector3(0, -88, 232), Vector3(s * 36, -81, 220), 2, 1.5, dark)
	face.attach(head, coat, "Face")
