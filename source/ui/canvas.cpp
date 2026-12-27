#include "canvas.h"
#include "font_data.h"
#include <algorithm>
#include <cmath>
#include <cstring>

const Font& titleFont = kTitle;
const Font& bodyFont = kBody;
const Font& titleFor(const std::string& s) {
    return s.find('\xd0') != std::string::npos || s.find('\xd1') != std::string::npos ? kTitleRu : kTitle;
}

// ---- Text
static int nextCode(const std::string& s, size_t& i) {
    unsigned char c = s[i++];
    if (c < 0x80) return c;
    int cp = c >= 0xf0 ? c & 7 : c >= 0xe0 ? c & 15 : c & 31;
    while (i < s.size() && ((unsigned char)s[i] & 0xc0) == 0x80) cp = cp << 6 | ((unsigned char)s[i++] & 63);
    return cp;
}

enum Diacritic { kNone = 0, kCircumflex, kCedilla, kTrema, kAcute, kTilde };

static bool decomposeGlyph(int cp, int& base, int& mark) {
    mark = kNone;
    switch (cp) {
        case 0x00E2: base = 'a'; mark = kCircumflex; return true;
        case 0x00EA: base = 'e'; mark = kCircumflex; return true;
        case 0x00EE: base = 'i'; mark = kCircumflex; return true;
        case 0x00F4: base = 'o'; mark = kCircumflex; return true;
        case 0x00FB: base = 'u'; mark = kCircumflex; return true;
        case 0x00C2: base = 'A'; mark = kCircumflex; return true;
        case 0x00CA: base = 'E'; mark = kCircumflex; return true;
        case 0x00CE: base = 'I'; mark = kCircumflex; return true;
        case 0x00D4: base = 'O'; mark = kCircumflex; return true;
        case 0x00DB: base = 'U'; mark = kCircumflex; return true;
        case 0x00E7: base = 'c'; mark = kCedilla; return true;
        case 0x00C7: base = 'C'; mark = kCedilla; return true;
        case 0x00E4: base = 'a'; mark = kTrema; return true;
        case 0x00EB: base = 'e'; mark = kTrema; return true;
        case 0x00EF: base = 'i'; mark = kTrema; return true;
        case 0x00F6: base = 'o'; mark = kTrema; return true;
        case 0x00FC: base = 'u'; mark = kTrema; return true;
        case 0x00FF: base = 'y'; mark = kTrema; return true;
        case 0x00C4: base = 'A'; mark = kTrema; return true;
        case 0x00CB: base = 'E'; mark = kTrema; return true;
        case 0x00CF: base = 'I'; mark = kTrema; return true;
        case 0x00D6: base = 'O'; mark = kTrema; return true;
        case 0x00DC: base = 'U'; mark = kTrema; return true;
        case 0x00E1: base = 'a'; mark = kAcute; return true;
        case 0x00ED: base = 'i'; mark = kAcute; return true;
        case 0x00F3: base = 'o'; mark = kAcute; return true;
        case 0x00FA: base = 'u'; mark = kAcute; return true;
        case 0x00C1: base = 'A'; mark = kAcute; return true;
        case 0x00CD: base = 'I'; mark = kAcute; return true;
        case 0x00D3: base = 'O'; mark = kAcute; return true;
        case 0x00DA: base = 'U'; mark = kAcute; return true;
        case 0x00F1: base = 'n'; mark = kTilde; return true;
        case 0x00D1: base = 'N'; mark = kTilde; return true;
        case 0x00A0:
        case 0x202F: base = ' '; return true;
        case 0x2018: base = '\''; return true;
        case 0x201C:
        case 0x201D: base = '"'; return true;
        default: return false;
    }
}

static const Glyph& glyphFor(const Font& f, int cp) {
    if (cp >= 0x20 && cp < 0x7f) return f.glyphs[cp - 0x20];
    if (cp >= 0x410 && cp < 0x450) return f.glyphs[95 + cp - 0x410];
    for (size_t i = 0; i < sizeof kExtraCodes / sizeof *kExtraCodes; i++)
        if (kExtraCodes[i] == cp) return f.glyphs[159 + i];
    int base = 0, mark = kNone;
    if (decomposeGlyph(cp, base, mark)) return f.glyphs[base - 0x20];
    return f.glyphs['?' - 0x20];
}

