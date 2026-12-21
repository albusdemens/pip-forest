shader_type spatial;
render_mode cull_disabled;
varying float height;
void vertex() {
	height = clamp(UV.y, 0.0, 1.0);
	vec3 world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float wave = sin(TIME * 1.65 + world.x * 1.85 + world.z * 1.18);
	VERTEX.x += (0.018 * wave + 0.009 * sin(TIME * 3.0 + world.z * 3.0)) * height * height;
}
void fragment() {
	if (!FRONT_FACING) { NORMAL = -NORMAL; }
	ALBEDO = mix(vec3(0.15, 0.25, 0.10), COLOR.rgb * 0.84, height);
	ROUGHNESS = 1.0;
	SPECULAR = 0.0;
}
