#version 440
// A bead of glass (Design.md, Д15.7; the user, 2026-12-10: «нужно стеклянная кнопки как у мака и переключатели у нас
// всё матовая»): a button, the chosen plate of a choice, a switch's or a slider's knob - a rounded shape of clear glass
// with nothing bent under it (a button lies on a flat card: there is nothing to bend), told by its light alone. Its
// own colour, lighter at the top than at the bottom (`fill` to `low`); a hairline round it (`hair`: a light theme's
// glass on a light card is seen by it); a thin bright line along its rim, strongest where the edge faces the light (up
// and to the left), a fainter one on the far side where the light that went through the glass comes out, next to none
// on the sides between; a soft light a few points in from the lit edge - its thickness. Under the mouse (`lit`) the
// whole rim is brighter. One pass, no picture taken: a window may show dozens of them. Compiled by `pyside6-qsb` into
// bead.frag.qsb (the command is in LiveGlass.qml); the processor draws a gradient and a hairline instead (Bead.qml).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 extent;    // the bead, in points
    float radius;   // its corners
    float bevel;    // how far in the soft light reaches, in points
    float gleam;    // how strong the rim's light is at its brightest, 0..1
    float lit;      // 0..1: under the mouse
    vec4 fill;      // its colour at the top, premultiplied
    vec4 low;       // at the bottom, premultiplied
    vec4 hair;      // the hairline round it, premultiplied
    vec4 light;     // the light's colour, opaque
};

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
    float near = max(facing, 0.0), far = max(-facing, 0.0);
    float line = 1.0 - smoothstep(0.0, 1.2, -d); // the rim's own line
    float soft = 1.0 - smoothstep(0.0, max(bevel, 1.0), -d);
    float shine = line * (0.2 + 0.8 * near * near + 0.5 * far * far + 0.35 * lit)
                  + soft * soft * (0.28 * near + 0.1 * far + 0.08 * lit);
    float a = clamp(shine, 0.0, 1.0) * gleam;
    vec4 body = mix(fill, low, qt_TexCoord0.y);
    body = hair * line + body * (1.0 - hair.a * line);
    vec4 colour = vec4(light.rgb * a, a) + body * (1.0 - a);
    float cover = clamp(0.5 - d, 0.0, 1.0);
    fragColor = colour * cover * qt_Opacity;
}
