#version 440
// What scrolls goes out softly at the edge it scrolls under (Design.md, Д15.7; the user, 2026-12-10: «нужно плавный
// уход в верх а не резкий»): a scroll area drawn through this (its layer) fades to nothing over `upper` points at its
// top and `lower` points at its bottom - each 0 while nothing is hidden past that edge, so a list at its start keeps
// its first row whole. Compiled by `pyside6-qsb` into fade.frag.qsb (the command is in LiveGlass.qml); the processor
// cuts the area straight, as before (EdgeFade.qml).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float tall;    // the area's height, in points
    float upper;   // how far the fade at the top reaches, in points; 0 - none
    float lower;   // at the bottom
};
layout(binding = 1) uniform sampler2D source;

void main()
{
    float y = qt_TexCoord0.y * tall;
    float a = smoothstep(0.0, max(upper, 0.0001), y) * smoothstep(0.0, max(lower, 0.0001), tall - y);
    fragColor = texture(source, qt_TexCoord0) * a * qt_Opacity;
}