int textWidth(const Font& f, const std::string& s) {
    int w = 0;
    for (size_t i = 0; i < s.size();) w += glyphFor(f, nextCode(s, i)).advance;
    return w;
}

std::string fitText(const Font& f, const std::string& s, int width) {
    if (textWidth(f, s) <= width) return s;
    int w = glyphFor(f, 0x2026).advance;
    size_t i = 0, keep = 0;
    while (i < s.size()) {
        w += glyphFor(f, nextCode(s, i)).advance;
        if (w > width) break;
        keep = i;
    }
    while (keep && s[keep - 1] == ' ') keep--;
    return s.substr(0, keep) + "\xe2\x80\xa6";
}

std::vector<std::string> wrapText(const Font& f, const std::string& s, int width, int maxLines) {
    std::vector<std::string> lines;
    size_t pos = 0;
    while (pos < s.size()) {
        if ((int)lines.size() == maxLines - 1) {
            lines.push_back(fitText(f, s.substr(pos), width));
            break;
        }
        size_t i = pos, space = 0, end = pos;
        int w = 0;
        while (i < s.size()) {
            size_t start = i;
            int cp = nextCode(s, i);
            w += glyphFor(f, cp).advance;
            if (cp == ' ') space = start;
            if (w > width && cp != ' ') break;
            end = i;
        }
        if (end < s.size() && space > pos) end = space;
        if (end == pos) end = i;
        lines.push_back(s.substr(pos, end - pos));
        pos = end;
        while (pos < s.size() && s[pos] == ' ') pos++;
    }
    return lines;
}

// ---- Drawing
void Canvas::clip(Rect r) {
    unclip();
    if (!cut(r)) r = {0, 0, 0, 0};
    clip_ = r;
}

bool Canvas::cut(Rect& r) const {
    int x1 = std::min(r.x + r.w, clip_.x + clip_.w), y1 = std::min(r.y + r.h, clip_.y + clip_.h);
    r.x = std::max(r.x, clip_.x);
    r.y = std::max(r.y, clip_.y);
    r.w = x1 - r.x;
    r.h = y1 - r.y;
    return r.w > 0 && r.h > 0;
}

void Canvas::column(int x, int y0, int y1, Color c) {
    if (x < clip_.x || x >= clip_.x + clip_.w) return;
    y0 = std::max(y0, clip_.y);
    y1 = std::min(y1, clip_.y + clip_.h);
    if (y0 >= y1) return;
    uint8_t* p = at(x, y1 - 1);
    for (int y = y0; y < y1; y++, p += 3) {
        p[0] = c.b;
        p[1] = c.g;
        p[2] = c.r;
    }
}

void Canvas::fill(Rect r, Color c) {
    if (!cut(r)) return;
    column(r.x, r.y, r.y + r.h, c);
    const uint8_t* first = at(r.x, r.y + r.h - 1);
    for (int x = r.x + 1; x < r.x + r.w; x++) memcpy(at(x, r.y + r.h - 1), first, r.h * 3);
}

static inline void mix(uint8_t* p, Color c, int a) {
    p[0] += ((c.b - p[0]) * a) >> 8;
    p[1] += ((c.g - p[1]) * a) >> 8;
    p[2] += ((c.r - p[2]) * a) >> 8;
}

void Canvas::blend(Rect r, Color c, int alpha) {
    if (!cut(r)) return;
    for (int x = r.x; x < r.x + r.w; x++) {
        uint8_t* p = at(x, r.y + r.h - 1);
        for (int i = 0; i < r.h; i++, p += 3) mix(p, c, alpha);
    }
}

static inline void put565(uint8_t* p, uint16_t v) {
    int r = v >> 11, g = v >> 5 & 63, b = v & 31;
    p[0] = (uint8_t)(b << 3 | b >> 2);
    p[1] = (uint8_t)(g << 2 | g >> 4);
    p[2] = (uint8_t)(r << 3 | r >> 2);
}

void Canvas::image(int x, int y, int w, int h, const uint16_t* px) {
    Rect r = {x, y, w, h};
    if (!cut(r)) return;
    for (int cx = r.x; cx < r.x + r.w; cx++) {
        uint8_t* p = at(cx, r.y);
        const uint16_t* s = px + (r.y - y) * w + cx - x;
        for (int i = 0; i < r.h; i++, p -= 3, s += w) put565(p, *s);
    }
}

