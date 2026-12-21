shader_type spatial;
render_mode unshaded, shadows_disabled, depth_draw_never;
uniform float density = 0.48;
void fragment() {
	vec2 d = UV * 2.0 - 1.0;
	ALBEDO = vec3(0.033, 0.02, 0.027);
	ALPHA = density * pow(max(0.0, 1.0 - dot(d, d)), 2.5);
}
