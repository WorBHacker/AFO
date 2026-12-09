#version 440
// Liquid glass (Design.md, Д11): what lies under a rounded glass, already blurred, drawn bent near its edge as through
// a thick lens - near the edge each point is taken from further in, so what is under the rim is drawn magnified and
// pushed out; red, green and blue bend a little apart. Then the glass's tint (frost_dim, then frost - as the live
// glass's): whole a `clear` band in from the edge, thinner at the very edge (`edge_tint` of it), so the bending shows
// there - no word stands within that band. Compiled by `pyside6-qsb` into liquid.frag.qsb (the command is in
// LiveGlass.qml); the processor never draws it (Theme.effects).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 extent;     // the glass, in points
    float radius;    // its corners
    float rim;       // how far in from the edge the bending reaches, in points
    float bend;      // how far a point at the very edge is taken from, in points
    float clear;     // how far in from the edge the tint thins, in points
    float edge_tint; // how much of the tint at the very edge, 0..1
    vec4 dim;        // the first tint, premultiplied
    vec4 frost;      // the second, premultiplied
};
layout(binding = 1) uniform sampler2D source;

float box(vec2 p, vec2 half_size, float r)
{
    vec2 q = abs(p) - half_size + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec4 over(vec4 top, vec4 below)
{
    return top + below * (1.0 - top.a);
}

void main()
{
    vec2 half_size = extent * 0.5;
    vec2 p = qt_TexCoord0 * extent - half_size;
    float r = min(radius, min(half_size.x, half_size.y));
    float d = box(p, half_size, r); // below 0 inside, in points
    vec2 e = vec2(0.5, 0.0);
    vec2 n = vec2(box(p + e.xy, half_size, r) - box(p - e.xy, half_size, r),
                  box(p + e.yx, half_size, r) - box(p - e.yx, half_size, r));
    n = dot(n, n) > 0.0 ? normalize(n) : vec2(0.0); // outward
    float depth = clamp(-d / max(rim, 1.0), 0.0, 1.0); // 0 at the edge, 1 a rim's width in
    float lens = (1.0 - depth) * (1.0 - depth);
    vec2 shift = -n * lens * bend / extent; // taken from further in
    vec4 g = texture(source, clamp(qt_TexCoord0 + shift, 0.0, 1.0));
    float red = texture(source, clamp(qt_TexCoord0 + shift * 1.15, 0.0, 1.0)).r;
    float blue = texture(source, clamp(qt_TexCoord0 + shift * 0.85, 0.0, 1.0)).b;
    vec4 seen = vec4(min(red, g.a), g.g, min(blue, g.a), g.a);
    float tint = mix(edge_tint, 1.0, smoothstep(0.0, max(clear, 1.0), -d));
    vec4 glass = over(frost * tint, over(dim * tint, seen));
    float cover = clamp(0.5 - d, 0.0, 1.0);
    fragColor = glass * cover * qt_Opacity;
}