void Canvas::text(const Font& f, int x, int y, const std::string& s, Color c) {
    auto drawMask = [&](int ox, int oy, int mw, int mh, const uint8_t* mask) {
        Rect r = {ox, oy, mw, mh};
        if (!cut(r)) return;
        for (int cy = r.y; cy < r.y + r.h; cy++)
            for (int cx = r.x; cx < r.x + r.w; cx++) {
                int a = mask[(cy - oy) * mw + (cx - ox)];
                if (a) mix(at(cx, cy), c, a * 17 + 1);
            }
    };
    const bool large = f.line > 20;
    const int stemTop = large ? 13 : 8;
    for (size_t i = 0; i < s.size();) {
        int cp = nextCode(s, i);
        int base = 0, mark = kNone;
        bool hasBaked = (cp >= 0x20 && cp < 0x7f) || (cp >= 0x410 && cp < 0x450);
        if (!hasBaked) {
            for (size_t k = 0; k < sizeof kExtraCodes / sizeof *kExtraCodes; k++)
                if (kExtraCodes[k] == cp) { hasBaked = true; break; }
        }
        bool composed = !hasBaked && decomposeGlyph(cp, base, mark);
        const Glyph& g = glyphFor(f, cp);
        Rect r = {x + g.x, y + g.y, g.w, g.h};
        int gx = r.x, gy = r.y, stride = (g.w + 1) / 2;
        bool dotlessI = composed && base == 'i' && mark != kNone && mark != kCedilla;
        int minGy = dotlessI ? (y + stemTop) : gy;
        if (cut(r)) {
            const uint8_t* bits = f.bits + g.offset;
            for (int cy = std::max(r.y, minGy); cy < r.y + r.h; cy++)
                for (int cx = r.x; cx < r.x + r.w; cx++) {
                    int col = cx - gx, b = bits[(cy - gy) * stride + col / 2];
                    int a = col & 1 ? b & 15 : b >> 4;
                    if (a) mix(at(cx, cy), c, a * 17 + 1);
                }
        }
        if (composed && mark != kNone) {
            int topY = dotlessI ? stemTop : (int)g.y;
            int centerX = x + g.x + g.w / 2;
            if (!large) {
                static const uint8_t kCircS[15] = {
                    0, 0, 15, 0, 0,
                    0, 14, 6, 14, 0,
                    13, 4, 0, 4, 13};
                static const uint8_t kCedS[12] = {
                    0, 10, 0, 0,
                    0, 4, 14, 0,
                    10, 14, 10, 0};
                static const uint8_t kTremaS[10] = {
                    14, 10, 0, 10, 14,
                    12, 8, 0, 8, 12};
                static const uint8_t kAcuteS[6] = {
                    0, 10, 15,
                    14, 10, 0};
                static const uint8_t kTildeS[10] = {
                    8, 15, 10, 0, 10,
                    10, 0, 10, 15, 8};
                if (mark == kCircumflex) drawMask(centerX - 2, y + topY - 4, 5, 3, kCircS);
                else if (mark == kCedilla) drawMask(centerX - 2, y + g.y + g.h - 1, 4, 3, kCedS);
                else if (mark == kTrema) drawMask(centerX - 2, y + topY - 3, 5, 2, kTremaS);
                else if (mark == kAcute) drawMask(centerX - 1, y + topY - 3, 3, 2, kAcuteS);
                else if (mark == kTilde) drawMask(centerX - 2, y + topY - 3, 5, 2, kTildeS);
            } else {
                static const uint8_t kCircL[45] = {
                    0, 0, 0, 8, 15, 8, 0, 0, 0,
                    0, 0, 10, 15, 15, 15, 10, 0, 0,
                    0, 10, 15, 10, 0, 10, 15, 10, 0,
                    8, 15, 10, 0, 0, 0, 10, 15, 8,
                    10, 6, 0, 0, 0, 0, 0, 6, 10};
                static const uint8_t kCedL[30] = {
                    0, 0, 12, 10, 0, 0,
                    0, 0, 8, 15, 10, 0,
                    0, 0, 0, 10, 15, 6,
                    6, 12, 14, 15, 12, 0,
                    0, 10, 14, 10, 0, 0};
                static const uint8_t kTremaL[27] = {
                    0, 12, 12, 0, 0, 0, 12, 12, 0,
                    10, 15, 15, 10, 0, 10, 15, 15, 10,
                    0, 12, 12, 0, 0, 0, 12, 12, 0};
                static const uint8_t kAcuteL[24] = {
                    0, 0, 0, 8, 15, 12,
                    0, 0, 10, 15, 12, 0,
                    0, 12, 15, 8, 0, 0,
                    10, 12, 0, 0, 0, 0};
                static const uint8_t kTildeL[27] = {
                    0, 12, 15, 12, 4, 0, 0, 6, 12,
                    10, 14, 8, 12, 15, 12, 8, 14, 10,
                    12, 6, 0, 0, 4, 12, 15, 12, 0};
                if (mark == kCircumflex) drawMask(centerX - 4, y + topY - 6, 9, 5, kCircL);
                else if (mark == kCedilla) drawMask(centerX - 3, y + g.y + g.h - 1, 6, 5, kCedL);
                else if (mark == kTrema) drawMask(centerX - 4, y + topY - 5, 9, 3, kTremaL);
                else if (mark == kAcute) drawMask(centerX - 3, y + topY - 5, 6, 4, kAcuteL);
                else if (mark == kTilde) drawMask(centerX - 4, y + topY - 5, 9, 3, kTildeL);
            }
        }
        x += g.advance;
    }
}

