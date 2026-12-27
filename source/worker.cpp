#include "worker.h"
#include "core/cbz.h"
#include "core/image.h"
#include "core/library.h"
#include "platform.h"
#include <algorithm>
#include <cstdio>
#include <cstring>

static const uint32_t kMagic = 0x3243444d;  // "MDC2"
struct Header {
    uint32_t magic;
    uint16_t pages, shrunk;
    char author[96];
    char genres[160];
};

static std::string cacheFile(uint64_t key) {
    char n[40];
    snprintf(n, sizeof n, "/covers/%08x%08x", (unsigned)(key >> 32), (unsigned)key);
    return std::string(plat::kDataDir) + n;
}

void Worker::dropCache(uint64_t key) { remove(cacheFile(key).c_str()); }
void Worker::rekeyCache(uint64_t from, uint64_t to) {
    if (from != to) rename(cacheFile(from).c_str(), cacheFile(to).c_str());
}

static std::vector<uint16_t> to565(const Bitmap& b, int w, int h) {
    static const uint8_t dither[4] = {0, 4, 6, 2};  // hides the banding of 16-bit colour
    std::vector<uint16_t> out(w * h);
    int ox = (b.w - w) / 2;  // centred sideways, aligned to the top
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const uint8_t* p = &b.rgb[((size_t)y * b.w + x + ox) * 3];
            int t = dither[(y & 1) * 2 + (x & 1)];
            int r = std::min(255, p[0] + t), g = std::min(255, p[1] + t / 2);
            int bl = std::min(255, p[2] + t);
            out[y * w + x] = (uint16_t)((r >> 3) << 11 | (g >> 2) << 5 | bl >> 3);
        }
    return out;
}

static std::string xmlUnescape(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '&') {
            if (s.compare(i, 5, "&amp;") == 0) { out += '&'; i += 4; continue; }
            if (s.compare(i, 4, "&lt;") == 0) { out += '<'; i += 3; continue; }
            if (s.compare(i, 4, "&gt;") == 0) { out += '>'; i += 3; continue; }
            if (s.compare(i, 6, "&quot;") == 0) { out += '"'; i += 5; continue; }
            if (s.compare(i, 6, "&apos;") == 0) { out += '\''; i += 5; continue; }
        }
        out += s[i];
    }
    return out;
}

static std::string extractXmlTag(const std::string& xml, const char* tag) {
    std::string open = std::string("<") + tag + ">";
    std::string close = std::string("</") + tag + ">";
    size_t a = xml.find(open);
    if (a == std::string::npos) return "";
    a += open.size();
    size_t b = xml.find(close, a);
    if (b == std::string::npos || b <= a) return "";
    std::string val = xmlUnescape(xml.substr(a, b - a));
    while (!val.empty() && (unsigned char)val.front() <= ' ') val.erase(val.begin());
    while (!val.empty() && (unsigned char)val.back() <= ' ') val.pop_back();
    return val;
}

static void parseComicInfoMeta(Cbz& book, std::string& author, std::string& genres) {
    std::vector<uint8_t> raw;
    if (!book.readInfo(raw) || raw.empty()) return;
    std::string xml(raw.begin(), raw.end());
    author = extractXmlTag(xml, "Writer");
    if (author.empty()) author = extractXmlTag(xml, "Penciller");
    if (author.empty()) author = extractXmlTag(xml, "Artist");
    if (author.empty()) author = extractXmlTag(xml, "Author");
    genres = extractXmlTag(xml, "Genre");
    if (genres.empty()) genres = extractXmlTag(xml, "Tags");
}

static void copyFixedStr(char* dst, size_t cap, const std::string& src) {
    if (!cap) return;
    size_t n = std::min(src.size(), cap - 1);
    if (n) memcpy(dst, src.data(), n);
    dst[n] = '\0';
}

static bool readCache(uint64_t key, bool large, Cover& c) {
    FILE* f = fopen(cacheFile(key).c_str(), "rb");
    if (!f) return false;
    setvbuf(f, nullptr, _IONBF, 0);  // whole blocks, not 1 KB at a time
    const size_t small = kThumbW * kThumbH;
    Header h = {};
    c.pixels.resize(large ? kCoverW * kCoverH : small);
    bool ok = fread(&h, sizeof h, 1, f) == 1 && h.magic == kMagic &&
              (!large || fseek(f, small * 2, SEEK_CUR) == 0) &&
              fread(c.pixels.data(), 2, c.pixels.size(), f) == c.pixels.size();
    fclose(f);
    h.author[sizeof(h.author) - 1] = '\0';
    h.genres[sizeof(h.genres) - 1] = '\0';
    c.pages = h.pages;
    c.shrunk = h.shrunk;
    c.author = h.author;
    c.genres = h.genres;
    return ok;
}

