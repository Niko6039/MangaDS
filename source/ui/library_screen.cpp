// Cover shelf: folders and books on the bottom screen, details on the top one.
#include "../core/library.h"
#include "../i18n.h"
#include "app.h"
#include "home_art.h"
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <set>

namespace {
const int kCols = 5, kCellW = 62, kCellH = 90, kLeftPad = 8, kTopPad = 5;
const int kViewY = 26, kViewH = 184, kFootY = 210;
const int kPanel = 168;  // where the slanted cover panel ends on the top screen
const Color kInk = {18, 32, 42};

static bool isNhFolderName(const std::string& name) {
    std::string low;
    low.reserve(name.size());
    for (unsigned char c : name) low += (char)tolower(c);
    return low == "nhentai";
}

class Library : public Screen {
public:
    explicit Library(App& app, bool nhentaiOnly = false)
        : Screen(app),
          nhentaiOnly_(nhentaiOnly),
          rootDir_(nhentaiOnly ? (std::string(plat::kMangaDir) + "/nHentai") : std::string(plat::kMangaDir)),
          dir_(rootDir_) {
        refresh("");
    }
    ~Library() override {
        app.worker.clearQueue();
        app.worker.trim();
    }
    int update(const Input& in) override;
    void draw(Canvas& top, Canvas& bottom) override;
    bool music() const override { return true; }

private:
    const Item* current() const { return items_.empty() ? nullptr : &items_[sel_]; }
    std::vector<std::string> chosen() const;
    void refresh(const std::string& select);
    void enter(const std::string& dir, const std::string& select, int from);
    void select(int i, bool follow);
    void open();
    void toggleMark();
    void newFolder(const std::vector<std::string>& thenMove);
    void moveTo(const std::vector<std::string>& books, const std::string& dir);
    void options();
    void pickFolder(const std::vector<std::string>& books);
    void rename();
    void confirmDelete();
    void shrink(const std::vector<std::string>& books);
    void shrinkCustom(const std::vector<std::string>& books);
    void shrinkWith(const std::vector<std::string>& books, ShrinkOptions opt);
    int touch(const Input& in);
    int maxScroll() const;
    void drawTile(Canvas& c, int i, int x, int y);
    void drawTop(Canvas& c);

