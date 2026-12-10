#version 440
// Liquid glass (Design.md, Д11, Д13): what lies under a rounded glass drawn through it as through a thick lens. Near the
// edge each point is taken from further in - what is under the rim is drawn gently magnified and pushed out - and
// from the sharp picture's light and dark over the blurred one's colours, so the bending is seen and no colour comes
// apart: words are drawn with coloured edges for the screen's red, green and blue dots, and magnified they went into a
// rainbow (the user, 2026-12-10). Inside, the blurred picture. The glass is its own colour (frost over frost_dim over the ground) with `share` of what lies under
// it showing through - more at the very edge. Where words lie on it (`words`: what lies on the glass, its alpha, looked
// at `halo` around) its brightness, in linear light, is pulled into `band` towards the glass's own colour: every colour
// of words reads there at 4.5:1 whatever is under it (palette.liquid_band, test_ui_bounds). Without a words' mask
// (`guarded`) the band holds everywhere but the edge, where no word stands. Compiled by `pyside6-qsb` into
// liquid.frag.qsb (the command is in LiveGlass.qml); the processor never draws it (Theme.effects).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 extent;     // the glass, in points
    float radius;    // its corners
    float rim;       // how far in from the edge the bending reaches, in points
    float bend;      // how far a point at the very edge is taken from, in points
    float clear;     // how far in from the edge it is clearer (no word stands there), in points
    float share;     // how much of what lies under it shows through where no words lie, 0..1
    float guarded;   // 1: no words' mask - the band holds everywhere but the edge
    vec2 band;       // where words lie: its brightness, linear, from band.x to band.y
    vec2 halo;       // how far around a word the band holds, in the words' texture coordinates
    vec4 dim;        // the first tint, premultiplied
    vec4 frost;      // the second, premultiplied
    vec4 ground;     // what shows where the picture under it has nothing, opaque
};
layout(binding = 1) uniform sampler2D source; // what lies under it, blurred
layout(binding = 2) uniform sampler2D sharp;  // the same, not blurred
layout(binding = 3) uniform sampler2D words;  // what lies on the glass

float box(vec2 p, vec2 half_size, float r)
{
    vec2 q = abs(p) - half_size + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec4 over(vec4 top, vec4 below)
{
    return top + below * (1.0 - top.a);
}

float lin1(float c)
{
    return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4);
}

float enc1(float c)
{
    c = clamp(c, 0.0, 1.0);
    return c <= 0.0031308 ? c * 12.92 : 1.055 * pow(c, 1.0 / 2.4) - 0.055;
}

vec3 lin(vec3 c)
{
    return vec3(lin1(c.r), lin1(c.g), lin1(c.b));
}

vec3 enc(vec3 c)
{
    return vec3(enc1(c.r), enc1(c.g), enc1(c.b));
}

float bright(vec3 l)
{
    return dot(l, vec3(0.2126, 0.7152, 0.0722));
}

float lying(vec2 uv)
{
    float m = texture(words, uv).a;
    m = max(m, texture(words, clamp(uv + vec2(halo.x, 0.0), 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv - vec2(halo.x, 0.0), 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv + vec2(0.0, halo.y), 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv - vec2(0.0, halo.y), 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv + halo * 0.7, 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv - halo * 0.7, 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv + vec2(halo.x, -halo.y) * 0.7, 0.0, 1.0)).a);
    m = max(m, texture(words, clamp(uv + vec2(-halo.x, halo.y) * 0.7, 0.0, 1.0)).a);
    return m;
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
    vec2 at = clamp(qt_TexCoord0 + shift, 0.0, 1.0);
    vec4 soft = texture(source, at);
    vec4 crisp = texture(sharp, at);
    crisp.rgb = clamp(soft.rgb + vec3(bright(crisp.rgb) - bright(soft.rgb)), 0.0, crisp.a);
    vec4 seen = mix(soft, crisp, smoothstep(0.0, 1.0, lens));
    vec3 under = over(seen, ground).rgb;
    vec3 own = over(frost, over(dim, ground)).rgb;
    float edge = 1.0 - smoothstep(0.0, max(clear, 1.0), -d); // 1 at the very edge, 0 from `clear` in
    vec3 glass = lin(mix(own, under, mix(share, max(share, 0.7), edge)));
    // where words lie, its brightness pulled into the band towards its own colour
    vec3 mine = lin(own);
    float now = bright(glass), base = bright(mine);
    float wanted = clamp(now, band.x, band.y);
    vec3 held = abs(now - base) > 1e-6 ? mine + (glass - mine) * ((wanted - base) / (now - base)) : glass;
    float hold = max(guarded * (1.0 - edge), smoothstep(0.0, 0.06, lying(qt_TexCoord0)));
    float cover = clamp(0.5 - d, 0.0, 1.0);
    fragColor = vec4(enc(mix(glass, held, hold)), 1.0) * cover * qt_Opacity;
}