static void writeCache(uint64_t key, const Header& h, const std::vector<uint16_t>& thumb,
                       const std::vector<uint16_t>& cover) {
    std::string path = cacheFile(key);
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return;
    bool ok = fwrite(&h, sizeof h, 1, f) == 1 &&
              fwrite(thumb.data(), 2, thumb.size(), f) == thumb.size() &&
              fwrite(cover.data(), 2, cover.size(), f) == cover.size();
    ok &= fclose(f) == 0;
    if (!ok) remove(path.c_str());
}

static void loadCover(uint64_t key, const std::string& path, bool large, Cover& c) {
    if (readCache(key, large, c)) return;
    c = Cover();
    c.bad = true;
    Cbz book;
    std::string err;
    std::vector<uint8_t> data;
    Bitmap big, small;
    ImageInfo info;
    if (!book.open(path, err)) return;
    c.pages = (int)book.pageCount();
    c.shrunk = shrunkWidth(book.comment()) != 0;
    parseComicInfoMeta(book, c.author, c.genres);
    if (!book.readPage(0, data, err) ||
        !decodeImage(data, {Target::Fill, kCoverW, kCoverH}, big, info, err))
        return;
    std::vector<uint8_t>().swap(data);
    small.w = std::max(kThumbW, (big.w * kThumbH + big.h - 1) / big.h);
    small.h = std::max(kThumbH, (big.h * kThumbW + big.w - 1) / big.w);
    RowScaler s(big.w, big.h, 3, small);
    for (int y = 0; y < big.h; y++) s.addRow(&big.rgb[(size_t)y * big.w * 3]);

    std::vector<uint16_t> t = to565(small, kThumbW, kThumbH), l = to565(big, kCoverW, kCoverH);
    Header h = {};
    h.magic = kMagic;
    h.pages = (uint16_t)c.pages;
    h.shrunk = (uint16_t)c.shrunk;
    copyFixedStr(h.author, sizeof h.author, c.author);
    copyFixedStr(h.genres, sizeof h.genres, c.genres);
    writeCache(key, h, t, l);
    c.bad = false;
    c.pixels.swap(large ? l : t);
}

static bool readCacheHeader(uint64_t key, Header& h) {
    FILE* f = fopen(cacheFile(key).c_str(), "rb");
    if (!f) return false;
    h = {};
    bool ok = fread(&h, sizeof h, 1, f) == 1 && h.magic == kMagic;
    fclose(f);
    h.author[sizeof(h.author) - 1] = '\0';
    h.genres[sizeof(h.genres) - 1] = '\0';
    return ok;
}

static FolderMeta loadFolderMeta(const std::string& folderPath) {
    FolderMeta out;
    std::string err;
    for (const Item& it : listFolder(folderPath)) {
        if (it.folder) continue;
        Header h;
        if (readCacheHeader(it.key, h)) {
            out.totalPages += h.pages;
            if (out.author.empty() && h.author[0]) out.author = h.author;
            if (out.genres.empty() && h.genres[0]) out.genres = h.genres;
            continue;
        }
        Cbz book;
        if (!book.open(it.path, err)) continue;
        out.totalPages += (int)book.pageCount();
        if (out.author.empty() || out.genres.empty()) {
            std::string a, g;
            parseComicInfoMeta(book, a, g);
            if (out.author.empty() && !a.empty()) out.author = std::move(a);
            if (out.genres.empty() && !g.empty()) out.genres = std::move(g);
        }
    }
    return out;
}

void Worker::start() { running_ = plat::startWorker(entry, this); }

void Worker::stop() {
    if (!running_) return;
    {
        plat::Guard g;
        quit_ = true;
        progress.cancel = true;
    }
    plat::wake();
    plat::joinWorker();
    running_ = false;
    detach();
    trash_.clear();
}

void Worker::attach(Pages* pages) {
    detach();
    plat::Guard g;
    pages_ = pages;
}

void Worker::detach() {
    {
        plat::Guard g;
        if (!pages_) return;
        pages_->close();
        trash_.emplace_back(pages_);  // the thread may be inside it right now
        pages_ = nullptr;
    }
    plat::wake();
}

const Cover* Worker::get(uint64_t key, const std::string& path, bool large) {
    if (path.empty()) return nullptr;
    Id id(key, large);
    auto it = ready_.find(id);
    if (it != ready_.end()) return it->second.get();
    {
        plat::Guard g;
        if (busy_ == id) return nullptr;
        for (auto& q : queue_)
            if (q.id == id) return nullptr;
        for (auto& f : finished_)
            if (f.first == id) return nullptr;
        // Newest requests go first: they are what is on screen now.
        if (queue_.size() >= 40) queue_.erase(queue_.begin());
        queue_.push_back({id, path});
    }
    plat::wake();
    return nullptr;
}

