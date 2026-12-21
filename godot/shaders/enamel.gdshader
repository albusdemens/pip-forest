shader_type spatial;

// Painted enamel with a soft sky reflection. Vertex alpha controls the LEDs.
void fragment() {
	vec3 n = normalize(NORMAL);
	float edge = 1.0 - clamp(dot(n, VIEW), 0.0, 1.0);
	vec3 reflected = reflect(-VIEW, n);
	float sky = smoothstep(0.35, 0.8, reflected.y);
	float shine = 0.048 * sky + 0.10 * pow(edge, 3.0);
	ALBEDO = COLOR.rgb * 0.86;
	ROUGHNESS = 0.43;
	SPECULAR = 0.29;
	EMISSION = vec3(0.76, 0.89, 1.0) * shine + COLOR.rgb * (1.0 - COLOR.a);
}
