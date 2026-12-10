#version 440
// Liquid glass (Design.md, Д11, Д13, Д15.2): what lies under a rounded glass drawn through it as through a thick lens.
// Near the edge each point is taken from further in - what is under the rim is drawn gently magnified and pushed out -
// and from the soft picture (a quarter of the points: a word there is a smudge, a card's edge still an edge), so the
// bending is seen and nothing under the rim can be read: the sharp picture drew other words along the edge, cut and
// magnified (the shots of 2026-12-10), and before that in a rainbow (the user, 2026-12-10, Д13.7). Inside, the picture
// blurred hard: words under the glass are soft spots of colour. The glass is its own colour (frost over frost_dim over
// the ground, `sheen` lighter at its top - seen over a flat ground too) with `share` of what lies under it showing
// through, `vivid` times as colourful - more at the very edge. Under a dialog the window is dimmed (`veil`), and what
// the glass shows is dimmed so too: bare, the navigator's tabs under the settings window showed through as light spots,
// brighter than the dimmed window round it (the user, 2026-12-10). Where words lie on it (`words`: what lies on the glass,
// its alpha, looked at `halo` around) its brightness, in linear light, is eased into `band` - ever slower towards the
// band's edges, never past them - at the glass's own hue mixed with the hue of what is under it: every colour of words
// reads there at 4.5:1 whatever is under it (palette.liquid_band, test_ui_bounds). Further from the words, to three
// `halo`s, the hold fades: no plate with a hard edge round a row. Without a words' mask (`guarded`) the band holds
// everywhere but the edge, where no word stands. Compiled by `pyside6-qsb` into liquid.frag.qsb (the command is in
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
    float clear;     // how far in from the edge it is clearer (no word stands there), in points
    float share;     // how much of what lies under it shows through where no words lie, 0..1
    float guarded;   // 1: no words' mask - the band holds everywhere but the edge
    float vivid;     // how many times as colourful what shows through is; 1 - as it is
    float sheen;     // the glass's own light: this much towards white at its top, none at its bottom
    vec2 band;       // where words lie: its brightness, linear, from band.x to band.y
    vec2 halo;       // how far around a word the band holds, in the words' texture coordinates
    vec4 dim;        // the first tint, premultiplied
    vec4 frost;      // the second, premultiplied
    vec4 ground;     // what shows where the picture under it has nothing, opaque
    vec4 veil;       // what dims the window behind a dialog, premultiplied: laid over the picture under the glass too
};
layout(binding = 1) uniform sampler2D source; // what lies under it, blurred hard
layout(binding = 2) uniform sampler2D sharp;  // the same at a quarter of its points: soft, not blurred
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

float lies(vec2 uv)
{
    return texture(words, clamp(uv, 0.0, 1.0)).a;
}

// 1 where a word lies or one stands within `halo`
float lying(vec2 uv)
{
    float m = lies(uv);
    m = max(m, lies(uv + vec2(halo.x, 0.0)));
    m = max(m, lies(uv - vec2(halo.x, 0.0)));
    m = max(m, lies(uv + vec2(0.0, halo.y)));
    m = max(m, lies(uv - vec2(0.0, halo.y)));
    m = max(m, lies(uv + halo * 0.7));
    m = max(m, lies(uv - halo * 0.7));
    m = max(m, lies(uv + vec2(halo.x, -halo.y) * 0.7));
    m = max(m, lies(uv + vec2(-halo.x, halo.y) * 0.7));
    return m;
}

// how much lies two and three `halo`s around: the hold fades out there
float around(vec2 uv)
{
    float sum = 0.0;
    for (int i = 0; i < 8; ++i) {
        float turn = 0.7853982 * float(i);
        vec2 way = vec2(cos(turn), sin(turn)) * halo;
        sum += lies(uv + way * 2.0) + lies(uv + way * 3.2);
    }
    return sum / 16.0;
}

// a brightness brought towards the band's edge ever slower and never past it; next to the glass's own - as it is
float eased(float now, float base, float low, float high)
{
    if (now > base) {
        float room = max(high - base, 0.0001);
        return base + room * (1.0 - exp(-(now - base) / room));
    }
    float room = max(base - low, 0.0001);
    return base - room * (1.0 - exp(-(base - now) / room));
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
    vec4 seen = mix(texture(source, at), texture(sharp, at), smoothstep(0.0, 1.0, lens));
    vec3 under = over(veil, over(seen, ground)).rgb;
    float grey = bright(under);
    under = clamp(vec3(grey) + (under - vec3(grey)) * vivid, 0.0, 1.0);
    vec3 own = over(frost, over(dim, ground)).rgb;
    own = mix(own, vec3(1.0), sheen * (1.0 - qt_TexCoord0.y));
    float edge = 1.0 - smoothstep(0.0, max(clear, 1.0), -d); // 1 at the very edge, 0 from `clear` in
    vec3 glass = lin(mix(own, under, mix(share, max(share, 0.7), edge)));
    // where words lie: its brightness eased into the band, at its own hue and half the hue of what is under it
    vec3 mine = lin(own);
    float now = bright(glass), base = bright(mine);
    float wanted = eased(now, base, min(band.x, base), max(band.y, base));
    vec3 hue = glass - vec3(now); // what is under it without its brightness: adds none
    float least = min(hue.r, min(hue.g, hue.b)), most = max(hue.r, max(hue.g, hue.b));
    float fits = min(1.0, min(wanted / max(-least, 0.0001), (1.0 - wanted) / max(most, 0.0001)));
    vec3 held = mix(mine * (wanted / max(base, 0.0001)), vec3(wanted) + hue * fits, 0.5);
    float hold = max(guarded * (1.0 - edge),
                     max(smoothstep(0.0, 0.06, lying(qt_TexCoord0)), smoothstep(0.0, 0.5, around(qt_TexCoord0))));
    float cover = clamp(0.5 - d, 0.0, 1.0);
    fragColor = vec4(enc(mix(glass, held, hold)), 1.0) * cover * qt_Opacity;
}
