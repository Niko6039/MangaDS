// Startup screen with two spaces toggled by L/R (bar hidden; first entry to Extra asks PIN):
// - Page 0 (default): Store + Libreria (regular manga)
// - Page 1 (Extra):   Store Extra + Libreria Extra (dedicated nHentai space)
#include "app.h"
#include "home_art.h"
#include "store_proto.h"
#include "../i18n.h"
#include <algorithm>
#include <functional>

namespace {
const int kPanel = 168;
const Color kInk = {18, 32, 42};
const Color kXAccent = {186, 98, 245};
const Color kXLib = {132, 92, 224};
const Color kErrRed = {236, 78, 96};

// Simple consumer-level PIN (plain check, no SHA-256).
static constexpr int kPinLen = 6;

const std::string& extraPinValue() {
    static const std::string pin = []() -> std::string {
        std::string v = store_proto::defaultExtraPin();
        if ((int)v.size() == kPinLen) {
            bool allDigits = true;
            for (unsigned char ch : v) {
                if (ch < '0' || ch > '9') {
                    allDigits = false;
                    break;
                }
            }
            if (allDigits) return v;
        }
        return "277353";
    }();
    return pin;
}

class PinGate : public Screen {
public:
    PinGate(App& app, std::function<void()> onUnlock)
        : Screen(app), onUnlock_(std::move(onUnlock)) {}
    int update(const Input& in) override;
    void draw(Canvas& top, Canvas& bottom) override;
    bool music() const override { return true; }

private:
    static int keyAt(int x, int y);
    int activate(int idx);
    void pressDigit(char d);
    void backspace();