    bool nhentaiOnly_ = false;
    std::string rootDir_;
    std::string dir_;
    std::vector<Item> items_;
    std::set<std::string> marks_;
    int sel_ = 0;
    float scroll_ = 0, scrollTo_ = 0, curX_ = 0, curY_ = 0, slideIn_ = 0, wipe_ = 1;
    uint64_t panelKey_ = 0, oldKey_ = 0;
    std::string panelPath_, oldPath_;
    ShrinkOptions custom_ = {480, 60};
    bool touching_ = false, dragged_ = false;
    int startX_ = 0, startY_ = 0, lastY_ = 0;
};

int Library::maxScroll() const {
    int rows = ((int)items_.size() + kCols - 1) / kCols;
    return std::max(0, rows * kCellH + kTopPad - kViewH);
}

std::vector<std::string> Library::chosen() const {
    if (!marks_.empty()) return std::vector<std::string>(marks_.begin(), marks_.end());
    const Item* it = current();
    if (!it) return {};
    if (!it->folder) return {it->path};
    std::vector<std::string> out;
    for (const Item& in : listFolder(it->path))
        if (!in.folder) out.push_back(in.path);
    return out;
}

void Library::refresh(const std::string& want) {
    app.worker.clearQueue();
    app.worker.trim();
    items_ = listFolder(dir_);
    if (!nhentaiOnly_ && dir_ == rootDir_) {
        items_.erase(std::remove_if(items_.begin(), items_.end(),
                                    [](const Item& it) { return it.folder && isNhFolderName(it.name); }),
                     items_.end());
    }
    std::set<std::string> still;
    int found = std::min(sel_, std::max(0, (int)items_.size() - 1));
    for (size_t i = 0; i < items_.size(); i++) {
        if (items_[i].path == want) found = (int)i;
        if (marks_.count(items_[i].path)) still.insert(items_[i].path);
    }
    marks_.swap(still);
    select(found, true);
}

void Library::select(int i, bool follow) {
    sel_ = i;
    if (follow) {
        int y = i / kCols * kCellH;
        if (y < scrollTo_) scrollTo_ = (float)y;
        if (y + kCellH + kTopPad > scrollTo_ + kViewH) scrollTo_ = (float)(y + kCellH + kTopPad - kViewH);
    }
    scrollTo_ = std::min(std::max(scrollTo_, 0.f), (float)maxScroll());
    const Item* it = current();
    uint64_t key = it ? it->key : 0;
    if (key != panelKey_) {
        oldKey_ = panelKey_;
        oldPath_ = panelPath_;
        panelKey_ = key;
        panelPath_ = it ? it->coverPath : "";
        wipe_ = 0;
    }
}

void Library::enter(const std::string& dir, const std::string& want, int from) {
    dir_ = dir;
    marks_.clear();
    sel_ = 0;
    scroll_ = scrollTo_ = 0;
    refresh(want);
    scroll_ = scrollTo_;
    curX_ = (float)(sel_ % kCols * kCellW);
    curY_ = (float)(sel_ / kCols * kCellH);
    slideIn_ = (float)from;
}

void Library::open() {
    const Item* it = current();
    if (!it) return;
    app.sound.play(Sfx::Open);
    if (it->folder) {
        std::string path = it->path;
        enter(path, "", 320);
    } else {
        app.worker.clearQueue();
        app.push(makeReader(app, it->path, it->key));
    }
}

void Library::toggleMark() {
    const Item* it = current();
    if (!it || it->folder) return;
    app.sound.play(Sfx::Toggle);
    if (!marks_.erase(it->path)) marks_.insert(it->path);
}

void Library::moveTo(const std::vector<std::string>& books, const std::string& dir) {
    int moved = 0;
    std::string err, out;
    for (auto& b : books) moved += moveInto(b, dir, out, err);
    marks_.clear();
    refresh("");
    if (!err.empty()) app.toast(err, App::kProblem);
    else app.toast(std::string(i18n::kLibMovedPrefix) + countText(moved, i18n::kBookOne, i18n::kBookMany));
}

void Library::newFolder(const std::vector<std::string>& thenMove) {
    std::string name, path, err;
    if (!plat::askText(i18n::kLibFolderNamePrompt, "", name)) return;
    if (!createFolder(dir_, name, path, err)) {
        app.toast(err, App::kProblem);
    } else if (!thenMove.empty()) {
        moveTo(thenMove, path);
        refresh(path);
    } else {
        refresh(path);
        app.toast(i18n::kLibFolderCreated);
    }
}

void Library::rename() {
    const Item* it = current();
    std::string name, path, err;
    if (!it || !plat::askText(i18n::kLibNewNamePrompt, it->name, name)) return;
    Item old = *it;
    if (!renameItem(old, name, path, err)) {
        app.toast(err, App::kProblem);
        return;
    }
    if (!old.folder) {
        uint64_t key = bookKey(path, old.size);
        app.progress.rekey(old.key, key);
        app.progress.save();
        Worker::rekeyCache(old.key, key);
    }
    refresh(path);
    app.toast(i18n::kLibRenamed);
}

void Library::confirmDelete() {
    std::vector<Item> targets;
    if (!marks_.empty()) {
        for (const auto& it : items_)
            if (marks_.count(it.path)) targets.push_back(it);
    } else if (const Item* it = current()) {
        targets.push_back(*it);
    }
    if (targets.empty()) return;

    std::string title = targets.size() == 1 ? targets[0].name
                                            : countText((int)targets.size(), i18n::kBookOne, i18n::kBookMany);
    std::string note = targets.size() == 1 && targets[0].folder
                           ? i18n::kLibDeleteFolderNote
                           : i18n::kLibDeleteFileNote;
    app.push(new Sheet(app, i18n::deleteQuestion(title), note,
                       {{i18n::kLibDeleteAction, [this, targets] {
                             int removed = 0;
                             std::string err;
                             for (const auto& it : targets) {
                                 if (deleteItem(it, err)) {
                                     if (it.key) Worker::dropCache(it.key);
                                     removed++;
                                 } else {
                                     break;
                                 }
                             }
                             marks_.clear();
                             refresh("");
                             if (!err.empty()) app.toast(err, App::kProblem);
                             else if (removed == 1) app.toast(i18n::kLibDeletedOne);
                             else app.toast(std::string(i18n::kLibDeletedPrefix) + countText(removed, i18n::kItemOne, i18n::kItemMany));
                         }, nullptr},
                        {i18n::kCancel, nullptr, nullptr}}));
}

void Library::pickFolder(const std::vector<std::string>& books) {
    std::vector<std::string> folders;
    std::string root = rootDir_;
    std::string nhPrefix = std::string(plat::kMangaDir) + "/nHentai";
    listAllFolders(root, 4, folders);
    std::vector<Sheet::Row> rows;
    rows.push_back({i18n::kLibNewFolderRow, [this, books] { newFolder(books); }, nullptr});
    if (dir_ != root) rows.push_back({nhentaiOnly_ ? i18n::kLibExtraRoot : i18n::kLibRoot, [this, books, root] { moveTo(books, root); }, nullptr});
    for (auto& f : folders) {
        if (f == dir_) continue;
        if (!nhentaiOnly_ && (f == nhPrefix || f.rfind(nhPrefix + "/", 0) == 0)) continue;
        rows.push_back({f.substr(root.size() + 1), [this, books, f] { moveTo(books, f); }, nullptr});
    }
    app.push(new Sheet(app, std::string(i18n::kLibMovePrefix) + countText((int)books.size(), i18n::kBookOne, i18n::kBookMany), "", rows));
}

void Library::shrink(const std::vector<std::string>& books) {
    if (books.empty()) {
        app.toast(i18n::kLibFolderEmptyToast, App::kProblem);
        return;
    }
    // Expected sizes, as far as the page counts are known from the covers.
    int pages = 0;
    bool known = true;
    uint64_t size = 0;
    for (auto& b : books) {
        uint64_t bytes = fileSize(b);
        const Cover* c = app.worker.thumb(bookKey(b, bytes), b);
        size += bytes;
        if (c && c->pages) pages += c->pages;
        else known = false;
    }
    if (!known) pages = 0;
    std::vector<Sheet::Row> rows;
    for (const ShrinkLevel& l : kLevels) {
        ShrinkOptions o;
        o.width = l.width;
        o.quality = l.quality;
        uint64_t guess = pages > 0 && l.pageKb ? (uint64_t)pages * l.pageKb * 1024 : 0;
        std::string hint = guess && guess < size ? "\xc2\xb7 " + std::to_string((guess + 524288) >> 20) + " MB" : "";
        if (guess && guess < size && guess < 2u << 20) hint = "\xc2\xb7 " + sizeText(guess);
        rows.push_back({l.name, [this, books, o] { shrinkWith(books, o); }, nullptr, nullptr, hint});
    }
    rows.push_back({i18n::kLibCustom, [this, books] { shrinkCustom(books); }, nullptr});
    app.push(new Sheet(app, i18n::kLibShrinkTitle,
                       pages > 0 ? i18n::shrinkEstimateNote(sizeText(size)) : std::string(i18n::kLibShrinkNoteFallback),
                       rows));
}

void Library::shrinkCustom(const std::vector<std::string>& books) {
    static const int widths[] = {0, 800, 640, 560, 480, 400}, qualities[] = {90, 80, 70, 60, 50, 40, 30};
    ShrinkOptions& o = custom_;
    auto step = [](int& v, const int* list, int n) {
        int i = 0;
        while (i < n && list[i] != v) i++;
        v = list[i + 1 < n ? i + 1 : 0];
    };
    app.push(new Sheet(app, i18n::kLibCustom, "",
                       {{i18n::kLibPageWidth, [&o, step] { step(o.width, widths, 6); },
                         [&o] { return o.width ? std::to_string(o.width) + " px" : std::string(i18n::kLibOriginal); }},
                        {i18n::kLibImageQuality, [&o, step] { step(o.quality, qualities, 7); }, [&o] { return std::to_string(o.quality); }},
                        {i18n::kLibColorPages, [&o] { o.gray = !o.gray; }, [&o] { return std::string(o.gray ? i18n::kLibBlackWhite : i18n::kLibKeepColor); }},
                        {i18n::kLibStart, [this, books] { shrinkWith(books, custom_); }, nullptr}}));
}

void Library::shrinkWith(const std::vector<std::string>& books, ShrinkOptions opt) {
    auto go = [this, books, opt](bool replace) {
        ShrinkOptions o = opt;
        o.replace = replace;
        app.push(makeShrink(app, books, o, [this] {
            marks_.clear();
            refresh("");
        }));
    };
    app.push(new Sheet(app, i18n::kLibKeepOriginalsTitle,
                       i18n::kLibKeepOriginalsNote,
                       {{i18n::kLibKeepBoth, [go] { go(false); }, nullptr},
                        {i18n::kLibReplaceOriginals, [go] { go(true); }, nullptr},
                        {i18n::kCancel, nullptr, nullptr}}));
}

void Library::options() {
    const Item* it = current();
    if (!it) return;
    std::vector<std::string> books = chosen();
    std::vector<Sheet::Row> rows;
    std::string title = it->name;
    if (!marks_.empty()) {
        title = countText((int)marks_.size(), i18n::kMarkedBookOne, i18n::kMarkedBookMany);
    } else {
        rows.push_back({i18n::kLibOpen, [this] { open(); }, nullptr});
        rows.push_back({i18n::kLibRename, [this] { rename(); }, nullptr});
    }
    if (!marks_.empty() || !it->folder)
        rows.push_back({i18n::kLibMoveToFolder, [this, books] { pickFolder(books); }, nullptr});
    rows.push_back({i18n::kLibShrinkTitle, [this, books] { shrink(books); }, nullptr});
    rows.push_back({i18n::kLibDeleteAction, [this] { confirmDelete(); }, nullptr});
    if (!marks_.empty()) rows.push_back({i18n::kLibClearSelection, [this] { marks_.clear(); }, nullptr});
    app.push(new Sheet(app, title, "", rows));
}

int Library::touch(const Input& in) {
    if (in.touch) {
        if (!touching_) {
            touching_ = true;
            dragged_ = false;
            startX_ = in.tx;
            startY_ = lastY_ = in.ty;
        }
        if (startY_ >= kViewY && startY_ < kFootY) {
            if (abs(in.ty - startY_) > 6) dragged_ = true;
            if (dragged_ && in.ty != lastY_) {
                scrollTo_ = std::min(std::max(scrollTo_ + lastY_ - in.ty, 0.f), (float)maxScroll());
                scroll_ = scrollTo_;
                lastY_ = in.ty;
                return kBottom;
            }
        }
        return kNothing;
    }
    if (!touching_) return kNothing;
    touching_ = false;
    if (dragged_) return kNothing;
    if (startY_ >= kFootY) {
        app.sound.play(Sfx::Open);
        if (startX_ < 107) options();
        else if (startX_ < 213) newFolder({});
        else app.push(makeSettings(app));
        return kBoth;
    }
    if (startY_ < kViewY) return kNothing;
    int col = (startX_ - kLeftPad + 3) / kCellW;
    int row = (int)(startY_ - kViewY - kTopPad + scroll_) / kCellH, i = row * kCols + col;
    if (startX_ < kLeftPad - 3 || col >= kCols || i >= (int)items_.size()) return kNothing;
    if (i == sel_) {
        open();
    } else {
        select(i, true);
        app.sound.play(Sfx::Move);
    }
    return kBoth;
}

int Library::update(const Input& in) {
    int dirty = kNothing, n = (int)items_.size(), old = sel_;
    if (in.down & kA) { open(); return kBoth; }
    if (in.down & kB) {
        app.sound.play(Sfx::Back);
        if (!marks_.empty()) {
            marks_.clear();
        } else if (dir_ != rootDir_) {
            std::string child = dir_;
            enter(parentOf(dir_), child, -320);
        } else {
            app.worker.clearQueue();
            app.pop();
        }
        return kBoth;
    }
    if (in.down & (kX | kStart)) app.sound.play(Sfx::Open);
    if (in.down & kX) { options(); return kBoth; }
    if (in.down & kY) { toggleMark(); dirty |= kBottom; }
    if (in.down & kSelect) { newFolder({}); return kBoth; }
    if (in.down & kStart) { app.push(makeSettings(app)); return kBoth; }
    if (n) {
        int to = sel_;
        if (in.repeat & kRight) to = std::min(n - 1, to + 1);
        if (in.repeat & kLeft) to = std::max(0, to - 1);
        if (in.repeat & kUp && to >= kCols) to -= kCols;
        if (in.repeat & kDown && to / kCols < (n - 1) / kCols) to = std::min(n - 1, to + kCols);
        if (in.down & kR) to = std::min(n - 1, to + kCols * 2);
        if (in.down & kL) to = std::max(0, to - kCols * 2);
        if (to != sel_) {
            select(to, true);
            app.sound.play(Sfx::Move);
        }
    }
    std::string dirBefore = dir_;
    dirty |= touch(in);
    if (sel_ != old || dir_ != dirBefore) dirty |= kBoth;

    if (app.ease(scroll_, scrollTo_)) dirty |= kBottom;
    if (app.ease(curX_, (float)(sel_ % kCols * kCellW), 0.4f)) dirty |= kBottom;
    if (app.ease(curY_, (float)(sel_ / kCols * kCellH), 0.4f)) dirty |= kBottom;
    if (app.ease(slideIn_, 0)) dirty |= kBottom;
    // The new cover wipes in once it has loaded.
    if (wipe_ < 1 && (panelPath_.empty() || app.worker.cover(panelKey_, panelPath_)))
        if (app.ease(wipe_, 1, 0.25f)) dirty |= kTop;
    return dirty;
}

// ---- Drawing
void letters(Canvas& c, const std::string& name, Rect r, const Theme& t) {
    c.fill(r, t.tone);
    size_t n = 1;
    while (n < name.size() && ((unsigned char)name[n] & 0xc0) == 0x80) n++;
    std::string first = name.substr(0, n);
    const Font& f = titleFor(first);
    c.text(f, r.x + (r.w - textWidth(f, first)) / 2, r.y + r.h / 2 - 14, first, t.dim);
}

void Library::drawTile(Canvas& c, int i, int x, int y) {
    const Theme& t = app.theme();
    const Item& it = items_[i];
    const Cover* cover = app.worker.thumb(it.key, it.coverPath);
    bool ready = cover && !cover->bad;
    if (it.folder) {
        Color paper = App::tint(it.name);
        c.fill({x, y, 28, 8}, paper);
        c.fill({x, y + 6, kThumbW, kThumbH - 6}, paper);
        Rect window = {x + 4, y + 10, kThumbW - 8, 48};
        if (ready) {
            Rect seen = {window.x, std::max(window.y, kViewY), window.w, 0};
            seen.h = std::min(window.y + window.h, kFootY) - seen.y;
            c.clip(seen);
            c.image(x, y + 8, kThumbW, kThumbH, cover->pixels.data());
            c.clip({0, kViewY, 320, kViewH});
        } else {
            c.blend(window, kInk, 50);
        }
        c.text(bodyFont, x + 4, y + 59, fitText(bodyFont, it.name, kThumbW - 6), kInk);
        return;
    }
    if (ready) c.image(x, y, kThumbW, kThumbH, cover->pixels.data());
    else letters(c, it.name, {x, y, kThumbW, kThumbH}, t);
    const Progress::Mark* m = app.progress.find(it.key);
    if (m && m->pages > 0) {
        int done = std::max(2, kThumbW * (m->page + 1) / m->pages);
        c.fill({x, y + kThumbH - 5, kThumbW, 5}, kInk);
        c.fill({x, y + kThumbH - 4, std::min(done, kThumbW), 4}, t.misprint);
    }
    if (marks_.count(it.path)) {
        c.blend({x, y, kThumbW, kThumbH}, t.accent, 90);
        c.fill({x + kThumbW - 20, y, 20, 20}, t.accent);
        for (int k = 0; k < 4; k++) c.fill({x + kThumbW - 16 + k, y + 9 + k, 2, 3}, {255, 255, 255});
        for (int k = 0; k < 7; k++) c.fill({x + kThumbW - 12 + k, y + 12 - k, 2, 3}, {255, 255, 255});
    }
}

void Library::drawTop(Canvas& c) {
    const Theme& t = app.theme();
    const Item* it = current();
    c.fill({0, 0, 400, 240}, t.bg);
    c.halftone({190, 90, 210, 150}, t.tone);

    const int x = kPanel + 18, w = 400 - x - 10;
    if (!it) {
        bool root = dir_ == rootDir_;
        Color ac = nhentaiOnly_ ? Color{186, 98, 245} : t.accent;
        const std::vector<uint16_t>& art = libraryArt565();
        if (art.size() == (size_t)kCoverW * kCoverH) {
            c.slantImage(kPanel, kCoverW, kCoverH, art.data());
        } else {
            c.slantFill(0, kPanel, t.tone);
        }
        c.slantFill(kPanel, kPanel + 5, ac);
        const char* emptyTitle = root ? (nhentaiOnly_ ? i18n::kLibEmptyExtraTitle : i18n::kLibEmptyTitle) : i18n::kLibEmptyFolderTitle;
        auto tlines = wrapText(titleFont, emptyTitle, w, 2);
        int ty = tlines.size() > 1 ? 34 : 40;
        for (const auto& line : tlines) {
            c.text(titleFont, x, ty, line, t.text);
            ty += 27;
        }
        int y = tlines.size() > 1 ? ty + 8 : 76;
        const char* msg = root ? (nhentaiOnly_ ? i18n::kLibEmptyExtraMsg : i18n::kLibEmptyRootMsg)
                               : i18n::kLibEmptySubMsg;
        for (auto& line : wrapText(bodyFont, msg, w, 5)) {
            c.text(bodyFont, x, y, line, t.dim);
            y += 19;
        }
        return;
    }

    auto panel = [&](uint64_t key, const std::string& path, int edge) {
        const Cover* cover = path.empty() ? nullptr : app.worker.cover(key, path);
        if (cover && !cover->bad) c.slantImage(edge, kCoverW, kCoverH, cover->pixels.data());
        else c.slantFill(0, edge, t.tone);
        return cover;
    };
    if (wipe_ < 1) panel(oldKey_, oldPath_, kPanel);
    int edge = (int)(kPanel * wipe_);
    const Cover* cover = wipe_ > 0 ? panel(panelKey_, panelPath_, edge) : nullptr;
    if (wipe_ > 0 && wipe_ < 1) c.slantFill(edge, edge + 5, t.accent);
    Color itemAccent = it->folder ? App::tint(it->name) : t.accent;
    c.slantFill(kPanel, kPanel + 5, itemAccent);

    int y = 12;
    const Font& f = titleFor(it->name);
    auto tlines = wrapText(f, it->name, w, 4);
    for (auto& line : tlines) {
        c.text(f, x, y, line, t.text);
        y += 23;
    }
    // Hairline separator with accent highlight
    y += 3;
    c.fill({x, y, w, 1}, t.tone);
    c.fill({x, y, 34, 2}, itemAccent);
    y += 7;

    // Fetch background metadata (pages / author / genres)
    const FolderMeta* fm = it->folder && it->books > 0 ? app.worker.folderMeta(it->path) : nullptr;
    int totalPages = it->folder ? (fm ? fm->totalPages : (cover ? cover->pages : 0))
                                : (cover ? cover->pages : 0);
    std::string author = (fm && !fm->author.empty()) ? fm->author : (cover ? cover->author : std::string());
    std::string genres = (fm && !fm->genres.empty()) ? fm->genres : (cover ? cover->genres : std::string());

    // Summary stats card (books/pages + total size)
    std::vector<std::string> statLines;
    if (it->folder) {
        if (!it->books) {
            statLines.push_back(i18n::kLibNoBooks);
        } else {
            std::string topStat = countText(it->books, i18n::kBookOne, i18n::kBookMany);
            if (it->size > 0) topStat += " \xc2\xb7 " + sizeText(it->size);
            statLines.push_back(topStat);
            if (fm && fm->totalPages > 0) {
                statLines.push_back(countText(fm->totalPages, i18n::kPageOne, i18n::kPageMany));
            } else if (!fm) {
                statLines.push_back(i18n::kLibCountingPages);
            }
        }
    } else {
        std::string info = sizeText(it->size);
        if (totalPages > 0) info = countText(totalPages, i18n::kPageOne, i18n::kPageMany) + " \xc2\xb7 " + info;
        statLines.push_back(info);
        if (cover && cover->shrunk) statLines.push_back(i18n::kLibShrunkCopy);
    }

    int cardH = (int)statLines.size() * 17 + 6;
    c.fill({x, y, w, cardH}, t.raised);
    c.fill({x, y, 3, cardH}, itemAccent);
    int cy = y + 3;
    for (size_t si = 0; si < statLines.size(); si++) {
        Color col = (si == 0) ? t.text : t.dim;
        c.text(bodyFont, x + 8, cy, fitText(bodyFont, statLines[si], w - 12), col);
        cy += 17;
    }
    y += cardH + 6;

    if (!it->folder && cover && cover->bad && !cover->pages) {
        c.text(bodyFont, x, y, i18n::kLibUnreadable, t.accent);
        return;
    }

    // Reserve space at bottom for book reading progress bar
    const int maxMetaY = it->folder ? 232 : 186;

    // Author row (up to 2 lines if space permits)
    if (!author.empty() && y + 18 <= maxMetaY) {
        std::string fullAuthor = std::string(i18n::kLibAuthorPrefix) + author;
        int maxALines = (y + 34 <= maxMetaY) ? 2 : 1;
        auto alines = wrapText(bodyFont, fullAuthor, w, maxALines);
        for (size_t ai = 0; ai < alines.size(); ai++) {
            if (ai == 0) {
                int lw = textWidth(bodyFont, i18n::kLibAuthorPrefix);
                if (lw < w && alines[0].compare(0, strlen(i18n::kLibAuthorPrefix), i18n::kLibAuthorPrefix) == 0) {
                    c.text(bodyFont, x, y, i18n::kLibAuthorPrefix, t.dim);
                    c.text(bodyFont, x + lw, y, alines[0].substr(strlen(i18n::kLibAuthorPrefix)), t.text);
                } else {
                    c.text(bodyFont, x, y, alines[0], t.text);
                }
            } else {
                c.text(bodyFont, x, y, alines[ai], t.text);
            }
            y += 16;
        }
        y += 4;
    }

    // Genre pill tags (up to 2 clean rows within maxMetaY)
    if (!genres.empty() && y + 18 <= maxMetaY) {
        std::vector<std::string> tags;
        size_t pos = 0;
        while (pos < genres.size()) {
            size_t sep = genres.find_first_of(",;", pos);
            std::string tok = sep == std::string::npos ? genres.substr(pos) : genres.substr(pos, sep - pos);
            while (!tok.empty() && (unsigned char)tok.front() <= ' ') tok.erase(tok.begin());
            while (!tok.empty() && (unsigned char)tok.back() <= ' ') tok.pop_back();
            if (!tok.empty()) tags.push_back(tok);
            if (sep == std::string::npos) break;
            pos = sep + 1;
        }
        int gx = x, gy = y, rowsUsed = 1;
        for (size_t ti = 0; ti < tags.size(); ti++) {
            std::string label = fitText(bodyFont, tags[ti], w - 12);
            int pw = textWidth(bodyFont, label) + 10;
            if (gx > x && gx + pw > x + w) {
                if (rowsUsed >= 2 || gy + 39 > maxMetaY) {
                    std::string more = "+" + std::to_string(tags.size() - ti);
                    int mw = textWidth(bodyFont, more) + 10;
                    if (gx + mw <= x + w) {
                        c.fill({gx, gy, mw, 18}, t.tone);
                        c.text(bodyFont, gx + 5, gy, more, itemAccent);
                    }
                    break;
                }
                gx = x;
                gy += 21;
                rowsUsed++;
            }
            c.fill({gx, gy, pw, 18}, t.tone);
            c.fill({gx, gy, 2, 18}, itemAccent);
            c.text(bodyFont, gx + 6, gy, label, t.text);
            gx += pw + 4;
        }
    }

    if (it->folder) return;

    const Progress::Mark* m = app.progress.find(it->key);
    if (m && m->pages > 0) {
        bool done = m->page + 1 >= m->pages;
        c.text(bodyFont, x - 8, 192, done ? std::string(i18n::kLibCompleted) : i18n::pageOf(m->page + 1, m->pages), t.text);
        drawDots(c, x - 4, 222, 20, m->page + 1, m->pages, t.accent, t.dim);
    } else {
        c.text(bodyFont, x - 8, 212, i18n::kLibNotStarted, t.dim);
    }
}

void Library::draw(Canvas& top, Canvas& c) {
    const Theme& t = app.theme();
    drawTop(top);

    c.fill({0, 0, 320, 240}, t.bg);
    c.clip({0, kViewY, 320, kViewH});
    int ox = kLeftPad + (int)slideIn_, oy = kViewY + kTopPad - (int)scroll_;
    if (!items_.empty()) {
        int x = ox + (int)curX_ - 4, y = oy + (int)curY_ - 4;
        c.fill({x + 3, y + 3, kThumbW + 8, kThumbH + 8}, t.misprint);
        c.fill({x, y, kThumbW + 8, kThumbH + 8}, t.accent);
    }
    // Last to first, so the top left covers are requested last and load first.
    for (int i = (int)items_.size() - 1; i >= 0; i--) {
        int y = oy + i / kCols * kCellH;
        if (y > kFootY || y + kThumbH < kViewY) continue;
        drawTile(c, i, ox + i % kCols * kCellW, y);
    }
    c.unclip();
    if (maxScroll() > 0) {
        int h = kViewH * kViewH / (maxScroll() + kViewH);
        c.fill({317, kViewY + (int)((kViewH - h) * scroll_ / maxScroll()), 2, h}, t.dim);
    }

    // Header: where you are, or the latest message.
    c.fill({0, 0, 320, 24}, t.raised);
    if (!app.toastText().empty()) {
        if (app.toastIsProblem()) c.fill({0, 0, 320, 24}, t.accent);
        c.text(bodyFont, 10, 2, fitText(bodyFont, app.toastText(), 300),
               app.toastIsProblem() ? Color{255, 255, 255} : t.accent);
    } else {
        bool root = dir_ == rootDir_;
        std::string right = marks_.empty() ? "" : std::to_string(marks_.size()) + (marks_.size() == 1 ? i18n::kLibMarkedOne : i18n::kLibMarkedMany);
        if (right.empty()) right = std::to_string(items_.size());
        int rw = textWidth(bodyFont, right), x = 10;
        if (!root) {
            c.fill({0, 0, 6, 24}, App::tint(baseName(dir_)));
            c.text(bodyFont, x, 2, "B", nhentaiOnly_ ? Color{186, 98, 245} : t.accent);
            x += 16;
        } else if (nhentaiOnly_) {
            c.fill({0, 0, 6, 24}, {186, 98, 245});
            x = 12;
        }
        std::string title = root ? (nhentaiOnly_ ? i18n::kLibExtraTitle : i18n::kLibTitle) : baseName(dir_);
        c.text(bodyFont, x, 2, fitText(bodyFont, title, 290 - rw - x), t.text);
        c.text(bodyFont, 310 - rw, 2, right, marks_.empty() ? t.dim : t.accent);
    }

    // Footer buttons, divided by the same slant as the cover panel.
    c.fill({0, kFootY, 320, 30}, t.raised);
    static const char* const keys[3] = {"X", "SELECT", "START"};
    static const char* const names[3] = {i18n::kOptions, i18n::kLibFootNewFolder, i18n::kLibFootSettings};
    for (int i = 0; i < 3; i++) {
        int x = i * 320 / 3;
        int kw = textWidth(bodyFont, keys[i]), w = kw + 6 + textWidth(bodyFont, names[i]);
        c.text(bodyFont, x + (107 - w) / 2, kFootY + 5, keys[i], t.accent);
        c.text(bodyFont, x + (107 - w) / 2 + kw + 6, kFootY + 5, names[i], t.text);
        if (i)
            for (int k = 0; k < 30; k++) c.fill({x + 1 - k / 10, kFootY + k, 2, 1}, t.bg);
    }
}
}  // namespace

