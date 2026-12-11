#version 440
// Liquid glass (Design.md, Д11, Д13, Д15.2, Д15.7): what lies under a rounded glass, blurred hard, seen through the
// glass's own colour (frost over frost_dim over the ground, `sheen` lighter at its top - seen over a flat ground too) -
// `share` of it showing through, the same all over the glass. No plate under a word and no clearer band along the edge:
// under the words and icons of the search window the glass was denser than between them - «какой-то матовое
// поверхность нужно это убрать нужно сделать чистым» -, and along the edge it drew what lay under it clearer and more
// colourful - «радужное переливание», «мне нужно именно перегебание света как у мака» (the user, 2026-12-10). Its
// brightness, in linear light, is kept in `band` everywhere - as it is near the glass's own, ever slower towards the
// band's edges, never past them: every colour of words reads on it at 4.5:1 whatever lies under it
// (palette.liquid_band, test_ui_bounds), so words need no ground of their own. Under a dialog the window is dimmed
// (`veil`), and what the glass shows is dimmed so too. What lies under it is drawn more colourful than it is (`vivid`,
// Д15.14: «вообще эффекта стекла не видно цвета обекта под ним» - blurred hard and dimmed into the band, a thing's
// colour was all but gone; its brightness, what words are read against, is the band's as before). The light bends at its edge as at a thick glass's: within `rim` the picture is taken from further in (a
// lens; the picture is the blurred one - no word and no colour of its own is drawn there), and within `clear` of the
// edge, where no word stands, the side that faces the light is lit, the far one catches the light that went through
// the glass, and a thin shade just inside the edge gives it its thickness (`gleam`: how strong). Compiled by
// `pyside6-qsb` into liquid.frag.qsb (the command is in LiveGlass.qml); the processor never draws it (Theme.effects).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 extent;     // the glass, in points
    float radius;    // its corners
    float rim;       // how far in from the edge the bending reaches, in points
    float bend;      // how far a point at the very edge is taken from, in points
    float clear;     // how far in from the edge no word stands: the edge's light and shade lie there, in points
    float share;     // how much of what lies under it shows through, 0..1
    float sheen;     // the glass's own light: this much towards white at its top, none at its bottom
    float gleam;     // the light its edge catches, 0..1: added where it faces the light and on the far side
    float vivid;     // how much more colourful than it is the picture under the glass is drawn: 1 - as it is
    vec2 band;       // its brightness, linear, is kept from band.x to band.y
    vec4 dim;        // the first tint, premultiplied
    vec4 frost;      // the second, premultiplied
    vec4 ground;     // what shows where the picture under it has nothing, opaque
    vec4 veil;       // what dims the window behind a dialog, premultiplied: laid over the picture under the glass too
};
layout(binding = 1) uniform sampler2D source; // what lies under it, blurred hard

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

// a brightness kept in the band: as it is through the nearer part of the way from the glass's own to the band's edge
// (`knee` of it - what usually lies under the glass shows as it did), past that brought towards the edge ever slower,
// never past it
float eased(float now, float base, float low, float high)
{
    const float knee = 0.6;
    float room = now > base ? max(high - base, 0.0001) : max(base - low, 0.0001);
    float t = abs(now - base) / room;
    if (t <= knee)
        return now;
    float kept = knee + (1.0 - knee) * (1.0 - exp(-(t - knee) / (1.0 - knee)));
    return now > base ? base + room * kept : base - room * kept;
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
    vec4 seen = texture(source, clamp(qt_TexCoord0 + shift, 0.0, 1.0));
    vec3 under = over(veil, over(seen, ground)).rgb;
    float grey = dot(under, vec3(0.299, 0.587, 0.114));
    under = clamp(vec3(grey) + (under - vec3(grey)) * vivid, 0.0, 1.0); // its colour, stronger
    vec3 own = over(frost, over(dim, ground)).rgb;
    own = mix(own, vec3(1.0), sheen * (1.0 - qt_TexCoord0.y));
    vec3 glass = lin(mix(own, under, share));
    // its brightness eased into the band, its hue kept as far as the brightness lets
    float now = bright(glass), base = bright(lin(own));
    float wanted = eased(now, base, min(band.x, base), max(band.y, base));
    vec3 hue = (glass - vec3(now)) * min(1.0, wanted / max(now, 0.0001)); // darker - as much less colourful
    float least = min(hue.r, min(hue.g, hue.b)), most = max(hue.r, max(hue.g, hue.b));
    float fits = min(1.0, min(wanted / max(-least, 0.0001), (1.0 - wanted) / max(most, 0.0001)));
    vec3 colour = vec3(wanted) + hue * fits;
    // the edge: lit where it faces the light, a fainter light on the far side, a thin shade just inside it
    float facing = dot(n, normalize(vec2(-0.55, -1.0)));
    float near = max(facing, 0.0), far = max(-facing, 0.0);
    float edge = 1.0 - smoothstep(0.0, max(clear, 1.0), -d); // 1 at the very edge, 0 from `clear` in
    float shade = smoothstep(0.0, 1.5, -d) * edge * (1.0 - 0.7 * near);
    colour *= 1.0 - 0.35 * gleam * shade;
    colour += vec3(gleam * edge * edge * (0.55 * near * near + 0.4 * far * far));
    float cover = clamp(0.5 - d, 0.0, 1.0);
    fragColor = vec4(enc(colour), 1.0) * cover * qt_Opacity;
}