    std::function<void()> onUnlock_;
    std::string entered_;
    int sel_ = 4;      // start on '5' (center of keypad)
    int pressed_ = -1; // active touch key index 0..11
    int errTimer_ = 0; // frames left for shake + red error state
};

int PinGate::keyAt(int x, int y) {
    const int x0 = 20, y0 = 40, kw = 88, kh = 36, gx = 8, gy = 6;
    if (x < x0 || y < y0) return -1;
    int col = (x - x0) / (kw + gx);
    int row = (y - y0) / (kh + gy);
    if (col < 0 || col >= 3 || row < 0 || row >= 4) return -1;
    if ((x - x0) % (kw + gx) >= kw || (y - y0) % (kh + gy) >= kh) return -1;
    return row * 3 + col;
}

void PinGate::backspace() {
    if (entered_.empty()) return;
    entered_.pop_back();
    errTimer_ = 0;
    app.sound.play(Sfx::Toggle);
}

void PinGate::pressDigit(char d) {
    if ((int)entered_.size() >= kPinLen) return;
    errTimer_ = 0;
    entered_.push_back(d);
    if ((int)entered_.size() == kPinLen) {
        if (entered_ == extraPinValue()) {
            app.sound.play(Sfx::Open);
            auto fn = onUnlock_;
            app.pop();
            if (fn) fn();
            return;
        }
        entered_.clear();
        errTimer_ = 28;
        app.sound.play(Sfx::Back);
        return;
    }
    app.sound.play(Sfx::Move);
}

static const char kPinDigits[12] = {'7', '8', '9', '4', '5', '6', '1', '2', '3', 0, '0', 0};
static const char* const kPinLabels[12] = {"7", "8", "9", "4", "5", "6", "1", "2", "3", i18n::kPinKeyDel, "0", i18n::kPinKeyExit};

int PinGate::activate(int idx) {
    if (idx == 9) {
        backspace();
        return kBoth;
    }
    if (idx == 11) {
        app.sound.play(Sfx::Back);
        app.pop();
        return kBoth;
    }
    if (idx >= 0 && idx < 12 && kPinDigits[idx]) {
        pressDigit(kPinDigits[idx]);
        return kBoth;
    }
    return kNothing;
}

int PinGate::update(const Input& in) {
    int dirty = kNothing;
    if (errTimer_ > 0) {
        errTimer_--;
        dirty |= kBoth;
    }
    if (in.down & (kB | kSelect)) {
        app.sound.play(Sfx::Back);
        app.pop();
        return kBoth;
    }
    if (in.down & (kY | kX)) {
        backspace();
        return kBoth;
    }
    if (in.down & kA) {
        return activate(sel_) | dirty;
    }

    int old = sel_;
    int row = sel_ / 3, col = sel_ % 3;
    if (in.repeat & kLeft) col = (col + 2) % 3;
    if (in.repeat & kRight) col = (col + 1) % 3;
    if (in.repeat & kUp) row = (row + 3) % 4;
    if (in.repeat & kDown) row = (row + 1) % 4;
    sel_ = row * 3 + col;
    if (sel_ != old) {
        app.sound.play(Sfx::Move);
        dirty |= kBottom;
    }

    if (in.touch) {
        int hit = keyAt(in.tx, in.ty);
        if (hit >= 0) {
            if (pressed_ != hit) {
                pressed_ = hit;
                sel_ = hit;
                dirty |= kBottom;
            }
        } else if (in.ty >= 210) {
            if (in.tx >= 107 && in.tx < 213) pressed_ = 9;
            else if (in.tx >= 213) pressed_ = 11;
            else pressed_ = sel_;
            dirty |= kBottom;
        }
    } else if (pressed_ != -1) {
        int hit = pressed_;
        pressed_ = -1;
        return activate(hit) | dirty;
    }
    return dirty;
}

void PinGate::draw(Canvas& top, Canvas& c) {
    const Theme& t = app.theme();
    const bool wrong = errTimer_ > 0;
    const Color ac = wrong ? kErrRed : kXAccent;
    static const int kShake[6] = {-6, 6, -4, 4, -2, 2};
    int shake = wrong ? kShake[(errTimer_ / 2) % 6] : 0;

    // ---- Top display (400x240): slanted lock emblem + 6-slot code indicator
    top.fill({0, 0, 400, 240}, t.bg);
    top.halftone({200, 80, 200, 160}, t.tone);

    const int lockPanel = 144;
    top.slantFill(0, lockPanel, wrong ? Color{150, 42, 60} : Color{76, 48, 128});
    top.slantFill(lockPanel, lockPanel + 5, ac);

    // Subtle geometric padlock drawn on the slanted left panel
    const int lx = 44, ly = 104;
    top.fill({lx + 10, ly - 30, 32, 8}, {255, 255, 255});
    top.fill({lx + 6, ly - 24, 8, 26}, {255, 255, 255});
    top.fill({lx + 38, ly - 24, 8, 26}, {255, 255, 255});
    top.fill({lx + 14, ly - 22, 24, 24}, wrong ? Color{150, 42, 60} : Color{76, 48, 128});
    top.fill({lx, ly, 52, 42}, {255, 255, 255});
    top.fill({lx + 21, ly + 12, 10, 10}, wrong ? Color{150, 42, 60} : Color{76, 48, 128});
    top.fill({lx + 23, ly + 20, 6, 12}, wrong ? Color{150, 42, 60} : Color{76, 48, 128});
    top.text(bodyFont, 30, 162, wrong ? i18n::kPinRetry : i18n::kPinLocked, {245, 236, 255});

    const int rx = lockPanel + 24;
    top.text(titleFont, rx, 24, i18n::kPinTitle, t.text);
    top.fill({rx, 54, 48, 3}, ac);
    top.text(bodyFont, rx, 66, i18n::kPinSubtitle, t.dim);

    // 6 PIN slots with horizontal shake on wrong entry
    const int slotW = 28, slotH = 34, slotGap = 6, sy = 104;
    for (int i = 0; i < kPinLen; i++) {
        int sx = rx + shake + i * (slotW + slotGap);
        bool filled = i < (int)entered_.size();
        bool active = !wrong && i == (int)entered_.size();
        Color border = wrong ? kErrRed : (filled || active ? kXAccent : Color{74, 62, 102});
        top.fill({sx + 2, sy + 2, slotW, slotH}, wrong ? Color{72, 24, 34} : Color{28, 22, 42});
        top.fill({sx, sy, slotW, slotH}, border);
        top.fill({sx + 2, sy + 2, slotW - 4, slotH - 4}, t.raised);
        if (filled) {
            top.dot(sx + slotW / 2, sy + slotH / 2, 6, kXAccent);
            top.dot(sx + slotW / 2, sy + slotH / 2, 3, {255, 255, 255});
        } else if (active) {
            top.fill({sx + 8, sy + slotH - 7, slotW - 16, 2}, kXAccent);
        } else if (wrong) {
            top.fill({sx + 8, sy + slotH / 2 - 1, slotW - 16, 3}, kErrRed);
        }
    }

    if (wrong) {
        top.text(bodyFont, rx, 152, i18n::kPinWrong, kErrRed);
    } else {
        top.text(bodyFont, rx, 152, std::to_string(entered_.size()) + i18n::kPinDigitsSuffix, t.dim);
    }
    top.text(bodyFont, rx, 206, i18n::kPinHint, t.dim);

    // ---- Bottom display (320x240): header dot strip + custom 3x4 keypad
    c.fill({0, 0, 320, 240}, t.bg);
    c.halftone({0, 146, 90, 64}, t.tone);
    c.halftone({230, 146, 90, 64}, t.tone);

    c.fill({0, 0, 320, 32}, t.raised);
    c.fill({0, 30, 320, 2}, ac);
    c.text(bodyFont, 14, 6, i18n::kPinHeader, t.text);
    for (int i = 0; i < kPinLen; i++) {
        int dx = 186 + i * 20;
        bool filled = i < (int)entered_.size();
        Color dotCol = wrong ? kErrRed : (filled ? kXAccent : Color{74, 62, 102});
        c.dot(dx + shake / 2, 16, filled ? 5 : 3, dotCol);
    }

    const int x0 = 20, y0 = 40, kw = 88, kh = 36, gx = 8, gy = 6;
    for (int i = 0; i < 12; i++) {
        int row = i / 3, col = i % 3;
        int kx = x0 + col * (kw + gx), ky = y0 + row * (kh + gy);
        bool on = sel_ == i;
        bool down = pressed_ == i;
        bool isBack = i == 9;
        bool isExit = i == 11;
        Color keyAc = isExit ? kErrRed : (isBack ? Color{118, 92, 232} : kXAccent);

        if (on) c.fill({kx + 3, ky + 3, kw, kh}, isExit ? Color{96, 28, 42} : Color{70, 42, 110});
        Color bg = down ? keyAc : (on ? keyAc : t.raised);
        c.fill({kx, ky, kw, kh}, bg);
        if (!on && !down) c.fill({kx, ky + kh - 3, kw, 3}, isExit ? Color{112, 42, 56} : (isBack ? Color{68, 56, 108} : Color{56, 48, 76}));

        if (isBack || isExit) {
            int tw = textWidth(bodyFont, kPinLabels[i]);
            Color ink = (on || down) ? Color{255, 255, 255} : (isExit ? kErrRed : t.dim);
            c.text(bodyFont, kx + (kw - tw) / 2, ky + 8, kPinLabels[i], ink);
        } else {
            int tw = textWidth(titleFont, kPinLabels[i]);
            Color ink = (on || down) ? Color{255, 255, 255} : t.text;
            c.text(titleFont, kx + (kw - tw) / 2, ky + 4, kPinLabels[i], ink);
        }
    }

    c.fill({0, 210, 320, 30}, t.raised);
    static const char* const fKeys[3] = {"A", "Y", "B"};
    static const char* const fNames[3] = {i18n::kPinFootOk, i18n::kPinFootDel, i18n::kCancel};
    for (int i = 0; i < 3; i++) {
        int fx = i * 320 / 3;
        int kw2 = textWidth(bodyFont, fKeys[i]), wtot = kw2 + 6 + textWidth(bodyFont, fNames[i]);
        c.text(bodyFont, fx + (107 - wtot) / 2, 215, fKeys[i], i == 2 ? kErrRed : ac);
        c.text(bodyFont, fx + (107 - wtot) / 2 + kw2 + 6, 215, fNames[i], t.text);
        if (i)
            for (int k = 0; k < 30; k++) c.fill({fx + 1 - k / 10, 210 + k, 2, 1}, t.bg);
    }
}

class Home : public Screen {
public:
    explicit Home(App& app) : Screen(app) {}
    int update(const Input& in) override;
    void draw(Canvas& top, Canvas& bottom) override;
    bool music() const override { return true; }

private:
    void openCard(int idx);
    void setPage(int p);
    int hitAt(int x, int y) const;

