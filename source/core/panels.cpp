#include "panels.h"
#include "view.h"
#include <algorithm>
#include <cmath>

namespace {
struct Finder {
    int w, h, minW, minH, minGap, sens, bleed;
    bool ltr;
    std::vector<uint8_t> ink;     // 1 where a pixel differs from the paper
    std::vector<uint8_t> bInk;    // border-sensitive ink (survives thin lines in downscaled blocks)
    std::vector<uint8_t> gPaper;  // gutter-sensitive paper (survives misaligned 1-2 px gutters)
    std::vector<Box> out;

    static int countBuf(const std::vector<uint8_t>& buf, int stride, const Box& b, bool row, int i) {
        int n = 0;
        if (row) for (int x = 0; x < b.w; x++) n += buf[(b.y + i) * stride + b.x + x];
        else for (int y = 0; y < b.h; y++) n += buf[(b.y + y) * stride + b.x + i];
        return n;
    }
    int count(const Box& b, bool row, int i) const { return countBuf(ink, w, b, row, i); }
    bool empty(const Box& b, bool row, int i, int tol) const { return count(b, row, i) <= tol; }

    Box trim(Box b) const {
        const int tol = sens == 2 ? 2 : 1;
        while (b.h > 0 && empty(b, true, 0, tol)) { b.y++; b.h--; }
        while (b.h > 0 && empty(b, true, b.h - 1, tol)) b.h--;
        while (b.w > 0 && empty(b, false, 0, tol)) { b.x++; b.w--; }
        while (b.w > 0 && empty(b, false, b.w - 1, tol)) b.w--;
        return b;
    }

    std::vector<Box> slice(const Box& b, bool rows, std::vector<int> cuts) const {
        const int size = rows ? b.h : b.w;
        cuts.push_back(size);
        std::vector<Box> parts;
        int at = 0;
        for (int c : cuts) {
            parts.push_back(rows ? Box{b.x, b.y + at, b.w, c - at} : Box{b.x + at, b.y, c - at, b.h});
            at = c;
        }
        return parts;
    }

    // Cuts along every empty (or nearly empty) band. Pieces too small for a panel join their neighbour.
    std::vector<Box> cut(const Box& b, bool rows) const {
        const int size = rows ? b.h : b.w, cross = rows ? b.w : b.h;
        const int least = rows ? minH : minW;
        const int tol = sens == 0 ? 1 : sens == 1 ? std::max(1, cross / 120) : std::max(2, cross / 45);
        int from = 0, gap = 0;
        std::vector<int> cuts;
        for (int i = 0; i < size; i++) {
            if (empty(b, rows, i, tol)) { gap++; continue; }
            if (gap >= minGap && i - gap - from >= least && size - i >= least) {
                cuts.push_back(i - gap / 2);
                from = i;
            }
            gap = 0;
        }
        return slice(b, rows, std::move(cuts));
    }

    // Fallback for real manga gutters crossed by speech bubbles/bleeds or narrower than 3 px:
    // looks for a straight paper line flanked on both sides by aligned parallel border ink.
    std::vector<Box> cutBordered(const Box& b, bool rows) const {
        if (bleed == 0) return {};
        const int size = rows ? b.h : b.w, cross = rows ? b.w : b.h;
        const int least = rows ? minH : minW;
        if (size < least * 2 || cross < 20) return {};
        const int matchPct = bleed == 1 ? 65 : bleed == 2 ? 50 : 38;
        const int paperPct = bleed == 1 ? 68 : bleed == 2 ? 55 : 42;
        const int minMatch = (cross * matchPct + 99) / 100;
        const int minPaper = (cross * paperPct + 99) / 100;
        const int maxHalf = 6;

        std::vector<int> inkCnt(size), paperCnt(size);
        for (int i = 0; i < size; i++) {
            inkCnt[i] = countBuf(bInk, w, b, rows, i);
            paperCnt[i] = countBuf(gPaper, w, b, rows, i);
        }

        std::vector<int> score(size, 0);
        for (int i = least; i <= size - least; i++) {
            if (paperCnt[i] < minPaper) continue;
            int iL = -1, iR = -1;
            for (int d = 1; d <= maxHalf && i - d >= 0; d++)
                if (inkCnt[i - d] >= minMatch) { iL = i - d; break; }
            for (int d = 1; d <= maxHalf && i + d < size; d++)
                if (inkCnt[i + d] >= minMatch) { iR = i + d; break; }
            if (iL < 0 || iR < 0) continue;
            int matches = 0;
            if (rows) {
                for (int x = 0; x < cross; x++)
                    matches += bInk[(b.y + iL) * w + b.x + x] && gPaper[(b.y + i) * w + b.x + x] &&
                               bInk[(b.y + iR) * w + b.x + x];
            } else {
                for (int y = 0; y < cross; y++)
                    matches += bInk[(b.y + y) * w + b.x + iL] && gPaper[(b.y + y) * w + b.x + i] &&
                               bInk[(b.y + y) * w + b.x + iR];
            }
            if (matches >= minMatch) score[i] = matches;
        }

        // Group adjacent high-scoring lines into peaks, then greedily pick best-spaced cuts.
        struct Peak { int pos, val; };
        std::vector<Peak> peaks;
        for (int i = least; i <= size - least;) {
            if (!score[i]) { i++; continue; }
            int best = score[i], start = i;
            while (i <= size - least && score[i]) {
                if (score[i] > best) best = score[i];
                i++;
            }
            int lo = start, hi = i - 1;
            while (score[lo] < best) lo++;
            while (score[hi] < best) hi--;
            peaks.push_back({(lo + hi) / 2, best});
        }
        if (peaks.empty()) return {};
        std::sort(peaks.begin(), peaks.end(), [](const Peak& a, const Peak& b) { return a.val > b.val; });
        std::vector<int> cuts;
        for (const Peak& p : peaks) {
            bool far = true;
            for (int c : cuts)
                if (abs(c - p.pos) < least) { far = false; break; }
            if (far) cuts.push_back(p.pos);
        }
        std::sort(cuts.begin(), cuts.end());
        return slice(b, rows, std::move(cuts));
    }

