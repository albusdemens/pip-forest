extends RefCounted
## Join a set of coloured forms into one indexed surface per moving part.
## Dimensions in the profiles are millimetres. Godot positions are metres.

var vertices := PackedVector3Array()
var normals := PackedVector3Array()
var colours := PackedColorArray()
var indices := PackedInt32Array()


# Cross sections run from bottom to top. Each row gives height, half width,
# half depth, then optional forward offset, sideways offset and colour.
# A power below one rounds the corners of a rectangular section.
func loft(at: Vector3, rows: Array, colour: Color, sides := 16, axes := Basis.IDENTITY, power := 1.0) -> void:
	var first := vertices.size()
	var rim := PackedVector2Array()
	for i in sides:
		var a := TAU * i / sides
		rim.append(Vector2(signf(cos(a)) * pow(absf(cos(a)), power), signf(sin(a)) * pow(absf(sin(a)), power)))
	for row in rows:
		var z := float(row[3]) if row.size() > 3 else 0.0
		var x := float(row[4]) if row.size() > 4 else 0.0
		var tint: Color = row[5] if row.size() > 5 else colour
		for p in rim:
			var point := Vector3(x + p.x * row[1], row[0], z + p.y * row[2])
			vertices.append((at + axes * point) * 0.001)
			colours.append(tint)
	for j in rows.size():
		var pole := is_zero_approx(float(rows[j][1])) or is_zero_approx(float(rows[j][2]))
		for i in sides:
			var index := first + j * sides + i
			var next := first + j * sides + (i + 1) % sides
			if pole:
				normals.append(axes.y if j else -axes.y)
			else:
				var previous := first + j * sides + (i + sides - 1) % sides
				var around := vertices[next] - vertices[previous]
				var above := vertices[index + sides] if j < rows.size() - 1 else vertices[index]
				var below := vertices[index - sides] if j > 0 else vertices[index]
				normals.append((above - below).cross(around).normalized())
			if j > 0:
				if not is_zero_approx(float(rows[j - 1][1])):
					indices.append_array(PackedInt32Array([index - sides, next - sides, index]))
				if not pole:
					indices.append_array(PackedInt32Array([index, next - sides, next]))


func oval(at: Vector3, radii: Vector3, colour: Color, axes := Basis.IDENTITY, sides := 12, rings := 8) -> void:
	var rows := [[-radii.y, 0, 0]]
	for i in range(1, rings):
		var angle := PI * (float(i) / rings - 0.5)
		rows.append([radii.y * sin(angle), radii.x * cos(angle), radii.z * cos(angle)])
	rows.append([radii.y, 0, 0])
	loft(at, rows, colour, sides, axes)


func rod(a: Vector3, b: Vector3, start_radius: float, end_radius: float, colour: Color, sides := 8) -> void:
	var d := b - a
	var h := d.length()
	var axes := Basis(Quaternion(Vector3.UP, d.normalized()))
	var rows := [[0, 0, 0], [0, start_radius, start_radius], [h, end_radius, end_radius]]
	if end_radius > 0:
		rows.append([h, 0, 0])
	loft(a, rows, colour, sides, axes)


func build() -> ArrayMesh:
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	arrays[Mesh.ARRAY_NORMAL] = normals
	arrays[Mesh.ARRAY_COLOR] = colours
	arrays[Mesh.ARRAY_INDEX] = indices
	var result := ArrayMesh.new()
	result.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return result


func attach(parent: Node3D, material: Material, part_name: String, layers := 1) -> MeshInstance3D:
	var part := MeshInstance3D.new()
	part.name = part_name
	part.mesh = build()
	part.material_override = material
	part.layers = layers
	parent.add_child(part)
	return part