    int page_ = 0;     // 0 = Manga, 1 = X (nHentai)
    int sel_ = 0;      // 0 = Store / Store Extra, 1 = Libreria / Libreria Extra
    int oldPage_ = 0;
    int oldSel_ = 0;
    bool extraUnlocked_ = false;
    float wipe_ = 1.f;
    int pressed_ = -1; // 0,1 = cards, 2 = tab Manga, 3 = tab X, 4 = Settings, 5 = Exit
};

int Home::hitAt(int x, int y) const {
    if (y < 28) {
        if (x < 160) return 2;
        return 3;
    }
    if (y >= 28 && y < 184) {
        if (x >= 12 && x < 154) return 0;
        if (x >= 166 && x < 308) return 1;
    }
    if (y >= 210) {
        if (x < 160) return 4;
        return 5;
    }
    return -1;
}

bool checkPwTxtExtraUnlock(const std::string& expectedPin) {
    store_proto::PwTxtOverride ov = store_proto::loadPwTxtOverride();
    if (ov.hasExtraPin) return ov.extraPin == expectedPin;
    if (ov.hasPassword && ov.password == expectedPin) return true;
    return false;
}

void Home::setPage(int p) {
    if (p == page_) return;
    if (p == 1 && !extraUnlocked_) {
        if (checkPwTxtExtraUnlock(extraPinValue())) {
            extraUnlocked_ = true;
        } else {
            app.sound.play(Sfx::Open);
            app.push(new PinGate(app, [this] {
                extraUnlocked_ = true;
                oldPage_ = page_;
                oldSel_ = sel_;
                page_ = 1;
                wipe_ = 0.f;
                app.sound.play(Sfx::Toggle);
            }));
            return;
        }
    }
    oldPage_ = page_;
    oldSel_ = sel_;
    page_ = p;
    wipe_ = 0.f;
    app.sound.play(Sfx::Toggle);
}

void Home::openCard(int idx) {
    if (idx == 0) {
        app.sound.play(Sfx::Open);
        app.push(makeStore(app, page_ == 1));
    } else if (idx == 1) {
        app.sound.play(Sfx::Open);
        app.push(makeLibrary(app, page_ == 1));
    } else if (idx == 2) {
        setPage(0);
    } else if (idx == 3) {
        setPage(1);
    } else if (idx == 4) {
        app.sound.play(Sfx::Open);
        app.push(makeSettings(app));
    } else if (idx == 5) {
        app.sound.play(Sfx::Back);
        app.quit = true;
    }
}

int Home::update(const Input& in) {
    int dirty = kNothing;
    int oldP = page_, oldS = sel_;

    if (in.down & kA) {
        openCard(sel_);
        return kBoth;
    }
    if (in.down & kStart) {
        openCard(4);
        return kBoth;
    }
    if (in.down & kSelect) {
        openCard(5);
        return kBoth;
    }
    if (in.down & (kL | kR)) {
        setPage(page_ ^ 1);
        return kBoth;
    }
    if (in.repeat & (kLeft | kRight)) {
        sel_ ^= 1;
    }

    if (in.touch) {
        int hit = hitAt(in.tx, in.ty);
        if (hit >= 0) {
            pressed_ = hit;
            if (hit < 2) sel_ = hit;
        }
    } else if (pressed_ != -1) {
        int hit = pressed_;
        pressed_ = -1;
        openCard(hit);
        return kBoth;
    }

    if (sel_ != oldS || page_ != oldP) {
        oldPage_ = oldP;
        oldSel_ = oldS;
        wipe_ = 0.f;
        if (page_ == oldP) app.sound.play(Sfx::Move);
        dirty |= kBoth;
    }
    if (app.ease(wipe_, 1.f, 0.25f)) dirty |= kTop;
    return dirty;
}

void Home::draw(Canvas& top, Canvas& c) {
    const Theme& t = app.theme();
    const bool isX = page_ == 1;
    const int season = activeSeason(app.settings.storeSeason);
    const Color seasonal = seasonAccent(season);
    const Color pageAccent = isX ? kXAccent : seasonal;

    // ---- Top display (400x240)
    top.fill({0, 0, 400, 240}, t.bg);
    top.halftone({190, 90, 210, 150}, t.tone);
    if (!isX) drawSeasonDecor(top, season, kPanel + 6, 400);

    auto drawBadge = [&](int p, int s, int edge) {
        const std::vector<uint16_t>& art =
            s == 1 ? libraryArt565() : (p == 0 ? seasonArt565(season) : nhentaiArt565());
        if (art.size() == (size_t)kCoverW * kCoverH) {
            top.slantImage(edge, kCoverW, kCoverH, art.data());
            return;
        }
        Color bg = p == 0 ? (s == 0 ? seasonal : t.misprint) : (s == 0 ? kXAccent : kXLib);
        top.slantFill(0, edge, bg);
        top.clip({0, 0, std::max(0, edge), 240});
        const char* big = p == 0 ? (s == 0 ? "STORE" : "SD") : (s == 0 ? "EXTRA" : "E\xc2\xb7SD");
        const char* sub = p == 0 ? (s == 0 ? seasonName(season) : "CBZ") : (s == 0 ? "nHentai" : "Extra");
        top.text(titleFont, 24, 78, big, {255, 255, 255});
        top.fill({24, 108, 72, 3}, {255, 255, 255});
        top.text(bodyFont, 24, 118, sub, {255, 255, 255});
        top.unclip();
    };
    if (wipe_ < 1.f) drawBadge(oldPage_, oldSel_, kPanel);
    int edge = (int)(kPanel * wipe_);
    if (wipe_ > 0.f) drawBadge(page_, sel_, edge);
    if (wipe_ > 0.f && wipe_ < 1.f) top.slantFill(edge, edge + 5, t.text);
    top.slantFill(kPanel, kPanel + 5, t.text);

    const int x = kPanel + 20, w = 400 - x - 12;
    top.text(titleFont, x, 22, isX ? "Manga Extra" : "MangaDS", t.text);
    top.fill({x, 52, 48, 3}, pageAccent);

    const char* heading = isX ? (sel_ == 0 ? i18n::kHomeHeadExtraStore : i18n::kHomeHeadExtraLib)
                              : (sel_ == 0 ? i18n::kHomeHeadStore : i18n::kHomeHeadLib);
    const char* desc = isX
                           ? (sel_ == 0 ? i18n::kHomeDescExtraStore : i18n::kHomeDescExtraLib)
                           : (sel_ == 0 ? i18n::kHomeDescStore : i18n::kHomeDescLib);
    Color hColor = isX ? (sel_ == 0 ? kXAccent : kXLib) : (sel_ == 0 ? seasonal : t.misprint);
    top.text(bodyFont, x, 68, heading, hColor);
    int y = 92;
    for (const auto& line : wrapText(bodyFont, desc, w, 5)) {
        top.text(bodyFont, x, y, line, t.dim);
        y += 18;
    }
    top.text(bodyFont, x, 192,
             isX ? std::string(i18n::kHomeSwitchSpace)
                 : (std::string(i18n::kSeasonPrefix) + seasonName(season)),
             pageAccent);
    top.text(bodyFont, x, 212, std::string(i18n::kConsolePrefix) + plat::console().name, t.dim);

    // ---- Bottom display (320x240)
    c.fill({0, 0, 320, 240}, t.bg);

    // Hidden L / R top strip: switching still works via L/R buttons or tapping y < 28.
    // Pure 2-card layout centered vertically across 0..210.
    auto drawCard = [&](int idx, int cx, int cy, int cw, int ch, const char* title,
                        const char* sub1, const char* sub2, Color stripe) {
        bool on = sel_ == idx;
        if (on) {
            c.fill({cx + 4, cy + 4, cw, ch}, isX ? Color{70, 42, 110} : t.misprint);
            c.fill({cx - 2, cy - 2, cw + 4, ch + 4}, stripe);
        }
        c.fill({cx, cy, cw, ch}, t.raised);
        c.fill({cx, cy, cw, 10}, stripe);
        c.halftone({cx + cw - 48, cy + ch - 48, 48, 48}, t.tone);

        const Font& f = titleFor(title);
        auto tlines = wrapText(f, title, cw - 20, 2);
        if (tlines.size() > 1) {
            int ty = cy + 18;
            for (const auto& line : tlines) {
                c.text(f, cx + 10, ty, line, t.text);
                ty += 26;
            }
            c.text(bodyFont, cx + 10, cy + 78, sub1, t.dim);
            c.text(bodyFont, cx + 10, cy + 96, sub2, t.dim);
        } else {
            c.text(f, cx + 10, cy + 26, title, t.text);
            c.text(bodyFont, cx + 10, cy + 62, sub1, t.dim);
            c.text(bodyFont, cx + 10, cy + 80, sub2, t.dim);
        }

        const char* cta = on ? i18n::kHomePressA : i18n::kHomeTap;
        c.fill({cx + 10, cy + ch - 32, cw - 20, 22}, on ? stripe : t.tone);
        int tw = textWidth(bodyFont, cta);
        c.text(bodyFont, cx + (cw - tw) / 2, cy + ch - 29, cta,
               on ? Color{255, 255, 255} : kInk);
    };

    if (!isX) {
        drawCard(0, 12, 28, 142, 154, i18n::kHomeCardStoreTitle, "MW \xc2\xb7 MDex", seasonName(season), seasonal);
        drawCard(1, 166, 28, 142, 154, i18n::kHomeCardLibTitle, i18n::kHomeCardLibSub1, i18n::kHomeCardLibSub2, t.misprint);
    } else {
        drawCard(0, 12, 28, 142, 154, i18n::kHomeCardExtraStoreTitle, i18n::kHomeCardExtraStoreSub1, i18n::kHomeCardExtraStoreSub2, kXAccent);
        drawCard(1, 166, 28, 142, 154, i18n::kHomeCardExtraLibTitle, i18n::kHomeCardExtraLibSub1, "/manga/nHentai", kXLib);
    }

    c.fill({0, 210, 320, 30}, t.raised);
    auto footBtn = [&](int i, const char* key, const char* label) {
        int fx = i * 160;
        int kw = textWidth(bodyFont, key), wtot = kw + 6 + textWidth(bodyFont, label);
        c.text(bodyFont, fx + (160 - wtot) / 2, 215, key, pageAccent);
        c.text(bodyFont, fx + (160 - wtot) / 2 + kw + 6, 215, label, t.text);
        if (i)
            for (int k = 0; k < 30; k++) c.fill({fx + 1 - k / 10, 210 + k, 2, 1}, t.bg);
    };
    footBtn(0, "START", i18n::kSettings);
    footBtn(1, "SELECT", i18n::kExit);
}

}  // namespace

Screen* makeHome(App& app) { return new Home(app); }
