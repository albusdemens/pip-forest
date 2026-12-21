extends Control
## Resolution-independent titles and timing marks rendered by Godot.
var film: Node3D
var font: Font = ThemeDB.fallback_font
const WHITE := Color("eef2f5")
const MUTED := Color("8a9cae")
const ORANGE := Color("ffae66")

func label_at(text: String, point: Vector2, size: int, color := WHITE) -> void:
	draw_string(font, point, text, HORIZONTAL_ALIGNMENT_LEFT, -1, size, color)

func callout(part: String, title: String, detail: String, origin: Vector2, left: bool) -> void:
	var opacity := smoothstep(0.65, 1.0, film.amount)
	if opacity <= 0.0:
		return
	var anchor: Vector2 = film.anchor(part)
	var ink := Color(MUTED, opacity * 0.7)
	var endpoint := origin + Vector2(250 if left else 0, 20)
	var elbow := Vector2(640 if left else 1280, endpoint.y)
	draw_line(endpoint, elbow, ink, 1, true)
	draw_line(elbow, anchor, ink, 1, true)
	draw_circle(anchor, 4, Color(ORANGE, opacity))
	label_at(title, origin, 20, Color(WHITE, opacity))
	label_at(detail, origin + Vector2(0, 45), 16, Color(MUTED, opacity))

func _draw() -> void:
	var t: float = film.clock
	draw_rect(Rect2(0, 0, 1920, 154), Color("101923"))
	draw_rect(Rect2(0, 922, 1920, 158), Color("101923"))
	draw_rect(Rect2(64, 54, 6, 66), ORANGE)
	label_at("MICRODUCK", Vector2(88, 89), 42)
	label_at("A N A T O M Y   O F   A   L I T T L E   R O B O T", Vector2(90, 121), 15, MUTED)
	label_at("EXPLODED ASSEMBLY", Vector2(1464, 78), 23)
	label_at("70 PARTS   /   15 LINKS   /   GODOT", Vector2(1464, 111), 17, MUTED)
	draw_line(Vector2(64, 153), Vector2(1856, 153), Color("324150"), 1, true)
	callout("top_head_shell", "01  /  HEAD SHELL", "Outer enclosure", Vector2(175, 300), true)
	callout("np_f970", "02  /  BATTERY", "Rear power module", Vector2(175, 610), true)
	callout("lens", "03  /  VISION", "Lens and front assembly", Vector2(1465, 395), false)
	callout("sole_right", "04  /  FEET", "Sole and ankle assembly", Vector2(1465, 735), false)
	var stage := "01"
	var title := "One small robot."
	var detail := "Original Microduck geometry, assembled."
	if t >= 3 and t < 7.5:
		stage = "02"
		title = "Every part has a place."
		detail = "Shells, electronics and actuators separate."
	elif t >= 7.5 and t < 13:
		stage = "03"
		title = "Inside Microduck."
		detail = "A closer look at the complete assembly."
	elif t >= 13 and t < 17.5:
		stage = "04"
		title = "Back together."
		detail = "All 70 components return to their original poses."
	elif t >= 17.5:
		stage = "05"
		title = "Small robot. Many moving parts."
		detail = "MICRODUCK  /  Pollen Robotics"
	label_at(stage, Vector2(64, 979), 35, ORANGE)
	label_at(title, Vector2(132, 976), 32)
	label_at(detail, Vector2(133, 1010), 20, MUTED)
	label_at("ASSEMBLY SEPARATION", Vector2(1500, 963), 16, MUTED)
	label_at("%03d %%" % roundi(film.amount * 100), Vector2(1695, 1009), 32, ORANGE)
	draw_line(Vector2(1500, 978), Vector2(1855, 978), Color("324150"), 2)
	draw_line(Vector2(1500, 978), Vector2(1500 + film.amount * 355, 978), ORANGE, 2)
	draw_line(Vector2(64, 1034), Vector2(1856, 1034), Color("324150"), 2)
	draw_line(Vector2(64, 1034), Vector2(64 + clampf(t / 20.0, 0, 1) * 1792, 1034), ORANGE, 2)
	label_at("Model: Pollen Robotics  /  CC BY-NC-SA 4.0  /  Animated exploded view", Vector2(64, 1062), 14, MUTED)
	label_at("RENDERED IN GODOT 4", Vector2(1644, 1062), 14, MUTED)