    void split(Box b, int depth) {
        b = trim(b);
        if (b.w < minW / 2 || b.h < minH / 2) return;
        if (depth < 8) {
            for (bool rows : {true, false}) {
                std::vector<Box> parts = cut(b, rows);
                if (parts.size() < 2) continue;
                if (!rows && !ltr) std::reverse(parts.begin(), parts.end());
                for (auto& p : parts) split(p, depth + 1);
                return;
            }
            for (bool rows : {true, false}) {
                std::vector<Box> parts = cutBordered(b, rows);
                if (parts.size() < 2) continue;
                if (!rows && !ltr) std::reverse(parts.begin(), parts.end());
                for (auto& p : parts) split(p, depth + 1);
                return;
            }
        }
        out.push_back(b);
    }
};
}  // namespace

std::vector<Box> findPanels(const Bitmap& page, bool ltr, const PanelOptions& opt) {
    const std::vector<Box> whole = {{0, 0, page.w, page.h}};
    if (page.rgb.empty()) return whole;
    const int k = std::max(1, page.w / 400);
    const int w = page.w / k, h = page.h / k;
    if (w < 40 || h < 40) return whole;
    const int minW = w / 8, minH = h / 12;
    const int minGap = opt.gap == 0 ? 2 : opt.gap == 2 ? 5 : 3;
    const int maxPanels = opt.sens == 0 ? 14 : opt.sens == 1 ? 16 : 18;
    const int64_t totalArea = (int64_t)w * h;

    // Strict mode keeps min/max on the green channel so thin borders survive; balanced/tolerant use
    // average luminance so JPEG speckles or halftone dots do not poison an entire block.
    std::vector<uint8_t> dark(w * h), light(w * h), avg(w * h);
    for (int x = 0; x < w; x++)
        for (int y = 0; y < h; y++) {
            int lo = 255, hi = 0, sum = 0;
            for (int i = 0; i < k * k; i++) {
                const uint8_t* px = &page.rgb[page.at(x * k + i % k, y * k + i / k)];
                int g = px[1];
                int lum = (px[0] + g * 2 + px[2]) >> 2;
                lo = std::min(lo, g);
                hi = std::max(hi, g);
                sum += lum;
            }
            dark[y * w + x] = (uint8_t)lo;
            light[y * w + x] = (uint8_t)hi;
            avg[y * w + x] = (uint8_t)(sum / (k * k));
        }

    // Guess whether the paper is white or black from the outer margin.
    int bright = 0, total = 0;
    const std::vector<uint8_t>& sample = opt.sens == 0 ? dark : avg;
    for (int y = 0; y < h; y += 2)
        for (int x : {1, 2, w - 3, w - 2}) { bright += sample[y * w + x] > 190; total++; }
    for (int x = 0; x < w; x += 2)
        for (int y : {1, 2, h - 3, h - 2}) { bright += sample[y * w + x] > 190; total++; }
    const bool marginWhite = bright * 5 >= total * 2;

    auto runPass = [&](bool white, int minAreaRatio) -> std::vector<Box> {
        Finder f;
        f.w = w;
        f.h = h;
        f.minW = minW;
        f.minH = minH;
        f.minGap = minGap;
        f.sens = opt.sens;
        f.bleed = opt.bleed;
        f.ltr = ltr;
        f.ink.resize((size_t)w * h);
        f.bInk.resize((size_t)w * h);
        f.gPaper.resize((size_t)w * h);
        if (opt.sens == 0) {
            for (size_t i = 0; i < f.ink.size(); i++) f.ink[i] = white ? dark[i] < 170 : light[i] > 85;
        } else {
            const int hi = opt.sens == 1 ? 200 : 185, lo = opt.sens == 1 ? 55 : 70;
            for (size_t i = 0; i < f.ink.size(); i++) f.ink[i] = white ? avg[i] < hi : avg[i] > lo;
        }
        if (opt.bleed > 0) {
            for (size_t i = 0; i < f.ink.size(); i++) {
                f.bInk[i] = white ? dark[i] < 165 : light[i] > 90;
                f.gPaper[i] = white ? (light[i] > 200 && avg[i] > 115) : (dark[i] < 55 && avg[i] < 140);
            }
        }
        f.split({0, 0, w, h}, 0);
        int64_t area = 0;
        for (auto& b : f.out) area += (int64_t)b.w * b.h;
        if (f.out.empty() || (int)f.out.size() > maxPanels || area * minAreaRatio < totalArea) return {};
        return f.out;
    };

    std::vector<Box> chosen;
    if (opt.paper == 1) {
        chosen = runPass(true, 3);
    } else if (opt.paper == 2) {
        chosen = runPass(false, 3);
    } else {
        chosen = runPass(marginWhite, 3);
        // Dark-bordered pages often still have white gutters inside (or vice versa).
        if (chosen.size() <= 1) {
            std::vector<Box> alt = runPass(!marginWhite, 2);
            if (alt.size() >= 2) chosen.swap(alt);
        }
    }
    if (chosen.empty()) return whole;
    for (auto& b : chosen) b = {b.x * k, b.y * k, b.w * k, b.h * k};
    return chosen;
}

