#version 440
// Liquid glass's rim (Design.md, Д11, Д13, Д15.7): the light caught by a thick glass's edge - a thin bright line along
// the rim, strongest where the edge faces the light (up and to the left), a fainter one on the far side, where the
// light that went through the glass comes out, next to none on the sides between - and a soft glow a few points in.
// With the mouse over the glass (`lit`) a brighter light stands on the rim nearest it and follows it; `wide` - it runs
// far along that side (the side panel's edge under the mouse that drags its width: the user, 2026-12-10). The light is
// white with a little of the colour of what lies under the glass there (`tinted` of it): more of it drew the colours
// under the rim again, along the whole edge («радужное переливание», the user, 2026-12-10). Drawn over the glass's
// tint, under its words: only within `glow` points of the edge, where no word stands. Compiled by `pyside6-qsb` into
// rim.frag.qsb (LiveGlass.qml).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 extent;    // the glass, in points
    float radius;   // its corners
    float glow;     // how far in the soft light reaches, in points
    float strength; // how strong at its brightest, 0..1
    vec4 light;     // the light's colour, opaque
    vec2 pointer;   // the mouse, in the glass's points
    float lit;      // 0..1: the mouse over the glass
    float tinted;   // how much of the light takes the colour under it, 0..1
    float wide;     // 0..1: the light by the mouse runs along the edge, up and down from it - the side lit whole
};
layout(binding = 1) uniform sampler2D seen; // what lies under the glass

float box(vec2 p, vec2 half_size, float r)
{
    vec2 q = abs(p) - half_size + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main()
{
    vec2 half_size = extent * 0.5;
    vec2 p = qt_TexCoord0 * extent - half_size;
    float r = min(radius, min(half_size.x, half_size.y));
    float d = box(p, half_size, r);
    vec2 e = vec2(0.5, 0.0);
    vec2 n = vec2(box(p + e.xy, half_size, r) - box(p - e.xy, half_size, r),
                  box(p + e.yx, half_size, r) - box(p - e.yx, half_size, r));
    n = dot(n, n) > 0.0 ? normalize(n) : vec2(0.0);
    float facing = dot(n, normalize(vec2(-0.55, -1.0))); // 1 where the edge faces the light
    float near = max(facing, 0.0) * (1.0 - 0.5 * lit), far = max(-facing, 0.0);
    vec2 to = p - (pointer - half_size);
    to.y *= 1.0 - 0.85 * wide; // along the side the light reaches further: the panel's edge that is dragged
    float reach = max(48.0, 0.3 * min(extent.x, extent.y));
    float spot = lit * exp(-dot(to, to) / (2.0 * reach * reach)); // the rim nearest the mouse
    float line = 1.0 - smoothstep(0.0, 1.4, -d); // the edge's own line
    float soft = 1.0 - smoothstep(0.0, max(glow, 1.0), -d);
    float shine = line * (0.2 + 0.8 * near * near + 0.55 * far * far + 1.1 * spot)
                  + soft * soft * (0.3 * near + 0.12 * far + 0.55 * spot);
    vec4 under = texture(seen, clamp(qt_TexCoord0 - n * glow / extent, 0.0, 1.0));
    vec3 colour = under.a > 0.0 ? clamp(under.rgb / under.a * 1.35 + 0.12, 0.0, 1.0) : light.rgb;
    colour = mix(light.rgb, colour, tinted);
    float cover = clamp(0.5 - d, 0.0, 1.0);
    float a = clamp(shine, 0.0, 1.0) * strength * cover * qt_Opacity;
    fragColor = vec4(colour * a, a);
}