const FolderMeta* Worker::folderMeta(const std::string& folderPath) {
    if (folderPath.empty()) return nullptr;
    auto it = folderReady_.find(folderPath);
    if (it != folderReady_.end()) return &it->second;
    {
        plat::Guard g;
        if (busyFolder_ == folderPath) return nullptr;
        for (const auto& p : folderQueue_)
            if (p == folderPath) return nullptr;
        for (const auto& f : folderFinished_)
            if (f.first == folderPath) return nullptr;
        if (folderQueue_.size() >= 16) folderQueue_.erase(folderQueue_.begin());
        folderQueue_.push_back(folderPath);
    }
    plat::wake();
    return nullptr;
}

bool Worker::poll() {
    plat::Guard g;
    bool any = !finished_.empty() || !folderFinished_.empty();
    for (auto& f : finished_) ready_[f.first] = std::move(f.second);
    finished_.clear();
    for (auto& f : folderFinished_) folderReady_[f.first] = std::move(f.second);
    folderFinished_.clear();
    return any;
}

bool Worker::loading() {
    plat::Guard g;
    return !queue_.empty() || !folderQueue_.empty() || busy_.first || !busyFolder_.empty() ||
           !finished_.empty() || !folderFinished_.empty() || (pages_ && pages_->busy());
}

void Worker::clearQueue() {
    plat::Guard g;
    queue_.clear();
    folderQueue_.clear();
}

void Worker::trim() {
    const size_t maxReady = plat::console().smallMemory ? 80 : 160;
    const int maxLarge = plat::console().smallMemory ? 8 : 14;
    const size_t maxFolder = plat::console().smallMemory ? 32 : 64;
    int large = 0;
    for (auto& r : ready_) large += r.first.second;
    if (ready_.size() > maxReady || large > maxLarge) ready_.clear();
    if (folderReady_.size() > maxFolder) folderReady_.clear();
}

void Worker::startShrink(const std::vector<std::string>& paths, const ShrinkOptions& opt) {
    {
        plat::Guard g;
        queue_.clear();
        jobs_ = paths;
        options_ = opt;
        results.clear();
        progress.cancel = false;
        progress.page = 0;
        progress.pages = 0;
        index_ = 0;
        shrinking_ = true;
    }
    plat::wake();
}

bool Worker::shrinking() {
    plat::Guard g;
    return shrinking_;
}

int Worker::shrinkIndex() {
    plat::Guard g;
    return index_;
}

void Worker::run() {
    for (;;) {
        Request r;
        std::string folderPath;
        bool haveCover = false, haveFolder = false, haveJobs = false;
        std::vector<std::string> jobs;
        std::vector<std::unique_ptr<Pages>> trash;
        Pages* pages;
        {
            plat::Guard g;
            if (quit_) return;
            pages = pages_;
            trash.swap(trash_);
        }
        trash.clear();
        if (pages && pages->work()) continue;
        {
            plat::Guard g;
            if (shrinking_) {
                haveJobs = true;
                jobs.swap(jobs_);
            } else if (!queue_.empty()) {
                haveCover = true;
                r = queue_.back();
                queue_.pop_back();
                busy_ = r.id;
            } else if (!folderQueue_.empty()) {
                haveFolder = true;
                folderPath = folderQueue_.back();
                folderQueue_.pop_back();
                busyFolder_ = folderPath;
            }
        }
        if (haveJobs) {
            std::vector<ShrinkResult> out;
            for (size_t i = 0; i < jobs.size() && !progress.cancel; i++) {
                {
                    plat::Guard g;
                    index_ = (int)i;
                }
                out.push_back(shrinkCbz(jobs[i], options_, plat::freeBytes(), progress));
            }
            plat::Guard g;
            results.swap(out);
            shrinking_ = false;
        } else if (haveCover) {
            std::unique_ptr<Cover> c(new Cover);
            loadCover(r.id.first, r.path, r.id.second, *c);
            plat::Guard g;
            finished_.emplace_back(r.id, std::move(c));
            busy_ = Id(0, false);
        } else if (haveFolder) {
            FolderMeta fm = loadFolderMeta(folderPath);
            plat::Guard g;
            folderFinished_.emplace_back(folderPath, std::move(fm));
            busyFolder_.clear();
        } else {
            plat::wait();
        }
    }
}
