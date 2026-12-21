extends Control
## Draw only model-returned image boxes; never project hidden scene objects.

var detections: Array = []

func _draw() -> void:
	var font := ThemeDB.fallback_font
	for detection in detections:
		var box: Array = detection.get("bbox", [])
		if box.size() != 4:
			continue
		var origin := Vector2(float(box[0]), float(box[1])) * size
		var extent := Vector2(float(box[2]) - float(box[0]), float(box[3]) - float(box[1])) * size
		draw_rect(Rect2(origin, extent), Color("e8ca84"), false, 1.5)
		var label := str(detection.get("label", "object"))
		var width := font.get_string_size(label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12).x + 10.0
		var corner := Vector2(clampf(origin.x, 0, size.x - width), origin.y - 19.0)
		if corner.y < 0.0:
			corner.y = minf(origin.y + extent.y + 1.0, size.y - 19.0)
		draw_rect(Rect2(corner, Vector2(width, 18)), Color("122e2aed"))
		draw_string(font, corner + Vector2(5, 13), label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color("fff5d6"))