Screen* makeLibrary(App& app, bool nhentaiOnly) { return new Library(app, nhentaiOnly); }

Screen* makeSettings(App& app) {
    auto toggle = [&app](bool Settings::*field) {
        return [&app, field] {
            app.settings.*field = !(app.settings.*field);
            app.settings.save();
        };
    };
    auto show = [&app](bool Settings::*field, const char* on, const char* off) {
        return [&app, field, on, off] { return std::string(app.settings.*field ? on : off); };
    };
    auto nextMode = [&app] {
        app.settings.mode = (app.settings.mode + 1) % 3;
        app.settings.save();
    };
    auto mode = [&app]() -> std::string {
        const char* name = app.performance() ? i18n::kSetModePerf : i18n::kSetModeStd;
        return app.settings.mode ? name : std::string(i18n::kSetAutoPrefix) + name;
    };
    auto wide = [&app]() -> std::string {
        if (!plat::console().wide) return i18n::kSetNotOn2DS;
        if (app.performance()) return i18n::kSetStdOnly;
        return app.settings.wide ? "800 px" : "400 px";
    };
    auto toggleWide = [&app] {
        if (!plat::console().wide || app.performance()) return;
        app.settings.wide = !app.settings.wide;
        app.settings.save();
    };
    auto nextSeason = [&app] {
        app.settings.storeSeason = (app.settings.storeSeason + 1) % 5;
        app.settings.save();
    };
    auto seasonText = [&app]() -> std::string {
        int v = app.settings.storeSeason;
        if (v == 0) return std::string(i18n::kAuto) + " (" + seasonName(activeSeason(0)) + ")";
        return seasonName(v - 1);
    };
    return new Sheet(app, i18n::kSettings, std::string(i18n::kConsolePrefix) + plat::console().name,
                     {{i18n::kSetTheme, toggle(&Settings::light), show(&Settings::light, i18n::kSetThemeLight, i18n::kSetThemeDark)},
                      {i18n::kSetAnimations, toggle(&Settings::animate), show(&Settings::animate, i18n::kOn, i18n::kOff)},
                      {i18n::kSetNextPage, toggle(&Settings::leftToRight), show(&Settings::leftToRight, i18n::kSetRight, i18n::kSetLeftManga)},
                      {i18n::kSetMusic, nullptr, nullptr, &app.settings.music},
                      {i18n::kSetSounds, nullptr, nullptr, &app.settings.sounds},
                      {i18n::kSetMode, nextMode, mode},
                      {i18n::kSetTopScreen, toggleWide, wide},
                      {i18n::kSetStoreSeason, nextSeason, seasonText},
                      {i18n::kSetPanels, [&app] { app.push(makePanelSettings(app)); }, nullptr, nullptr, "\xc2\xbb"},
                      {i18n::kSetExitApp, [&app] { app.quit = true; }, nullptr}});
}

