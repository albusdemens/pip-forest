shader_type spatial;
uniform sampler2D grain : repeat_enable, filter_linear_mipmap;
varying vec3 world;
void vertex() {
	world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}
void fragment() {
	vec2 uv = vec2(UV.x, world.y * 0.044);
	float ridge = texture(grain, uv * vec2(2.3, 1.3)).r;
	float rough = texture(grain, uv * vec2(7.0, 3.0)).r;
	vec3 wood = COLOR.rgb * (0.6 + 0.52 * ridge + 0.32 * rough);
	if (COLOR.r > 0.61) {
		float marks = texture(grain, uv * vec2(0.6, 7.0)).r;
		wood *= 0.89 - 0.56 * smoothstep(0.58, 0.68, marks);
	}
	float moss = smoothstep(0.12, 0.62, ridge - world.y * 0.55);
	ALBEDO = mix(wood, vec3(0.23, 0.31, 0.13), moss);
	ROUGHNESS = 1.0;
}