void Canvas::dot(int cx, int cy, int size, Color c) {
    static uint8_t mask[9][9][9];
    static bool made = false;
    if (!made) {
        made = true;
        for (int s = 0; s <= 8; s++)
            for (int y = 0; y < 9; y++)
                for (int x = 0; x < 9; x++) {
                    float d = sqrtf((float)((x - 4) * (x - 4) + (y - 4) * (y - 4)));
                    float a = s * 0.5f - d + 0.5f;
                    mask[s][y][x] = s == 0 || a <= 0 ? 0 : a >= 1 ? 255 : (uint8_t)(a * 255);
                }
    }
    Rect r = {cx - 4, cy - 4, 9, 9};
    if (size <= 0 || !cut(r)) return;
    if (size > 8) size = 8;
    for (int x = r.x; x < r.x + r.w; x++)
        for (int y = r.y; y < r.y + r.h; y++) {
            int a = mask[size][y - cy + 4][x - cx + 4];
            if (a) mix(at(x, y), c, a + 1);
        }
}

void Canvas::halftone(Rect r, Color c) {
    Rect area = r;
    if (!w_ || r.w <= 0 || r.h <= 0 || !cut(area)) return;
    const int span = std::max(1, r.w + r.h);
    for (int row = 0; row * 6 < r.h + 6; row++) {
        const int cy = r.y + row * 6;
        if (cy + 1 < area.y || cy - 1 >= area.y + area.h) continue;
        for (int col = (row & 1) ? 5 : 0; col < r.w + 6; col += 10) {
            const int cx = r.x + col;
            if (cx + 1 < area.x || cx - 1 >= area.x + area.w) continue;
            const int lvl = (col + row * 6) * 8 / span;
            if (lvl <= 0) continue;
            const int alpha = lvl >= 6 ? 190 : 100 + lvl * 15;
            const int rad = lvl >= 5 ? 1 : 0;
            const int x0 = std::max(area.x, cx - rad), x1 = std::min(area.x + area.w - 1, cx + rad);
            const int y0 = std::max(area.y, cy - rad), y1 = std::min(area.y + area.h - 1, cy + rad);
            for (int x = x0; x <= x1; x++) {
                uint8_t* p = at(x, y1);
                for (int y = y0; y <= y1; y++, p += 3) mix(p, c, alpha);
            }
        }
    }
}

void Canvas::slantImage(int edge, int w, int h, const uint16_t* px) {
    for (int x = 0; x < std::min(w, w_) && x < edge; x++) {
        int rows = std::min(h, (edge - x) * 10);
        uint8_t* p = at(x, 0);
        const uint16_t* s = px + x;
        for (int y = 0; y < rows; y++, p -= 3, s += w) put565(p, *s);
    }
}

void Canvas::slantFill(int from, int to, Color c) {
    for (int x = std::max(0, from - 24); x < to && x < w_; x++)
        column(x, std::max(0, (from - x) * 10), std::min(240, (to - x) * 10), c);
}

void Canvas::sheet(int y, int rise, Color c) {
    for (int x = 0; x < w_; x++) column(x, y - x * rise / w_, 240, c);
}
