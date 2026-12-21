shader_type spatial;
uniform sampler2D grain : repeat_enable, filter_linear_mipmap;
varying vec3 local;
varying vec3 world;
void vertex() {
	local = VERTEX;
	world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float wave = sin(world.x * 3.0 + world.z * 2.2 + world.y * 3.6);
	VERTEX += NORMAL * (wave * 0.075 + 0.03 * sin(TIME * 1.3 + world.x));
}
void fragment() {
	vec2 uv = vec2(world.x + world.z * 0.61, world.y + world.z * 0.35);
	float patches = texture(grain, uv * 0.16).r;
	float flecks = texture(grain, uv * 0.65).r;
	float light = smoothstep(-0.75, 0.95, local.y + (patches - 0.5) * 1.4);
	vec3 tint = mix(vec3(0.49, 0.61, 0.63), vec3(1.16, 1.15, 0.88), light);
	ALBEDO = COLOR.rgb * tint * (0.8 + flecks * 0.38);
	ROUGHNESS = 1.0;
	SPECULAR = 0.04;
}
