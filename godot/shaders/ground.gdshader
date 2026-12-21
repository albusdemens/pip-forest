shader_type spatial;
uniform sampler2D grain : repeat_enable, filter_linear_mipmap;
varying vec3 world;
void vertex() {
	world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}
void fragment() {
	vec2 p = world.xz;
	float patch = texture(grain, p * 0.19).r;
	float grit = texture(grain, p * 2.21).r;
	float dust = texture(grain, p * 9.7).r;
	float n = 0.46 * patch + 0.32 * grit + 0.22 * dust;
	float edge = (grit - 0.5) * 0.45 + (patch - 0.5) * 1.12;
	float path = 1.0 - smoothstep(0.60, 1.48, abs(p.y + 3.0 * sin(p.x * 0.1)) + edge);
	float glade = 1.0 - smoothstep(1.26, 2.45, length(p) + edge);
	vec3 sand = mix(vec3(0.42, 0.278, 0.174), vec3(0.71, 0.582, 0.417), n);
	vec3 moss = mix(vec3(0.085, 0.19, 0.109), vec3(0.41, 0.51, 0.173), n);
	float canopy = texture(grain, p * 0.09 + vec2(0.205, 0.07)).r;
	float dapple = smoothstep(0.4, 0.57, canopy * 0.82 + patch * 0.18);
	float pool = max(dapple, 1.0 - smoothstep(0.25, 1.2, length(p)));
	vec3 shade = mix(vec3(0.69, 0.76, 0.81), vec3(1.03, 1.01, 0.95), pool);
	ALBEDO = mix(moss, sand, max(path, glade)) * shade;
	ROUGHNESS = 1.0;
	SPECULAR = 0.07;
}