std::vector<Stop> makeStops(const std::vector<Box>& panels, int pageW, int pageH, bool ltr,
                            const PanelOptions& opt, float zoom) {
    std::vector<Stop> out;
    // Never smaller than a page as wide as the top screen, and not enlarged into mush.
    const float least = (float)kTopW * (pageW > pageH ? 2 : 1) / pageW;
    static const float kFactors[5] = {1.8f, 2.2f, 3.0f, 4.0f, 5.0f};
    const float factor = kFactors[std::min(std::max(opt.maxZoom, 0), 4)];
    const float most = least * factor;
    const float z = std::max(1.f, zoom);
    const int pad = pageW / 100;
    auto coveredBy = [](const Box& inner, const Box& view) {
        if (inner.w <= 0 || inner.h <= 0) return true;
        int x0 = std::max(inner.x, view.x), y0 = std::max(inner.y, view.y);
        int x1 = std::min(inner.x + inner.w, view.x + view.w);
        int y1 = std::min(inner.y + inner.h, view.y + view.h);
        if (x1 <= x0 || y1 <= y0) return false;
        return (int64_t)(x1 - x0) * (y1 - y0) * 10 >= (int64_t)inner.w * inner.h * 9;
    };
    for (const Box& orig : panels) {
        // Skip a panel if the previous camera stop already shows >=90% of its actual content.
        if (!out.empty() && coveredBy(orig, out.back().area)) continue;
        Box b = orig;
        int x1 = std::min(pageW, b.x + b.w + pad), y1 = std::min(pageH, b.y + b.h + pad);
        b.x = std::max(0, b.x - pad);
        b.y = std::max(0, b.y - pad);
        b.w = x1 - b.x;
        b.h = y1 - b.y;
        float s = std::min((float)kTopW / b.w, (float)kScreenH / b.h);
        s = std::min(std::max(s, least), most) * z;
        const float seeW = kTopW / s, seeH = kScreenH / s;
        // Require a real overhang (>15% of unpadded content) before creating a second row/column,
        // so zooming never causes a tiny sliver split that jumps back to the opposite side.
        int nx = orig.w > seeW * 1.15f ? (int)ceilf((b.w - seeW) / (seeW * 0.85f)) + 1 : 1;
        int ny = orig.h > seeH * 1.15f ? (int)ceilf((b.h - seeH) / (seeH * 0.85f)) + 1 : 1;
        const bool tall = orig.h > orig.w * 1.15f;
        auto pushStop = [&](int i, int j) {
            int col = ltr ? i : nx - 1 - i;
            float x = nx == 1 ? b.x + (b.w - seeW) / 2 : b.x + (b.w - seeW) * col / (nx - 1);
            float y = ny == 1 ? b.y + (b.h - seeH) / 2 : b.y + (b.h - seeH) * j / (ny - 1);
            out.push_back({{(int)x, (int)y, (int)seeW, (int)seeH}, s});
        };
        if (tall) {
            for (int i = 0; i < nx; i++)
                for (int j = 0; j < ny; j++) pushStop(i, j);
        } else {
            for (int j = 0; j < ny; j++)
                for (int i = 0; i < nx; i++) pushStop(i, j);
        }
    }
    return out;
}
