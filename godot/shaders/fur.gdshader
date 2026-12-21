shader_type spatial;
// Opaque vertex-painted coat. Each tuft belongs to the silhouette.
// Alpha stores the amount of light in eye reflections.
varying vec3 coat;
void vertex() {
	coat = VERTEX;
}
void fragment() {
	vec3 fibers = coat * vec3(490.0, 178.0, 480.0);
	float fade = 1.0 - smoothstep(0.45, 1.6, length(fwidth(fibers)));
	vec3 cell = fract(floor(fibers) * vec3(0.1031, 0.1030, 0.0973));
	cell += dot(cell, cell.yzx + 33.33);
	float grain = fract((cell.x + cell.y) * cell.z);
	float edge = 1.0 - max(dot(NORMAL, VIEW), 0.0);
	ALBEDO = COLOR.rgb * (0.94 + fade * (grain - 0.5) * 0.045);
	EMISSION = COLOR.rgb * (1.0 - COLOR.a + 0.095 * edge * edge);
	ROUGHNESS = 0.93;
	SPECULAR = 0.15;
}