Screen* makePanelSettings(App& app) {
    auto toggle = [&app](bool Settings::*field) {
        return [&app, field] {
            app.settings.*field = !(app.settings.*field);
            app.settings.save();
        };
    };
    auto show = [&app](bool Settings::*field, const char* on, const char* off) {
        return [&app, field, on, off] { return std::string(app.settings.*field ? on : off); };
    };
    auto cycleN = [&app](int Settings::*field, int n) {
        return [&app, field, n] {
            app.settings.*field = (app.settings.*field + 1) % n;
            app.settings.save();
        };
    };
    auto label3 = [&app](int Settings::*field, const char* a, const char* b, const char* c) {
        return [&app, field, a, b, c]() -> std::string {
            int v = app.settings.*field;
            return v == 0 ? a : v == 1 ? b : c;
        };
    };
    auto label4 = [&app](int Settings::*field, const char* a, const char* b, const char* c, const char* d) {
        return [&app, field, a, b, c, d]() -> std::string {
            int v = app.settings.*field;
            return v == 0 ? a : v == 1 ? b : v == 2 ? c : d;
        };
    };
    auto label5 = [&app](int Settings::*field, const char* a, const char* b, const char* c, const char* d,
                         const char* e) {
        return [&app, field, a, b, c, d, e]() -> std::string {
            int v = app.settings.*field;
            return v == 0 ? a : v == 1 ? b : v == 2 ? c : v == 3 ? d : e;
        };
    };
    auto panelResText = [&app]() -> std::string {
        const bool perf = app.performance();
        const int r = app.settings.panelRes;
        if (r == 0) return perf ? i18n::kPanelResStd640 : i18n::kPanelResStd800;
        if (r == 1) return perf ? i18n::kPanelResHigh960 : i18n::kPanelResHigh1200;
        return perf ? i18n::kPanelResUltra1200 : i18n::kPanelResUltra1600;
    };
    return new Sheet(app, i18n::kSetPanels, i18n::kPanelSetNote,
                     {{i18n::kPanelDrag, toggle(&Settings::panelFrame), show(&Settings::panelFrame, i18n::kPanelDragFrame, i18n::kPanelDragPage)},
                      {i18n::kPanelSens, cycleN(&Settings::panelSens, 3), label3(&Settings::panelSens, i18n::kPanelSensStrict, i18n::kPanelSensMed, i18n::kPanelSensLoose)},
                      {i18n::kPanelBleed, cycleN(&Settings::panelBleed, 4), label4(&Settings::panelBleed, i18n::kOff, i18n::kPanelBleedLight, i18n::kPanelBleedMed, i18n::kPanelBleedStrong)},
                      {i18n::kPanelPaper, cycleN(&Settings::panelPaper, 3), label3(&Settings::panelPaper, i18n::kAuto, i18n::kPanelPaperWhite, i18n::kPanelPaperBlack)},
                      {i18n::kPanelGap, cycleN(&Settings::panelGap, 3), label3(&Settings::panelGap, i18n::kPanelGapNarrow, i18n::kPanelGapNormal, i18n::kPanelGapWide)},
                      {i18n::kPanelZoomStops, toggle(&Settings::panelZoomStops), show(&Settings::panelZoomStops, i18n::kPanelZoomStopsAuto, i18n::kPanelZoomStopsSingle)},
                      {i18n::kPanelMaxZoom, cycleN(&Settings::panelZoom, 5), label5(&Settings::panelZoom, i18n::kPanelZoomLow, i18n::kPanelZoomNorm, i18n::kPanelZoomHigh, i18n::kPanelZoomExtra, i18n::kPanelZoomMax)},
                      {i18n::kPanelRes, cycleN(&Settings::panelRes, 3), panelResText},
                      {i18n::kPanelOutlines, toggle(&Settings::panelOverlay), show(&Settings::panelOverlay, i18n::kOn, i18n::kOff)}});
}
