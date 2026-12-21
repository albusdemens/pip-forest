extends Control
## North-up local map. Static scenery redraws only when the view recentres.

const SPAN := 26.0
const GOLD := Color("ffbe62")
const INK := Color("102c2a")
var trees: Array = []
var landmarks: Dictionary = {}
var paths: Dictionary = {}
var route: Array = []
var robot_position := Vector2.ZERO
var robot_heading := 0.0
var origin := Vector2.ZERO
var terrain := Control.new()


func _ready() -> void:
	terrain.mouse_filter = Control.MOUSE_FILTER_IGNORE
	terrain.show_behind_parent = true
	terrain.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	terrain.draw.connect(_draw_terrain)
	add_child(terrain)
	tooltip_text = "North is up. Try “go to the clearing” or “go home”."


func _project(at: Vector2) -> Vector2:
	return size * 0.5 + (at - origin) * (size.x - 16.0) / SPAN


func _draw_terrain() -> void:
	var area := Rect2(Vector2(8, 8), size - Vector2(16, 16))
	var box := StyleBoxFlat.new()
	box.bg_color = Color("102c2af2")
	box.border_color = Color("9ec9b940")
	box.set_border_width_all(1)
	box.set_corner_radius_all(14)
	terrain.draw_style_box(box, Rect2(Vector2.ZERO, size))
	for points in paths.values():
		var path := PackedVector2Array()
		for p in points:
			var point := _project(Vector2(p[0], -p[1]))
			if area.grow(0.01).has_point(point):
				path.append(point)
			else:
				_draw_section(path)
				path.clear()
		_draw_section(path)
	for tree in trees:
		var point := _project(Vector2(tree.x, -tree.y))
		if area.has_point(point):
			var radius := 1.8 + 4.0 * float(tree.radius)
			terrain.draw_circle(point, radius, Color("438265"), true, -1, true)
			terrain.draw_circle(point + Vector2(-0.7, -0.7), radius * 0.64, Color("77bb85"), true, -1, true)
	var font := ThemeDB.fallback_font
	var offsets := {"clearing": Vector2(-39, -17), "home": Vector2(-13, 26), "trail": Vector2(-3, -13), "lookout": Vector2(-27, 22)}
	for title in landmarks:
		var place: Array = landmarks[title]
		var point := _project(Vector2(place[0], -place[1]))
		if not area.has_point(point):
			continue
		terrain.draw_circle(point, 4.0, INK)
		terrain.draw_circle(point, 2.6, Color("ffe4a8"))
		var label := str(title).capitalize()
		var width := font.get_string_size(label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12).x
		var anchor: Vector2 = point + offsets.get(title, Vector2.ZERO)
		if area.encloses(Rect2(anchor - Vector2(0, 12), Vector2(width, 16))):
			terrain.draw_string_outline(font, anchor, label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12, 4, INK)
			terrain.draw_string(font, anchor, label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color("fcf2d6"))
	terrain.draw_circle(Vector2(22, 23), 15, INK, true, -1, true)
	terrain.draw_string(font, Vector2(17, 27), "N", HORIZONTAL_ALIGNMENT_LEFT, -1, 13, GOLD)
	var length := 5.0 * area.size.x / SPAN
	terrain.draw_line(Vector2(15, 172), Vector2(15 + length, 172), GOLD, 2.0)
	terrain.draw_string(font, Vector2(55, 176), "5 m", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color("e7edda"))


func _draw_section(path: PackedVector2Array) -> void:
	if path.size() > 1:
		terrain.draw_polyline(path, Color("f4cf913c"), 9.0, true)
		terrain.draw_polyline(path, Color("f4cf9188"), 1.5, true)


func _draw() -> void:
	if robot_position.distance_to(origin) > 9.0:
		origin = robot_position.snapped(Vector2(4, 4))
		terrain.queue_redraw()
	var point := _project(robot_position)
	var preview := PackedVector2Array([point])
	var area := Rect2(Vector2(8, 8), size - Vector2(16, 16))
	for p in route:
		var next := _project(Vector2(p[0], -p[1]))
		if not area.has_point(next):
			break
		preview.append(next)
	if preview.size() > 1:
		draw_polyline(preview, INK, 4.5, true)
		draw_polyline(preview, GOLD, 2.0, true)
	var arrow := PackedVector2Array()
	for vertex in [Vector2(12, 0), Vector2(-6, -6), Vector2(-4, 0), Vector2(-6, 6)]:
		arrow.append(point + vertex.rotated(-robot_heading))
	draw_circle(point, 8, INK, true, -1, true)
	draw_colored_polygon(arrow, GOLD)
