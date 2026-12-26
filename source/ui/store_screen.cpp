// Wi-Fi Store client talking to the companion PC server (store_server/mangads_store_server.py).
// Displays cover photo, title, genres and description on the top screen, catalog/volumes below.
#include "../core/cbz.h"
#include "../core/image.h"
#include "../core/library.h"
#include "../core/net.h"
#include "../core/nh_direct.h"
#include "../i18n.h"
#include "../worker.h"
#include "app.h"
#include "home_art.h"
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <list>
#include <map>
#include <sys/stat.h>

#ifdef __3DS__
#include <3ds.h>
#endif

namespace {
const int kPanel = 168;
const int kTabsY = 24, kTabsH = 24;
const int kListY = 50, kRowH = 32, kRows = 5;
const int kFootY = 210;
const int kDiscPort = 8788, kDefaultPort = 8787;
const size_t kMaxCoverCache = 20;
const Color kInk = {18, 32, 42};

static const char* const kSrcIds[4] = {"all", "local", "mangaworld", "mangadex"};
static const char* const kSrcLabels[4] = {i18n::kStoreTabAll, i18n::kStoreTabLocal, i18n::kStoreTabLocalized, "MangaDex"};

struct StoreItem {
    std::string id, title, source, genres, desc, status, lang, info;
    bool hasCover = false;
    bool sdFolder = false;
    uint64_t sdKey = 0;
    std::string sdPath, sdCoverPath;
};

struct StoreVol {
    std::string id, label, folder, filename;
    uint64_t size = 0;
    int pages = 0;
    bool existsOnSd = false;
    bool localSd = false;
    bool directNh = false;
    std::string nhCode;
    uint64_t sdKey = 0;
    std::string sdPath;
};

struct CoverImg {
    bool ok = false;
    std::vector<uint16_t> pixels;  // kCoverW * kCoverH RGB565
};

enum class JobKind { None, Connect, Catalog, Item, Cover, Download };

enum class NhMode { Auto = 0, PcOnly = 1, DirectOnly = 2 };

struct JobReq {
    JobKind kind = JobKind::None;
    int src = 0;
    int page = 1;
    bool append = false;
    bool directNh = false;
    bool fastProbe = false;
    std::string query;
    std::string itemId;
    std::string coverId;
    StoreVol vol;
    bool forceDiscover = false;
    std::string manualHost;
    int manualPort = kDefaultPort;
};

static std::string storeConfigPath() { return std::string(plat::kDataDir) + "/store.txt"; }

static void loadStoreCfg(std::string& host, int& port, NhMode& nhMode) {
    host.clear();
    port = kDefaultPort;
    nhMode = NhMode::Auto;
    FILE* f = fopen(storeConfigPath().c_str(), "r");
    if (!f) return;
    char line[192];
    while (fgets(line, sizeof line, f)) {
        char buf[128] = "";
        int v = 0;
        if (sscanf(line, "nhmode %d", &v) == 1) {
            if (v >= 0 && v <= 2) nhMode = (NhMode)v;
        } else if (host.empty() && sscanf(line, "%127s %d", buf, &v) >= 1 && strcmp(buf, "nhmode") != 0) {
            host = buf;
            if (v > 0 && v < 65536) port = v;
        }
    }
    fclose(f);
}

static void saveStoreCfg(const std::string& host, int port, NhMode nhMode) {
    FILE* f = fopen(storeConfigPath().c_str(), "w");
    if (!f) return;
    if (!host.empty()) fprintf(f, "%s %d\n", host.c_str(), port);
    fprintf(f, "nhmode %d\n", (int)nhMode);
    fclose(f);
}

static std::string unescapeField(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '\\' && i + 1 < s.size() && s[i + 1] == 'n') {
            out += ' ';
            i++;
        } else {
            out += s[i];
        }
    }
    return out;
}

static std::string unescapeXml(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '&') {
            size_t semi = s.find(';', i + 1);
            if (semi != std::string::npos && semi - i <= 8) {
                std::string ent = s.substr(i + 1, semi - i - 1);
                if (ent == "amp") out += '&';
                else if (ent == "lt") out += '<';
                else if (ent == "gt") out += '>';
                else if (ent == "quot") out += '"';
                else if (ent == "apos") out += '\'';
                else out += ' ';
                i = semi;
                continue;
            }
        }
        out += (s[i] == '\r' || s[i] == '\n') ? ' ' : s[i];
    }
    return out;
}

static std::string xmlTag(const std::string& xml, const char* tag) {
    std::string open = std::string("<") + tag + ">";
    std::string close = std::string("</") + tag + ">";
    size_t a = xml.find(open);
    if (a == std::string::npos) return "";
    a += open.size();
    size_t b = xml.find(close, a);
    if (b == std::string::npos || b <= a) return "";
    return unescapeXml(xml.substr(a, b - a));
}

static bool containsLower(const std::string& hay, const std::string& needleLower) {
    if (needleLower.empty()) return true;
    std::string h;
    h.reserve(hay.size());
    for (unsigned char c : hay) h += (char)tolower(c);
    return h.find(needleLower) != std::string::npos;
}

static void parseKv(const std::string& line, StoreItem& it) {
    size_t eq = line.find('=');
    if (eq == std::string::npos) return;
    std::string k = line.substr(0, eq), v = line.substr(eq + 1);
    if (k == "id") it.id = v;
    else if (k == "title") it.title = unescapeField(v);
    else if (k == "source") it.source = unescapeField(v);
    else if (k == "genres") it.genres = unescapeField(v);
    else if (k == "desc") it.desc = unescapeField(v);
    else if (k == "status") it.status = unescapeField(v);
    else if (k == "lang") it.lang = unescapeField(v);
    else if (k == "info") it.info = unescapeField(v);
    else if (k == "cover") it.hasCover = (v == "1");
}

static void parseVolKv(const std::string& line, StoreVol& v) {
    size_t eq = line.find('=');
    if (eq == std::string::npos) return;
    std::string k = line.substr(0, eq), val = line.substr(eq + 1);
    if (k == "id") v.id = val;
    else if (k == "label") v.label = unescapeField(val);
    else if (k == "folder") v.folder = unescapeField(val);
    else if (k == "filename") v.filename = unescapeField(val);
    else if (k == "size") v.size = strtoull(val.c_str(), nullptr, 10);
    else if (k == "pages") v.pages = atoi(val.c_str());
}

static void parseLines(const std::vector<uint8_t>& body, std::vector<std::string>& lines) {
    lines.clear();
    std::string cur;
    for (uint8_t b : body) {
        if (b == '\r') continue;
        if (b == '\n') {
            lines.push_back(cur);
            cur.clear();
        } else {
            cur += (char)b;
        }
    }
    if (!cur.empty()) lines.push_back(cur);
}

static void parseCatalog(const std::vector<uint8_t>& body, std::vector<StoreItem>& out,
                         int& outPage, bool& outHasNext) {
    out.clear();
    outPage = 1;
    outHasNext = false;
    std::vector<std::string> lines;
    parseLines(body, lines);
    if (!lines.empty() && lines[0].rfind("OK", 0) == 0) {
        char* p = const_cast<char*>(lines[0].c_str() + 2);
        char* e1 = nullptr;
        char* e2 = nullptr;
        char* e3 = nullptr;
        (void)strtol(p, &e1, 10);
        if (e1 && e1 != p) {
            long pg = strtol(e1, &e2, 10);
            if (e2 && e2 != e1) {
                long nxt = strtol(e2, &e3, 10);
                if (e3 && e3 != e2) {
                    outPage = std::max(1, (int)pg);
                    outHasNext = (nxt != 0);
                }
            }
        }
    }
    bool inItem = false;
    StoreItem cur;
    for (const auto& l : lines) {
        if (l == "@ITEM") {
            inItem = true;
            cur = StoreItem();
        } else if (l == "@END" && inItem) {
            if (!cur.id.empty()) out.push_back(cur);
            inItem = false;
        } else if (inItem) {
            parseKv(l, cur);
        }
    }
}

static void logStore(const std::string& line) {
    std::string p = std::string(plat::kDataDir) + "/store_debug.log";
    FILE* f = fopen(p.c_str(), "a");
    if (!f) return;
    fprintf(f, "%s\n", line.c_str());
    fclose(f);
}

static bool parseItemDetail(const std::vector<uint8_t>& body, StoreItem& outItem,
                            std::vector<StoreVol>& outVols) {
    outVols.clear();
    std::vector<std::string> lines;
    parseLines(body, lines);
    if (lines.empty() || lines[0].rfind("OK", 0) != 0) return false;
    int mode = 0;  // 1=item, 2=vol
    StoreItem item;
    StoreVol vol;
    for (const auto& l : lines) {
        if (l == "@ITEM") {
            mode = 1;
            item = StoreItem();
        } else if (l == "@VOL") {
            mode = 2;
            vol = StoreVol();
        } else if (l == "@END") {
            if (mode == 1) outItem = item;
            else if (mode == 2 && !vol.id.empty()) {
                std::string f = cleanName(vol.folder);
                std::string fn = cleanName(vol.filename);
                std::string path = std::string(plat::kMangaDir) + "/" +
                                   (f.empty() ? "" : f + "/") + fn;
                vol.existsOnSd = !fn.empty() && exists(path);
                outVols.push_back(vol);
            }
            mode = 0;
        } else if (mode == 1) {
            parseKv(l, item);
        } else if (mode == 2) {
            parseVolKv(l, vol);
        }
    }
    return !outItem.id.empty();
}

static std::string nhCoverCacheDir() { return std::string(plat::kDataDir) + "/nh_covers"; }

static std::string nhCoverCachePath(const std::string& coverId) {
    if (coverId.rfind("nh:", 0) != 0) return "";
    std::string code = cleanName(coverId.substr(3));
    if (code.empty()) return "";
    return nhCoverCacheDir() + "/" + code + ".jpg";
}

static bool readSmallFile(const std::string& path, std::vector<uint8_t>& out, size_t maxBytes) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return false;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz <= 0 || (size_t)sz > maxBytes) {
        fclose(f);
        return false;
    }
    fseek(f, 0, SEEK_SET);
    out.resize((size_t)sz);
    size_t got = fread(out.data(), 1, (size_t)sz, f);
    fclose(f);
    return got == (size_t)sz;
}

static void saveCoverCache(const std::string& path, const std::vector<uint8_t>& jpg) {
    if (path.empty() || jpg.empty()) return;
    mkdir(nhCoverCacheDir().c_str(), 0777);
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return;
    fwrite(jpg.data(), 1, jpg.size(), f);
    fclose(f);
}

static Bitmap cropRgb(const Bitmap& b, int w, int h) {
    Bitmap out;
    out.w = w;
    out.h = h;
    out.order = Order::Rgb;
    out.rgb.resize((size_t)w * h * 3);
    int ox = std::max(0, (b.w - w) / 2);
    for (int y = 0; y < h; y++) {
        int sy = std::min(y, b.h - 1);
        for (int x = 0; x < w; x++) {
            int sx = std::min(x + ox, b.w - 1);
            const uint8_t* s = &b.rgb[((size_t)sy * b.w + sx) * 3];
            uint8_t* d = &out.rgb[((size_t)y * w + x) * 3];
            d[0] = s[0];
            d[1] = s[1];
            d[2] = s[2];
        }
    }
    return out;
}

static std::vector<uint16_t> to565(const Bitmap& b, int w, int h) {
    static const uint8_t dither[4] = {0, 4, 6, 2};
    std::vector<uint16_t> out((size_t)w * h);
    int ox = std::max(0, (b.w - w) / 2);
    for (int y = 0; y < h; y++) {
        int sy = std::min(y, b.h - 1);
        for (int x = 0; x < w; x++) {
            int sx = std::min(x + ox, b.w - 1);
            const uint8_t* p = &b.rgb[((size_t)sy * b.w + sx) * 3];
            int d = dither[(y & 1) * 2 + (x & 1)];
            int r = std::min(255, p[0] + d), g = std::min(255, p[1] + d / 2);
            int bl = std::min(255, p[2] + d);
            out[(size_t)y * w + x] = (uint16_t)((r >> 3) << 11 | (g >> 2) << 5 | bl >> 3);
        }
    }
    return out;
}

class Store : public Screen {
public:
    Store(App& app, bool nhentaiOnly);
    ~Store() override;
    int update(const Input& in) override;
    void draw(Canvas& top, Canvas& bottom) override;
    bool music() const override { return true; }

private:
    void startNetThread();
    void stopNetThread();
    void enqueue(const JobReq& req);
    void threadMain();
    void dlThreadMain();
    void runDownload(const StoreVol& vol);
    bool pingServer(const std::string& host, int port, std::string& err, int timeoutMs = 2500);
    void runJob(const JobReq& req);
    void requestCover(const StoreItem& it);
    void syncCoverCache();
    void refreshSdFlags();
    bool useDirectNh() const { return nhentaiOnly_ && !nhUsePc_; }
    const char* nhModeLabel() const;
    void switchNhBackend(bool toPc, bool showToast, const std::string& reason = "");
    void cycleNhMode();
    void startConnect(bool forceDiscover, const std::string& host = "", int port = kDefaultPort);
    void startCatalog(bool append = false);
    void loadSdCatalog();
    void openSdItem(const StoreItem& it);
    int listCount() const;
    void maybeLoadMore();
    void startOpenItem();
    void startDownload(const StoreVol& vol);
    void openSearch();
    void openServerMenu();
    void enterManualIp();
    void back();
    int touch(const Input& in);
    const StoreItem* currentItem() const;
    Color sourceColor(const std::string& src) const;
    void drawTop(Canvas& top);
    void drawBottom(Canvas& c);
    void drawDownloadBar(Canvas& c);

    // State owned by UI thread
    bool nhentaiOnly_ = false;
    NhMode nhMode_ = NhMode::Auto;
    bool nhUsePc_ = false;
    std::string host_;
    int port_ = kDefaultPort;
    bool connected_ = false;
    bool inDetail_ = false;
    int src_ = 0;  // 0..3
    int page_ = 1;
    bool hasNext_ = false;
    bool loadingMore_ = false;
    std::string query_;
    std::vector<StoreItem> items_;
    StoreItem detailItem_;
    std::vector<StoreVol> vols_;
    int sel_ = 0, first_ = 0, savedSel_ = 0, savedFirst_ = 0;
    float wipe_ = 1.f;
    std::string coverId_, oldCoverId_;
    std::map<std::string, CoverImg> covers_;
    std::list<std::string> coverOrder_;
    std::string statusText_;
    std::string errText_;
    bool touching_ = false, dragged_ = false;
    int startX_ = 0, startY_ = 0, lastY_ = 0;

    // Shared with network thread (guarded by lock_)
#ifdef __3DS__
    LightLock lock_;
    LightEvent wake_;
    LightEvent dlWake_;
    Thread thread_ = nullptr;
    Thread dlThread_ = nullptr;
    bool threadRunning_ = false;
    bool dlThreadRunning_ = false;
#endif
    bool quitThread_ = false;
    JobReq pendingMain_;
    std::string pendingCover_;
    std::list<std::string> pendingCoverPrefetch_;
    std::map<std::string, std::string> nhCoverUrls_;
    std::list<std::string> pendingPrefetch_;
    std::list<StoreVol> dlQueue_;
    std::string activeDlId_;
    std::string activeDlLabel_;
    std::atomic<bool> hasResult_{false};
    std::atomic<bool> busy_{false};
    std::atomic<bool> downloading_{false};
    std::atomic<bool> cancelDl_{false};
    std::atomic<uint64_t> dlDone_{0}, dlTotal_{0};
    std::atomic<int> prepDone_{0}, prepTotal_{0};
    std::atomic<bool> prepPhase_{false};
    uint64_t lastDlShown_ = 0;
    int lastPrepShown_ = -1;

    // Completed results handed back to UI thread (guarded by lock_)
    bool resConnDone_ = false, resConnOk_ = false;
    std::string resHost_;
    int resPort_ = kDefaultPort;
    std::string resErr_, resStatus_, resToast_;
    bool resToastBad_ = false;
    bool resCatDone_ = false;
    bool resCatAppend_ = false;
    int resCatPage_ = 1;
    bool resCatHasNext_ = false;
    std::vector<StoreItem> resItems_;
    bool resItemDone_ = false;
    StoreItem resDetail_;
    std::vector<StoreVol> resVols_;
    bool resCoverDone_ = false;
    std::string resCoverId_;
    CoverImg resCover_;
    bool resDlDone_ = false, resDlOk_ = false;
    std::string resDlVolId_;
};

#ifdef __3DS__
#define S_LOCK() LightLock_Lock(&lock_)
#define S_UNLOCK() LightLock_Unlock(&lock_)
#else
#define S_LOCK()
#define S_UNLOCK()
#endif

Store::Store(App& app, bool nhentaiOnly) : Screen(app), nhentaiOnly_(nhentaiOnly) {
    loadStoreCfg(host_, port_, nhMode_);
#ifdef __3DS__
    LightLock_Init(&lock_);
    LightEvent_Init(&wake_, RESET_ONESHOT);
    LightEvent_Init(&dlWake_, RESET_ONESHOT);
    startNetThread();
#endif
    if (nhentaiOnly_) {
        if (nhMode_ == NhMode::DirectOnly) {
            nhUsePc_ = false;
            connected_ = true;
            startCatalog(false);
        } else {
            nhUsePc_ = false;
            statusText_ = nhMode_ == NhMode::Auto ? i18n::kStoreFindingPc : i18n::kStoreConnectingPc;
            startConnect(host_.empty());
        }
    } else {
        loadSdCatalog();
        startConnect(host_.empty());
    }
}

Store::~Store() {
    stopNetThread();
    if (nhentaiOnly_) nh::cleanup();
    net::shutdown();
}

void Store::startNetThread() {
#ifdef __3DS__
    s32 prio = 0x30;
    svcGetThreadPriority(&prio, CUR_THREAD_HANDLE);
    thread_ = threadCreate([](void* arg) { ((Store*)arg)->threadMain(); }, this, 128 * 1024,
                           prio + 1, -2, false);
    threadRunning_ = (thread_ != nullptr);
    dlThread_ = threadCreate([](void* arg) { ((Store*)arg)->dlThreadMain(); }, this, 96 * 1024,
                             prio + 2, -2, false);
    dlThreadRunning_ = (dlThread_ != nullptr);
#endif
}

void Store::stopNetThread() {
#ifdef __3DS__
    cancelDl_ = true;
    S_LOCK();
    quitThread_ = true;
    pendingPrefetch_.clear();
    dlQueue_.clear();
    S_UNLOCK();
    LightEvent_Signal(&wake_);
    LightEvent_Signal(&dlWake_);
    if (dlThreadRunning_) {
        threadJoin(dlThread_, U64_MAX);
        threadFree(dlThread_);
        dlThread_ = nullptr;
        dlThreadRunning_ = false;
    }
    if (threadRunning_) {
        threadJoin(thread_, U64_MAX);
        threadFree(thread_);
        thread_ = nullptr;
        threadRunning_ = false;
    }
#endif
}

void Store::enqueue(const JobReq& req) {
#ifdef __3DS__
    S_LOCK();
    pendingMain_ = req;
    S_UNLOCK();
    busy_ = true;
    LightEvent_Signal(&wake_);
#else
    (void)req;
    S_LOCK();
    resErr_ = i18n::kStorePcOnly3ds;
    resStatus_ = i18n::kStorePcBuild;
    S_UNLOCK();
    hasResult_ = true;
#endif
}

void Store::threadMain() {
#ifdef __3DS__
    while (true) {
        JobReq req;
        std::string covId;
        std::string prefetchId;
        S_LOCK();
        if (quitThread_) {
            S_UNLOCK();
            break;
        }
        if (pendingMain_.kind != JobKind::None) {
            req = pendingMain_;
            pendingMain_.kind = JobKind::None;
        } else if (!pendingPrefetch_.empty()) {
            prefetchId = pendingPrefetch_.front();
            pendingPrefetch_.pop_front();
        } else if (!pendingCover_.empty() && !resCoverDone_) {
            covId = pendingCover_;
            pendingCover_.clear();
        } else if (!pendingCoverPrefetch_.empty() && !resCoverDone_) {
            covId = pendingCoverPrefetch_.front();
            pendingCoverPrefetch_.pop_front();
        }
        S_UNLOCK();

        if (req.kind != JobKind::None) {
            runJob(req);
            continue;
        }
        if (!prefetchId.empty()) {
            std::string h;
            int p;
            S_LOCK();
            h = host_;
            p = port_;
            S_UNLOCK();
            std::vector<uint8_t> body;
            std::map<std::string, std::string> hdr;
            int status = 0;
            std::string err;
            // Fire-and-forget trigger so the PC starts building queued volumes immediately
            // while the 3DS is still transferring the current volume.
            net::httpGet(h, p, "/prepare/" + prefetchId, body, hdr, status, err, 4000, 16384);
            continue;
        }
        if (!covId.empty()) {
            JobReq cr;
            cr.kind = JobKind::Cover;
            cr.coverId = covId;
            runJob(cr);
            continue;
        }
        busy_ = false;
        LightEvent_Wait(&wake_);
    }
#endif
}

bool Store::pingServer(const std::string& host, int port, std::string& err, int timeoutMs) {
    if (host.empty()) {
        err = i18n::kStoreNoServer;
        return false;
    }
    std::vector<uint8_t> body;
    std::map<std::string, std::string> hdr;
    int status = 0;
    if (!net::httpGet(host, port, "/ping", body, hdr, status, err, timeoutMs, 4096)) return false;
    if (status != 200) {
        err = i18n::storeInvalidServerHttp(status);
        return false;
    }
    std::string text(body.begin(), body.end());
    if (text.find("MANGADS_STORE") == std::string::npos) {
        err = i18n::kStoreUnrecognizedResp;
        return false;
    }
    return true;
}

void Store::runJob(const JobReq& req) {
    std::string h;
    int p;
    NhMode mode;
    S_LOCK();
    h = host_;
    p = port_;
    mode = nhMode_;
    S_UNLOCK();

    if (req.kind == JobKind::Connect) {
        std::string err;
        bool ok = false;
        std::string targetH = req.manualHost.empty() ? h : req.manualHost;
        int targetP = req.manualHost.empty() ? p : req.manualPort;
        int pingMs = req.fastProbe ? 1200 : 2500;
        int discMs = req.fastProbe ? 1200 : 1800;

        if (!net::ensureInit(err)) {
            S_LOCK();
            resConnDone_ = true;
            resConnOk_ = false;
            resErr_ = err;
            resStatus_ = i18n::kStoreOffline;
            S_UNLOCK();
            hasResult_ = true;
            return;
        }
        if (!req.forceDiscover && !targetH.empty()) {
            ok = pingServer(targetH, targetP, err, pingMs);
        }
        if (!ok && req.manualHost.empty()) {
            std::string dh;
            int dp = kDefaultPort;
            if (net::discover(kDiscPort, dh, dp, discMs) && pingServer(dh, dp, err, pingMs)) {
                targetH = dh;
                targetP = dp;
                ok = true;
            } else if (err.empty()) {
                err = i18n::kStorePcNotFound;
            }
        }
        if (ok) saveStoreCfg(targetH, targetP, mode);
        S_LOCK();
        resConnDone_ = true;
        resConnOk_ = ok;
        if (ok) {
            host_ = resHost_ = targetH;
            port_ = resPort_ = targetP;
            resErr_.clear();
            resStatus_ = "PC " + targetH;
        } else {
            resErr_ = err;
            resStatus_ = i18n::kStoreOffline;
        }
        S_UNLOCK();
        hasResult_ = true;
        return;
    }

    if (req.kind == JobKind::Catalog) {
        if (req.directNh) {
            std::vector<nh::Item> nhItems;
            bool gotNext = false;
            std::string err;
            bool ok = nh::search(req.query, std::max(1, req.page), nhItems, gotNext, err);
            std::vector<StoreItem> parsed;
            if (ok) {
                parsed.reserve(nhItems.size());
                S_LOCK();
                for (const auto& ni : nhItems) {
                    StoreItem si;
                    si.id = "nh:" + ni.code;
                    si.title = ni.title;
                    si.source = "nHentai";
                    si.genres = ni.genres;
                    si.desc = ni.desc;
                    si.lang = ni.lang;
                    si.info = ni.info;
                    si.hasCover = !ni.coverUrl.empty();
                    if (!ni.coverUrl.empty()) nhCoverUrls_[si.id] = ni.coverUrl;
                    parsed.push_back(std::move(si));
                }
                S_UNLOCK();
            }
            S_LOCK();
            resCatDone_ = true;
            resCatAppend_ = req.append;
            resCatPage_ = std::max(1, req.page);
            resCatHasNext_ = gotNext;
            if (ok) {
                resItems_ = std::move(parsed);
                resErr_.clear();
            } else {
                resErr_ = err;
                resToast_ = err;
                resToastBad_ = true;
            }
            S_UNLOCK();
            hasResult_ = true;
            return;
        }
        std::string srcId = nhentaiOnly_ ? "nhentai" : kSrcIds[req.src];
        std::string path = std::string("/catalog?src=") + srcId +
                           "&q=" + net::urlEncode(req.query) +
                           "&page=" + std::to_string(std::max(1, req.page)) +
                           "&lang=" + i18n::kStoreLangCode;
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        std::string err;
        bool ok = net::httpGet(h, p, path, body, hdr, status, err, 15000, 1u << 20);
        std::vector<StoreItem> parsed;
        int gotPage = req.page;
        bool gotNext = false;
        if (ok && status == 200) {
            parseCatalog(body, parsed, gotPage, gotNext);
        } else if (ok) {
            err = i18n::storeServerHttpErr(status);
            ok = false;
        }
        std::string firstLine;
        for (uint8_t b : body) {
            if (b == '\n' || b == '\r' || firstLine.size() >= 48) break;
            firstLine += (char)b;
        }
        logStore(path + " http=" + std::to_string(status) + " hdr=[" + firstLine + "] n=" +
                 std::to_string(parsed.size()) + " pg=" + std::to_string(gotPage) +
                 " nxt=" + (gotNext ? "1" : "0") + " app=" + (req.append ? "1" : "0") +
                 " err=" + err);
        S_LOCK();
        resCatDone_ = true;
        resCatAppend_ = req.append;
        resCatPage_ = gotPage;
        resCatHasNext_ = gotNext;
        if (ok) {
            resItems_ = std::move(parsed);
            resErr_.clear();
        } else {
            resErr_ = err;
            resToast_ = err;
            resToastBad_ = true;
        }
        S_UNLOCK();
        hasResult_ = true;
        return;
    }

    if (req.kind == JobKind::Item) {
        if (nhentaiOnly_ && req.itemId.rfind("nh:", 0) == 0) {
            std::string code = req.itemId.substr(3);
            nh::Detail det;
            std::string err;
            if (nh::detail(code, det, err)) {
                StoreItem item;
                item.id = "nh:" + det.item.code;
                item.title = det.item.title;
                item.source = "nHentai";
                item.genres = det.item.genres;
                item.desc = det.item.desc;
                item.lang = det.item.lang;
                item.info = det.item.info;
                item.hasCover = !det.item.coverUrl.empty();
                std::string fname = cleanName("#" + det.item.code + " - " + det.item.title) + ".cbz";
                if (fname.size() > 96) fname = cleanName("#" + det.item.code + " - " + det.item.title.substr(0, 72)) + ".cbz";
                StoreVol v;
                v.id = "nhv:" + det.item.code;
                v.label = i18n::storeGalleryLabel(det.item.code, det.item.pages);
                v.folder = "nHentai";
                v.filename = fname;
                v.pages = det.item.pages;
                v.directNh = true;
                v.nhCode = det.item.code;
                v.existsOnSd = exists(std::string(plat::kMangaDir) + "/nHentai/" + fname);
                S_LOCK();
                if (!det.item.coverUrl.empty()) nhCoverUrls_[item.id] = det.item.coverUrl;
                resItemDone_ = true;
                resDetail_ = std::move(item);
                resVols_ = {std::move(v)};
                resErr_.clear();
                S_UNLOCK();
            } else {
                if (err.empty()) err = i18n::kStoreDetailsUnavail;
                S_LOCK();
                resItemDone_ = true;
                resToast_ = err;
                resToastBad_ = true;
                S_UNLOCK();
            }
            hasResult_ = true;
            return;
        }
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        std::string err;
        bool ok = net::httpGet(h, p, "/item/" + req.itemId, body, hdr, status, err, 15000, 1u << 20);
        StoreItem item;
        std::vector<StoreVol> vols;
        if (ok && status == 200 && parseItemDetail(body, item, vols)) {
            S_LOCK();
            resItemDone_ = true;
            resDetail_ = std::move(item);
            resVols_ = std::move(vols);
            resErr_.clear();
            S_UNLOCK();
        } else {
            if (err.empty()) err = i18n::kStoreDetailsUnavail;
            S_LOCK();
            resItemDone_ = true;
            resToast_ = err;
            resToastBad_ = true;
            S_UNLOCK();
        }
        hasResult_ = true;
        return;
    }

    if (req.kind == JobKind::Cover) {
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        std::string err;
        CoverImg cov;
        bool gotBytes = false;
        bool fromCache = false;
        std::string cachePath;
        bool directCov = req.coverId.rfind("nh:", 0) == 0;
        if (directCov) {
            cachePath = nhCoverCachePath(req.coverId);
            if (!cachePath.empty() && readSmallFile(cachePath, body, 64 * 1024)) {
                gotBytes = true;
                fromCache = true;
            } else {
                std::string covUrl;
                S_LOCK();
                auto uit = nhCoverUrls_.find(req.coverId);
                if (uit != nhCoverUrls_.end()) covUrl = uit->second;
                S_UNLOCK();
                if (!covUrl.empty()) gotBytes = nh::fetchCover(covUrl, body, err);
            }
        } else {
            gotBytes = net::httpGet(h, p, "/cover/" + req.coverId, body, hdr, status, err, 8000, 256 * 1024) &&
                       status == 200;
        }
        if (gotBytes && !body.empty()) {
            Bitmap bm;
            ImageInfo info;
            std::string decErr;
            if (decodeImage(body, {Target::Fill, kCoverW, kCoverH}, bm, info, decErr)) {
                cov.pixels = to565(bm, kCoverW, kCoverH);
                cov.ok = true;
                // Compress downloaded nHentai WebP thumbs (30-50 KB) into tiny 168x240 JPEG (q=55, ~8-10 KB)
                // on SD so subsequent loads skip both HTTPS and WebP software decode.
                if (directCov && !fromCache && !cachePath.empty()) {
                    Bitmap cropped = cropRgb(bm, kCoverW, kCoverH);
                    std::vector<uint8_t> jpg;
                    if (encodeJpeg(cropped, 55, false, jpg)) saveCoverCache(cachePath, jpg);
                }
            } else if (directCov) {
                nh::logLine("COVER DEC FAIL " + req.coverId + " (" + std::to_string(body.size()) + "B): " + decErr);
                if (fromCache && !cachePath.empty()) remove(cachePath.c_str());
            }
        }
        S_LOCK();
        resCoverDone_ = true;
        resCoverId_ = req.coverId;
        resCover_ = std::move(cov);
        S_UNLOCK();
        hasResult_ = true;
        return;
    }
}

void Store::dlThreadMain() {
#ifdef __3DS__
    while (true) {
        StoreVol vol;
        bool hasVol = false;
        S_LOCK();
        if (quitThread_) {
            S_UNLOCK();
            break;
        }
        if (!dlQueue_.empty()) {
            vol = dlQueue_.front();
            dlQueue_.pop_front();
            activeDlId_ = vol.id;
            activeDlLabel_ = vol.label;
            hasVol = true;
        }
        S_UNLOCK();
        if (hasVol) {
            runDownload(vol);
            continue;
        }
        LightEvent_Wait(&dlWake_);
    }
#endif
}

void Store::runDownload(const StoreVol& vol) {
    if (vol.directNh) {
        downloading_ = true;
        prepPhase_ = true;
        cancelDl_ = false;
        dlDone_ = 0;
        dlTotal_ = 0;
        prepDone_ = 0;
        prepTotal_ = std::max(1, vol.pages);

        std::string dir = std::string(plat::kMangaDir) + "/nHentai";
        mkdir(dir.c_str(), 0777);
        std::string tmpPath = dir + "/#" + vol.nhCode + ".cbz.part";
        std::string filename = cleanName(vol.filename);
        std::string err;
        bool ok = nh::downloadCbz(vol.nhCode, tmpPath, filename, prepDone_, prepTotal_, cancelDl_, err);
        if (ok) {
            std::string finalPath = dir + "/" + filename;
            remove(finalPath.c_str());
            if (rename(tmpPath.c_str(), finalPath.c_str()) != 0) {
                remove(tmpPath.c_str());
                ok = false;
                err = i18n::kStoreFinalizeFail;
            }
        }
        S_LOCK();
        activeDlId_.clear();
        activeDlLabel_.clear();
        downloading_ = false;
        prepPhase_ = false;
        resDlDone_ = true;
        resDlOk_ = ok;
        resDlVolId_ = vol.id;
        resToast_ = ok ? (std::string(i18n::kStoreDownloadedPrefix) + filename) : err;
        resToastBad_ = !ok;
        S_UNLOCK();
        hasResult_ = true;
        return;
    }
    std::string h;
    int p;
    S_LOCK();
    h = host_;
    p = port_;
    S_UNLOCK();

    downloading_ = true;
    prepPhase_ = true;
    cancelDl_ = false;
    dlDone_ = 0;
    dlTotal_ = vol.size;
    prepDone_ = 0;
    prepTotal_ = std::max(1, vol.pages);

    std::string err;
    std::string folder = cleanName(vol.folder);
    std::string filename = cleanName(vol.filename);
    bool ready = false;

    double startMs = plat::nowMs();
    while (!cancelDl_.load()) {
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        if (!net::httpGet(h, p, "/prepare/" + vol.id, body, hdr, status, err, 10000, 16384)) {
            break;
        }
        std::string text(body.begin(), body.end());
        if (text.rfind("READY", 0) == 0) {
            uint64_t sz = strtoull(text.c_str() + 5, nullptr, 10);
            if (sz) dlTotal_ = sz;
            std::vector<std::string> lines;
            parseLines(body, lines);
            for (const auto& l : lines) {
                if (l.rfind("folder=", 0) == 0) folder = cleanName(unescapeField(l.substr(7)));
                if (l.rfind("filename=", 0) == 0) filename = cleanName(unescapeField(l.substr(9)));
            }
            ready = true;
            break;
        } else if (text.rfind("BUSY", 0) == 0) {
            int d = 0, t = 1;
            sscanf(text.c_str() + 4, "%d %d", &d, &t);
            prepDone_ = d;
            prepTotal_ = std::max(1, t);
            if (plat::nowMs() - startMs > 480000.0) {
                err = i18n::kStorePrepTimeout;
                break;
            }
#ifdef __3DS__
            svcSleepThread(250000000LL);
#endif
            continue;
        } else {
            err = text.size() > 4 ? text.substr(4) : i18n::kStorePrepError;
            while (!err.empty() && (err.back() == '\n' || err.back() == '\r')) err.pop_back();
            break;
        }
    }
    if (cancelDl_.load()) err = i18n::kStoreDlCancelled;

    bool ok = false;
    if (ready && !cancelDl_.load()) {
        prepPhase_ = false;
        std::string dir = plat::kMangaDir;
        if (!folder.empty()) {
            dir += "/" + folder;
            mkdir(dir.c_str(), 0777);
        }
        if (filename.empty()) filename = "manga.cbz";
        std::string finalPath = dir + "/" + filename;
        std::string tmpPath = finalPath + ".part";
        std::map<std::string, std::string> hdr;
        ok = net::httpDownloadFile(h, p, "/download/" + vol.id, tmpPath, dlDone_, dlTotal_,
                                   cancelDl_, hdr, err, 20000);
        if (ok) {
            remove(finalPath.c_str());
            if (rename(tmpPath.c_str(), finalPath.c_str()) != 0) {
                remove(tmpPath.c_str());
                ok = false;
                err = i18n::kStoreFinalizeFail;
            }
        }
    }

    S_LOCK();
    activeDlId_.clear();
    activeDlLabel_.clear();
    downloading_ = false;
    prepPhase_ = false;
    resDlDone_ = true;
    resDlOk_ = ok;
    resDlVolId_ = vol.id;
    resToast_ = ok ? (std::string(i18n::kStoreDownloadedPrefix) + filename) : err;
    resToastBad_ = !ok;
    S_UNLOCK();
    hasResult_ = true;
}

const char* Store::nhModeLabel() const {
    if (nhMode_ == NhMode::PcOnly) return i18n::kStoreNhPcOnly;
    if (nhMode_ == NhMode::DirectOnly) return i18n::kStoreNhDirectOnly;
    return i18n::kStoreNhAuto;
}

void Store::switchNhBackend(bool toPc, bool showToast, const std::string& reason) {
    nhUsePc_ = toPc;
    items_.clear();
    vols_.clear();
    covers_.clear();
    coverOrder_.clear();
    coverId_.clear();
    oldCoverId_.clear();
    inDetail_ = false;
    sel_ = first_ = savedSel_ = savedFirst_ = 0;
    page_ = 1;
    hasNext_ = false;
    loadingMore_ = false;
    errText_.clear();
#ifdef __3DS__
    S_LOCK();
    pendingCover_.clear();
    pendingCoverPrefetch_.clear();
    nhCoverUrls_.clear();
    S_UNLOCK();
#endif
    if (toPc) {
        if (showToast) app.toast(reason.empty() ? std::string(i18n::kStoreNhPcActive) : reason, App::kGood);
        startCatalog(false);
    } else {
        connected_ = true;
        if (showToast) app.toast(reason.empty() ? std::string(i18n::kStoreNhSwitchDirect) : reason, App::kQuiet);
        startCatalog(false);
    }
}

void Store::cycleNhMode() {
    nhMode_ = (NhMode)(((int)nhMode_ + 1) % 3);
    saveStoreCfg(host_, port_, nhMode_);
    app.sound.play(Sfx::Toggle);
    if (nhMode_ == NhMode::DirectOnly) {
        switchNhBackend(false, true, std::string(i18n::kStoreModePrefix) + i18n::kStoreNhDirectOnly);
    } else if (nhMode_ == NhMode::PcOnly) {
        nhUsePc_ = true;
        startConnect(host_.empty());
        app.toast(std::string(i18n::kStoreModePrefix) + i18n::kStoreNhPcOnly, App::kQuiet);
    } else {
        nhUsePc_ = false;
        startConnect(host_.empty());
        app.toast(std::string(i18n::kStoreModePrefix) + i18n::kStoreNhAuto, App::kQuiet);
    }
}

void Store::startConnect(bool forceDiscover, const std::string& manualHost, int manualPort) {
    connected_ = false;
    errText_.clear();
    statusText_ = forceDiscover ? i18n::kStoreFindingPcWifi : i18n::kStoreConnectingPc;
    JobReq r;
    r.kind = JobKind::Connect;
    r.forceDiscover = forceDiscover;
    r.fastProbe = nhentaiOnly_ && nhMode_ == NhMode::Auto && manualHost.empty();
    r.manualHost = manualHost;
    r.manualPort = manualPort;
    enqueue(r);
}

void Store::loadSdCatalog() {
    page_ = 1;
    hasNext_ = false;
    loadingMore_ = false;
    errText_.clear();
    std::string ql;
    for (unsigned char c : query_) ql += (char)tolower(c);

    std::vector<Item> sd = listFolder(plat::kMangaDir);
    std::vector<StoreItem> out;
    out.reserve(sd.size());
    for (const auto& entry : sd) {
        if (entry.folder) {
            std::string nl;
            for (unsigned char ch : entry.name) nl += (char)tolower(ch);
            if (nl == "nhentai") continue;
        }
        StoreItem it;
        it.id = "sd:" + entry.path;
        it.title = entry.name;
        it.source = "SD";
        it.sdFolder = entry.folder;
        it.sdKey = entry.key;
        it.sdPath = entry.path;
        it.sdCoverPath = entry.coverPath;
        it.hasCover = !entry.coverPath.empty();

        if (!entry.coverPath.empty()) {
            Cbz book;
            std::string err;
            std::vector<uint8_t> infoRaw;
            if (book.open(entry.coverPath, err) && book.readInfo(infoRaw) && !infoRaw.empty()) {
                std::string xml(infoRaw.begin(), infoRaw.end());
                it.genres = xmlTag(xml, "Genre");
                it.desc = xmlTag(xml, "Summary");
                it.status = xmlTag(xml, "Status");
                it.lang = xmlTag(xml, "LanguageISO");
                for (char& ch : it.lang) ch = (char)toupper((unsigned char)ch);
            }
        }
        if (entry.folder) {
            it.info = entry.books ? countText(entry.books, i18n::kVolumeOne, i18n::kVolumeMany) : i18n::kStoreEmpty;
            if (it.desc.empty())
                it.desc = i18n::storeSdFolderDesc(it.info);
        } else {
            it.info = sizeText(entry.size);
            if (it.desc.empty())
                it.desc = i18n::storeSdFileDesc(it.info);
        }
        if (it.lang.empty()) it.lang = "SD";
        if (!containsLower(it.title, ql) && !containsLower(it.genres, ql) && !containsLower(it.desc, ql))
            continue;
        out.push_back(std::move(it));
    }
    items_ = std::move(out);
    sel_ = first_ = 0;
    statusText_ = std::to_string(items_.size()) + i18n::kStoreInstalledSuffix;
    syncCoverCache();
}

void Store::openSdItem(const StoreItem& it) {
    if (!it.sdFolder) {
        app.worker.clearQueue();
        app.push(makeReader(app, it.sdPath, it.sdKey));
        return;
    }
    detailItem_ = it;
    vols_.clear();
    for (const auto& entry : listFolder(it.sdPath)) {
        if (entry.folder) continue;
        StoreVol v;
        v.id = "sdv:" + entry.path;
        v.label = entry.name;
        v.folder = it.title;
        v.filename = baseName(entry.path);
        v.size = entry.size;
        v.existsOnSd = true;
        v.localSd = true;
        v.sdKey = entry.key;
        v.sdPath = entry.path;
        vols_.push_back(std::move(v));
    }
    savedSel_ = sel_;
    savedFirst_ = first_;
    sel_ = first_ = 0;
    inDetail_ = true;
    statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
}

void Store::startCatalog(bool append) {
    if (!nhentaiOnly_ && src_ == 0) {
        loadSdCatalog();
        return;
    }
    if (!nhentaiOnly_ && !connected_) {
        startConnect(host_.empty());
        return;
    }
    if (nhentaiOnly_ && nhUsePc_ && !connected_) {
        startConnect(host_.empty());
        return;
    }
    if (append) {
        if (loadingMore_ || !hasNext_ || items_.size() >= 2000) return;
        loadingMore_ = true;
        statusText_ = i18n::storeLoadingPageStatus(page_ + 1);
    } else {
        page_ = 1;
        hasNext_ = false;
        loadingMore_ = false;
        statusText_ = query_.empty() ? std::string(i18n::kStoreLoadingCatalog) : (std::string(i18n::kStoreSearchingPrefix) + query_);
    }
    JobReq r;
    r.kind = JobKind::Catalog;
    r.src = src_;
    r.directNh = useDirectNh();
    r.query = query_;
    r.page = append ? (page_ + 1) : 1;
    r.append = append;
    enqueue(r);
}

int Store::listCount() const {
    if (inDetail_) return (int)vols_.size();
    return (int)items_.size() + ((hasNext_ || loadingMore_) && !items_.empty() ? 1 : 0);
}

void Store::maybeLoadMore() {
    if (inDetail_ || !hasNext_ || loadingMore_ || items_.empty() || items_.size() >= 2000) return;
    if (sel_ >= (int)items_.size() - 2 || first_ + kRows >= (int)items_.size()) {
        startCatalog(true);
    }
}

void Store::startOpenItem() {
    const StoreItem* it = currentItem();
    if (!it) return;
    if (it->source == "SD") {
        openSdItem(*it);
        return;
    }
    if (!connected_) return;
    detailItem_ = *it;
    vols_.clear();
    savedSel_ = sel_;
    savedFirst_ = first_;
    sel_ = first_ = 0;
    inDetail_ = true;
    statusText_ = i18n::kStoreLoadingVols;
    JobReq r;
    r.kind = JobKind::Item;
    r.itemId = it->id;
    enqueue(r);
}

void Store::startDownload(const StoreVol& vol) {
    if (!connected_) return;
#ifdef __3DS__
    bool dup = false;
    bool alreadyBusy = false;
    size_t qsize = 0;
    S_LOCK();
    if (activeDlId_ == vol.id) dup = true;
    for (const auto& q : dlQueue_)
        if (q.id == vol.id) dup = true;
    alreadyBusy = downloading_.load() || !activeDlId_.empty();
    if (!dup) {
        dlQueue_.push_back(vol);
        qsize = dlQueue_.size();
        if (alreadyBusy && !vol.directNh) pendingPrefetch_.push_back(vol.id);
    }
    S_UNLOCK();
    if (dup) {
        app.toast(i18n::kStoreAlreadyQueued, App::kQuiet);
        return;
    }
    LightEvent_Signal(&dlWake_);
    if (alreadyBusy) {
        if (!vol.directNh) LightEvent_Signal(&wake_);
        app.toast(vol.directNh ? i18n::storeQueuedDirect(qsize, vol.label)
                               : i18n::storeQueuedPc(qsize),
                  App::kGood);
    } else {
        app.toast(std::string(i18n::kStoreDlStartedPrefix) + vol.label, App::kGood);
    }
#else
    (void)vol;
    app.toast(i18n::kStoreDlOnly3ds, App::kProblem);
#endif
}

void Store::requestCover(const StoreItem& it) {
    if (it.source == "SD") {
        if (it.hasCover && !it.sdCoverPath.empty()) app.worker.cover(it.sdKey, it.sdCoverPath);
        return;
    }
    if (!it.hasCover || !connected_ || it.id.empty()) return;
    if (covers_.count(it.id)) return;
#ifdef __3DS__
    S_LOCK();
    pendingCover_ = it.id;
    S_UNLOCK();
    LightEvent_Signal(&wake_);
#endif
}

void Store::syncCoverCache() {
    const StoreItem* it = currentItem();
    if (!it) return;
    if (it->id != coverId_) {
        oldCoverId_ = coverId_;
        coverId_ = it->id;
        wipe_ = 0.f;
        requestCover(*it);
#ifdef __3DS__
        if (useDirectNh() && !inDetail_ && connected_) {
            S_LOCK();
            pendingCoverPrefetch_.clear();
            for (int off = 1; off <= 2; off++) {
                int idx = sel_ + off;
                if (idx >= 0 && idx < (int)items_.size()) {
                    const StoreItem& nx = items_[idx];
                    if (nx.hasCover && !nx.id.empty() && !covers_.count(nx.id)) {
                        pendingCoverPrefetch_.push_back(nx.id);
                    }
                }
            }
            S_UNLOCK();
            LightEvent_Signal(&wake_);
        }
#endif
    }
}

void Store::refreshSdFlags() {
    for (auto& v : vols_) {
        std::string f = cleanName(v.folder), fn = cleanName(v.filename);
        std::string path = std::string(plat::kMangaDir) + "/" + (f.empty() ? "" : f + "/") + fn;
        v.existsOnSd = !fn.empty() && exists(path);
    }
}

const StoreItem* Store::currentItem() const {
    if (inDetail_) return &detailItem_;
    if (items_.empty() || sel_ < 0 || sel_ >= (int)items_.size()) return nullptr;
    return &items_[sel_];
}

Color Store::sourceColor(const std::string& src) const {
    const Theme& t = app.theme();
    if (nhentaiOnly_) return {186, 98, 245};
    if (src == "MangaWorld") return t.accent;
    if (src == "MangaDex") return {79, 170, 224};
    if (src == "nHentai") return {210, 125, 255};
    return t.misprint;
}

void Store::openSearch() {
    std::string out;
    if (!plat::askText(i18n::kStoreSearchPrompt, query_, out)) return;
    query_ = out;
    inDetail_ = false;
    startCatalog();
}

void Store::enterManualIp() {
    std::string init = host_.empty() ? "192.168.1." : (host_ + ":" + std::to_string(port_));
    std::string out;
    if (!plat::askText(i18n::kStoreIpPrompt, init, out)) return;
    std::string h = out;
    int p = kDefaultPort;
    size_t col = out.rfind(':');
    if (col != std::string::npos) {
        h = out.substr(0, col);
        int parsed = atoi(out.substr(col + 1).c_str());
        if (parsed > 0 && parsed < 65536) p = parsed;
    }
    inDetail_ = false;
    startConnect(false, h, p);
}

void Store::openServerMenu() {
    std::string note;
    if (nhentaiOnly_) {
        note = std::string(nhModeLabel()) + " \xc2\xb7 " +
               (nhUsePc_ ? ("PC " + host_ + ":" + std::to_string(port_))
                         : std::string(i18n::kStoreDirectNote));
    } else {
        note = connected_ ? (std::string(i18n::kStoreConnectedToPrefix) + host_ + ":" + std::to_string(port_))
                          : std::string(i18n::kStoreStartServerHint);
    }
    std::vector<Sheet::Row> rows;
    bool hasDl = false;
    S_LOCK();
    hasDl = downloading_.load() || !dlQueue_.empty();
    S_UNLOCK();
    if (hasDl) {
        rows.push_back({i18n::kStoreCancelDl, [this] {
                            S_LOCK();
                            dlQueue_.clear();
                            pendingPrefetch_.clear();
                            S_UNLOCK();
                            cancelDl_ = true;
                            app.sound.play(Sfx::Back);
                            app.toast(i18n::kStoreDlCancelled);
                        }, nullptr});
    }
    if (nhentaiOnly_) {
        rows.push_back({i18n::kStoreSearchCodeTag, [this] { openSearch(); }, nullptr});
        rows.push_back({std::string(i18n::kStoreModePrefix) + nhModeLabel(), [this] { cycleNhMode(); }, nullptr});
        if (nhMode_ != NhMode::DirectOnly) {
            rows.push_back({i18n::kStoreDetectPcWifi, [this] {
                                inDetail_ = false;
                                nhUsePc_ = true;
                                startConnect(true);
                            }, nullptr});
            rows.push_back({i18n::kStoreEnterIpPort, [this] { enterManualIp(); }, nullptr});
        }
        rows.push_back({i18n::kStoreReloadRecent, [this] { inDetail_ = false; query_.clear(); startCatalog(); }, nullptr});
        rows.push_back({i18n::kSettings, [this] { app.push(makeSettings(app)); }, nullptr});
        app.push(new Sheet(app, i18n::kStoreExtraSheetTitle, note, rows));
        return;
    }
    rows.push_back({i18n::kStoreDetectPcWifi, [this] { inDetail_ = false; startConnect(true); }, nullptr});
    rows.push_back({i18n::kStoreEnterIpPort, [this] { enterManualIp(); }, nullptr});
    rows.push_back({i18n::kStoreReloadCatalog, [this] { inDetail_ = false; query_.clear(); startCatalog(); }, nullptr});
    rows.push_back({i18n::kSettings, [this] { app.push(makeSettings(app)); }, nullptr});
    app.push(new Sheet(app, i18n::kStoreServerSheetTitle, note, rows));
}

void Store::back() {
    if (inDetail_) {
        app.sound.play(Sfx::Back);
        inDetail_ = false;
        sel_ = savedSel_;
        first_ = savedFirst_;
        syncCoverCache();
        return;
    }
    bool hasDl = false;
    S_LOCK();
    hasDl = downloading_.load() || !dlQueue_.empty();
    S_UNLOCK();
    if (hasDl) {
        app.sound.play(Sfx::Open);
        app.push(new Sheet(app, i18n::kStoreDlInProgressTitle, i18n::kStoreDlLeaveNote,
                           {{i18n::kStoreExitCancel, [this] { app.pop(); }, nullptr},
                            {i18n::kStoreStay, nullptr, nullptr}}));
        return;
    }
    app.sound.play(Sfx::Back);
    app.pop();
}

int Store::touch(const Input& in) {
    if (in.touch) {
        if (!touching_) {
            touching_ = true;
            dragged_ = false;
            startX_ = in.tx;
            startY_ = lastY_ = in.ty;
        }
        if (startY_ >= kListY && startY_ < kFootY && abs(in.ty - startY_) > 8) {
            dragged_ = true;
            int total = listCount();
            int maxFirst = std::max(0, total - kRows);
            if (in.ty - lastY_ > 20 && first_ > 0) {
                first_--;
                lastY_ = in.ty;
                return kBottom;
            }
            if (lastY_ - in.ty > 20 && first_ < maxFirst) {
                first_++;
                lastY_ = in.ty;
                maybeLoadMore();
                return kBottom;
            }
        }
        return kNothing;
    }
    if (!touching_) return kNothing;
    touching_ = false;
    if (dragged_) return kNothing;

    if (startY_ >= kFootY) {
        if (startX_ < 107) {
            app.sound.play(Sfx::Open);
            openSearch();
        } else if (startX_ < 213) {
            app.sound.play(Sfx::Open);
            openServerMenu();
        } else {
            back();
        }
        return kBoth;
    }
    if (!nhentaiOnly_ && !inDetail_ && startY_ >= kTabsY && startY_ < kTabsY + kTabsH) {
        int tab = std::min(3, std::max(0, startX_ / 80));
        if (tab != src_) {
            src_ = tab;
            app.sound.play(Sfx::Toggle);
            startCatalog();
            return kBoth;
        }
        return kNothing;
    }
    if (startY_ >= kListY && startY_ < kFootY) {
        int idx = first_ + (startY_ - kListY) / kRowH;
        int total = listCount();
        if (idx >= 0 && idx < total) {
            if (!inDetail_ && idx == (int)items_.size()) {
                app.sound.play(Sfx::Open);
                startCatalog(true);
                return kBoth;
            }
            if (idx == sel_) {
                app.sound.play(Sfx::Open);
                if (inDetail_) {
                    StoreVol v = vols_[sel_];
                    if (v.localSd) {
                        app.worker.clearQueue();
                        app.push(makeReader(app, v.sdPath, v.sdKey));
                    } else if (v.existsOnSd) {
                        app.push(new Sheet(app, v.label, i18n::kStoreExistsOnSdNote,
                                           {{i18n::kStoreRedownload, [this, v] { startDownload(v); }, nullptr},
                                            {i18n::kCancel, nullptr, nullptr}}));
                    } else {
                        startDownload(v);
                    }
                } else {
                    startOpenItem();
                }
            } else {
                sel_ = idx;
                app.sound.play(Sfx::Move);
                if (!inDetail_) syncCoverCache();
            }
            return kBoth;
        }
    }
    return kNothing;
}

int Store::update(const Input& in) {
    int dirty = kNothing;

    // Drain async results from the network thread.
    if (hasResult_.exchange(false)) {
        bool cDone, cOk, catDone, catAppend, catHasNext, itDone, covDone, dlDone, dlOk, tBad;
        std::string h, err, st, toast, covId, dlVid;
        int p = kDefaultPort, catPage = 1;
        std::vector<StoreItem> newItems;
        StoreItem newDetail;
        std::vector<StoreVol> newVols;
        CoverImg newCov;

        S_LOCK();
        cDone = resConnDone_; resConnDone_ = false; cOk = resConnOk_;
        h = resHost_; p = resPort_; err = resErr_; st = resStatus_;
        toast = resToast_; resToast_.clear(); tBad = resToastBad_;
        catDone = resCatDone_; resCatDone_ = false;
        catAppend = resCatAppend_; catPage = resCatPage_; catHasNext = resCatHasNext_;
        if (catDone) newItems.swap(resItems_);
        itDone = resItemDone_; resItemDone_ = false;
        if (itDone) { newDetail = std::move(resDetail_); newVols.swap(resVols_); }
        covDone = resCoverDone_; resCoverDone_ = false;
        if (covDone) { covId = resCoverId_; newCov = std::move(resCover_); }
        dlDone = resDlDone_; resDlDone_ = false; dlOk = resDlOk_; dlVid = resDlVolId_;
        S_UNLOCK();

        if (!toast.empty()) app.toast(toast, tBad ? App::kProblem : App::kGood);
        if (cDone) {
            if (nhentaiOnly_) {
                if (cOk) {
                    host_ = h;
                    port_ = p;
                    connected_ = true;
                    errText_.clear();
                    statusText_ = "PC " + h;
                    switchNhBackend(true, true, std::string(i18n::kStoreConnectedPcPrefix) + h);
                } else if (nhMode_ == NhMode::Auto) {
                    connected_ = true;
                    switchNhBackend(false, true, i18n::kStorePcOfflineDirect);
                } else {
                    connected_ = false;
                    nhUsePc_ = true;
                    errText_ = err;
                    statusText_ = i18n::kStorePcOffline;
                }
            } else {
                connected_ = cOk;
                errText_ = err;
                if (src_ != 0) statusText_ = st;
                if (cOk) {
                    host_ = h;
                    port_ = p;
                    if (src_ != 0) startCatalog(false);
                }
            }
            dirty |= kBoth;
        }
        if (catDone) {
            loadingMore_ = false;
            if (err.empty()) {
                page_ = catPage;
                hasNext_ = catHasNext && items_.size() < 2000;
                if (catAppend) {
                    std::map<std::string, bool> seen;
                    for (const auto& ex : items_) seen[ex.id] = true;
                    int added = 0;
                    for (auto& ni : newItems) {
                        if (!seen.count(ni.id) && items_.size() < 2000) {
                            seen[ni.id] = true;
                            items_.push_back(std::move(ni));
                            added++;
                        }
                    }
                    if (added == 0 && !newItems.empty()) hasNext_ = false;
                    if (sel_ >= (int)items_.size()) sel_ = std::max(0, (int)items_.size() - 1);
                } else {
                    items_ = std::move(newItems);
                    sel_ = first_ = 0;
                }
                std::string countLabel = std::to_string(items_.size()) + (hasNext_ ? "+" : "");
                std::string prefix = nhentaiOnly_ ? (nhUsePc_ ? ("PC " + host_) : std::string(i18n::kStoreDirectTag)) : host_;
                statusText_ = query_.empty() ? (prefix + " \xc2\xb7 " + countLabel)
                                             : ("\"" + query_ + "\" \xc2\xb7 " + countLabel);
                errText_.clear();
                syncCoverCache();
            } else if (nhentaiOnly_ && nhUsePc_ && nhMode_ == NhMode::Auto) {
                switchNhBackend(false, true, i18n::kStorePcDroppedDirect);
            } else {
                if (!catAppend) errText_ = err;
                statusText_ = catAppend ? (host_ + " \xc2\xb7 " + std::to_string(items_.size())) : std::string(i18n::kStoreError);
            }
            dirty |= kBoth;
        }
        if (itDone) {
            if (!newDetail.id.empty()) {
                detailItem_ = std::move(newDetail);
                vols_ = std::move(newVols);
                sel_ = first_ = 0;
                statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
                if (detailItem_.hasCover && !covers_.count(detailItem_.id)) requestCover(detailItem_);
            } else {
                statusText_ = i18n::kStoreLoadError;
            }
            dirty |= kBoth;
        }
        if (covDone && !covId.empty()) {
            covers_[covId] = std::move(newCov);
            coverOrder_.remove(covId);
            coverOrder_.push_back(covId);
            while (coverOrder_.size() > kMaxCoverCache) {
                std::string old = coverOrder_.front();
                coverOrder_.pop_front();
                if (old != coverId_) covers_.erase(old);
            }
            if (covId == coverId_) {
                wipe_ = 0.f;
                dirty |= kTop;
            }
#ifdef __3DS__
            bool moreCov = false;
            S_LOCK();
            moreCov = !pendingCover_.empty() || !pendingCoverPrefetch_.empty();
            S_UNLOCK();
            if (moreCov) LightEvent_Signal(&wake_);
#endif
        }
        if (dlDone) {
            if (dlOk) {
                if (!nhentaiOnly_ && src_ == 0 && !inDetail_) loadSdCatalog();
                else refreshSdFlags();
            }
            dirty |= kBoth;
        }
    }

    if (downloading_.load()) {
        uint64_t cur = dlDone_.load();
        int pr = prepDone_.load();
        if (cur != lastDlShown_ || pr != lastPrepShown_) {
            lastDlShown_ = cur;
            lastPrepShown_ = pr;
            dirty |= kBottom;
        }
    }

    if (in.down & kB) {
        back();
        return kBoth;
    }
    if (in.down & kX) {
        app.sound.play(Sfx::Open);
        openSearch();
        return kBoth;
    }
    if (in.down & kY) {
        app.sound.play(Sfx::Open);
        openServerMenu();
        return kBoth;
    }
    if (in.down & kStart) {
        app.sound.play(Sfx::Open);
        app.push(makeSettings(app));
        return kBoth;
    }
    if (!nhentaiOnly_ && !inDetail_ && (in.down & (kL | kR))) {
        src_ = (src_ + ((in.down & kR) ? 1 : 3)) % 4;
        app.sound.play(Sfx::Toggle);
        startCatalog();
        return kBoth;
    }

    int total = listCount();
    if (in.down & kA && total > 0 && (connected_ || src_ == 0 || (inDetail_ && detailItem_.source == "SD"))) {
        app.sound.play(Sfx::Open);
        if (!inDetail_ && sel_ == (int)items_.size()) {
            startCatalog(true);
        } else if (inDetail_) {
            StoreVol v = vols_[sel_];
            if (v.localSd) {
                app.worker.clearQueue();
                app.push(makeReader(app, v.sdPath, v.sdKey));
            } else if (v.existsOnSd) {
                app.push(new Sheet(app, v.label, i18n::kStoreExistsOnSdNote,
                                   {{i18n::kStoreRedownload, [this, v] { startDownload(v); }, nullptr},
                                    {i18n::kCancel, nullptr, nullptr}}));
            } else {
                startDownload(v);
            }
        } else {
            startOpenItem();
        }
        return kBoth;
    }

    if (total > 0) {
        int old = sel_;
        if (in.repeat & kDown) sel_ = std::min(total - 1, sel_ + 1);
        if (in.repeat & kUp) sel_ = std::max(0, sel_ - 1);
        if (sel_ < first_) first_ = sel_;
        if (sel_ >= first_ + kRows) first_ = sel_ - kRows + 1;
        if (sel_ != old) {
            app.sound.play(Sfx::Move);
            if (!inDetail_) {
                syncCoverCache();
                maybeLoadMore();
            }
            dirty |= kBoth;
        }
    }

    dirty |= touch(in);
    if (wipe_ < 1.f && app.ease(wipe_, 1.f, 0.25f)) dirty |= kTop;
    return dirty;
}

void Store::drawTop(Canvas& top) {
    const Theme& t = app.theme();
    const int season = activeSeason(app.settings.storeSeason);
    const Color seasonal = seasonAccent(season);
    top.fill({0, 0, 400, 240}, t.bg);
    top.halftone({190, 90, 210, 150}, t.tone);
    if (!nhentaiOnly_) drawSeasonDecor(top, season, kPanel + 6, 400);

    const StoreItem* it = currentItem();
    const int x = kPanel + 16, w = 400 - x - 10;

    if (!it) {
        const std::vector<uint16_t>& art = nhentaiOnly_ ? nhentaiArt565() : seasonArt565(season);
        if (art.size() == (size_t)kCoverW * kCoverH) {
            top.slantImage(kPanel, kCoverW, kCoverH, art.data());
        } else {
            top.slantFill(0, kPanel, t.tone);
        }
        top.slantFill(kPanel, kPanel + 5, nhentaiOnly_ ? Color{186, 98, 245} : seasonal);
        bool onMore = !inDetail_ && !items_.empty() && sel_ == (int)items_.size();
        std::string head = onMore ? i18n::kStoreHeadMore
                                  : (nhentaiOnly_ ? i18n::kStoreHeadExtra : (connected_ ? i18n::kStoreHeadEmpty : i18n::kStoreHeadWifi));
        top.text(titleFont, x, 34, head, t.text);
        std::string msg = onMore
                              ? (loadingMore_
                                     ? i18n::storeLoadingPageTop(page_ + 1)
                                     : i18n::storeLoadedMorePrompt(items_.size(), page_ + 1))
                              : (!errText_.empty()
                                     ? (nhentaiOnly_ ? (errText_ + i18n::kStoreRetryHintSuffix)
                                                     : (errText_ + i18n::kStoreServerHintSuffix))
                                     : (nhentaiOnly_ ? std::string(i18n::kStoreNhConnectingMsg)
                                                     : (connected_ ? std::string(i18n::kStoreSearchOrFilterMsg)
                                                                   : std::string(i18n::kStoreSearchingPcMsg))));
        int y = 72;
        for (const auto& l : wrapText(bodyFont, msg, w, 7)) {
            top.text(bodyFont, x, y, l, t.dim);
            y += 19;
        }
        if (!nhentaiOnly_) {
            top.text(bodyFont, x - 4, 214, std::string(i18n::kSeasonPrefix) + seasonName(season), seasonal);
        }
        return;
    }

    auto drawCover = [&](const std::string& cid, int edge) {
        if (it->source == "SD" && cid == it->id && !it->sdCoverPath.empty()) {
            const Cover* c = app.worker.cover(it->sdKey, it->sdCoverPath);
            if (c && !c->bad && c->pixels.size() == (size_t)kCoverW * kCoverH) {
                top.slantImage(edge, kCoverW, kCoverH, c->pixels.data());
                return;
            }
        }
        auto cit = covers_.find(cid);
        if (cit != covers_.end() && cit->second.ok && cit->second.pixels.size() == (size_t)kCoverW * kCoverH) {
            top.slantImage(edge, kCoverW, kCoverH, cit->second.pixels.data());
        } else {
            top.slantFill(0, edge, t.tone);
            top.clip({0, 0, std::max(0, edge), 240});
            const std::string& name = it->title;
            size_t n = 1;
            while (n < name.size() && ((unsigned char)name[n] & 0xc0) == 0x80) n++;
            std::string first = name.empty() ? "?" : name.substr(0, n);
            const Font& f = titleFor(first);
            top.text(f, (kPanel - textWidth(f, first)) / 2 - 4, 100, first, t.dim);
            top.unclip();
        }
    };
    if (wipe_ < 1.f && !oldCoverId_.empty()) drawCover(oldCoverId_, kPanel);
    int edge = (int)(kPanel * wipe_);
    if (wipe_ > 0.f) drawCover(it->id, edge);
    if (wipe_ > 0.f && wipe_ < 1.f) top.slantFill(edge, edge + 5, t.accent);
    top.slantFill(kPanel, kPanel + 5, sourceColor(it->source));

    // Nome (title)
    int y = 12;
    const Font& tf = titleFor(it->title);
    for (const auto& l : wrapText(tf, it->title, w, 2)) {
        top.text(tf, x, y, l, t.text);
        y += 24;
    }

    // Generi (genres)
    if (!it->genres.empty()) {
        y += 2;
        for (const auto& l : wrapText(bodyFont, it->genres, w, 2)) {
            top.text(bodyFont, x, y, l, t.accent);
            y += 16;
        }
    }

    // Descrizione (description)
    y += 4;
    int maxDescLines = std::max(2, (206 - y) / 16);
    std::string desc = it->desc.empty() ? std::string(i18n::kStoreNoDesc) : it->desc;
    for (const auto& l : wrapText(bodyFont, desc, w, maxDescLines)) {
        top.text(bodyFont, x, y, l, t.dim);
        y += 16;
    }

    // Bottom info strip (source + lang + status/info)
    std::string meta = it->source;
    if (!it->lang.empty()) meta += " \xc2\xb7 " + it->lang;
    if (!it->info.empty()) meta += " \xc2\xb7 " + it->info;
    else if (!it->status.empty()) meta += " \xc2\xb7 " + it->status;
    top.text(bodyFont, x - 4, 214, fitText(bodyFont, meta, w + 4), t.text);
}

void Store::drawDownloadBar(Canvas& c) {
    const Theme& t = app.theme();
    std::string label;
    size_t queued = 0;
    S_LOCK();
    label = activeDlLabel_;
    queued = dlQueue_.size();
    S_UNLOCK();

    bool prep = prepPhase_.load();
    uint64_t done = prep ? (uint64_t)prepDone_.load() : dlDone_.load();
    uint64_t total = prep ? (uint64_t)std::max(1, prepTotal_.load()) : dlTotal_.load();
    bool directBar = useDirectNh();
    std::string prog = prep ? ((directBar ? std::string(i18n::kStoreDlBarPagePrefix) : std::string("PC ")) + std::to_string(done) + "/" + std::to_string(total) + (directBar ? "" : "p"))
                            : (total ? (sizeText(done) + "/" + sizeText(total)) : sizeText(done));
    if (queued > 0) prog += " (+" + std::to_string(queued) + ")";
    std::string left = label.empty() ? std::string(i18n::kStoreDlBarFallback) : label;

    c.fill({0, 0, 320, 21}, t.raised);
    int pw = textWidth(bodyFont, prog);
    c.text(bodyFont, 10, 1, fitText(bodyFont, left, std::max(70, 296 - pw)), t.text);
    c.text(bodyFont, 310 - pw, 1, prog, t.accent);
    c.fill({0, 21, 320, 3}, t.tone);
    int fillW = total > 0 ? (int)std::min<uint64_t>(320, done * 320 / total) : 48;
    c.fill({0, 21, fillW, 3}, t.accent);
}

void Store::drawBottom(Canvas& c) {
    const Theme& t = app.theme();
    c.fill({0, 0, 320, 240}, t.bg);

    // Header (non-blocking download strip takes header only when no toast is shown)
    c.fill({0, 0, 320, 24}, t.raised);
    if (!app.toastText().empty()) {
        if (app.toastIsProblem()) c.fill({0, 0, 320, 24}, t.accent);
        c.text(bodyFont, 10, 2, fitText(bodyFont, app.toastText(), 300),
               app.toastIsProblem() ? Color{255, 255, 255} : t.accent);
    } else if (downloading_.load()) {
        drawDownloadBar(c);
    } else {
        std::string title = inDetail_ ? detailItem_.title
                                      : (nhentaiOnly_ ? ("Extra \xc2\xb7 P." + std::to_string(page_))
                                                      : (src_ == 0 ? std::string(i18n::kStoreHeaderSd) : (std::string(i18n::kStoreHeaderPagePrefix) + std::to_string(page_))));
        int sw = textWidth(bodyFont, statusText_);
        c.text(bodyFont, 10, 2, fitText(bodyFont, title, std::max(80, 296 - sw)), t.text);
        c.text(bodyFont, 310 - sw, 2, statusText_, (connected_ || (!nhentaiOnly_ && src_ == 0)) ? t.dim : t.accent);
    }

    // Source tabs (catalog) or back hint bar (detail)
    c.fill({0, kTabsY, 320, kTabsH}, t.tone);
    if (nhentaiOnly_ && !inDetail_) {
        c.fill({0, kTabsY, 320, kTabsH}, nhUsePc_ ? Color{118, 92, 232} : Color{186, 98, 245});
        std::string bar = nhUsePc_ ? ("nHentai v5  \xc2\xb7  PC " + host_)
                                   : std::string(i18n::kStoreNhBarDirect);
        int lw = textWidth(bodyFont, bar);
        c.text(bodyFont, (320 - lw) / 2, kTabsY + 3, fitText(bodyFont, bar, 304), {255, 255, 255});
    } else if (!inDetail_) {
        for (int i = 0; i < 4; i++) {
            bool on = i == src_;
            int tx = i * 80;
            if (on) c.fill({tx, kTabsY, 80, kTabsH}, t.accent);
            int lw = textWidth(bodyFont, kSrcLabels[i]);
            c.text(bodyFont, tx + (80 - lw) / 2, kTabsY + 3, kSrcLabels[i],
                   on ? Color{255, 255, 255} : kInk);
        }
    } else {
        std::string sub = detailItem_.source + (detailItem_.lang.empty() ? "" : " \xc2\xb7 " + detailItem_.lang);
        c.text(bodyFont, 10, kTabsY + 3, i18n::kStoreBackCatalog, t.accent);
        int sw = textWidth(bodyFont, sub);
        c.text(bodyFont, 310 - sw, kTabsY + 3, sub, kInk);
    }

    // List
    int total = listCount();
    if (total == 0) {
        std::string empty = nhentaiOnly_
                                ? (busy_.load() ? (nhUsePc_ ? std::string(i18n::kStoreEmptyNhPc) : std::string(i18n::kStoreEmptyNhDoh))
                                                : (!errText_.empty() ? errText_ : std::string(i18n::kStoreEmptyNhNone)))
                                : ((src_ == 0 && !inDetail_)
                                       ? std::string(i18n::kStoreEmptySd)
                                       : (busy_.load()
                                              ? std::string(i18n::kStoreEmptyLoading)
                                              : (connected_ ? (inDetail_ ? std::string(i18n::kStoreEmptyChapters)
                                                                         : std::string(i18n::kStoreEmptySearch))
                                                            : std::string(i18n::kStoreEmptyOffline))));
        int y = 96;
        for (const auto& l : wrapText(bodyFont, empty, 280, 4)) {
            int lw = textWidth(bodyFont, l);
            c.text(bodyFont, (320 - lw) / 2, y, l, t.dim);
            y += 18;
        }
    } else {
        for (int i = 0; i < kRows && first_ + i < total; i++) {
            int idx = first_ + i;
            int y = kListY + i * kRowH;
            bool on = idx == sel_;
            if (!inDetail_ && idx == (int)items_.size()) {
                c.fill({8, y, 302, kRowH - 4}, on ? t.accent : t.tone);
                std::string label = loadingMore_
                                        ? i18n::storeLoadingPageRow(page_ + 1)
                                        : i18n::storeLoadMoreRow(page_ + 1);
                int lw = textWidth(bodyFont, label);
                c.text(bodyFont, 8 + (302 - lw) / 2, y + 4, label, on ? Color{255, 255, 255} : kInk);
                continue;
            }
            if (on) {
                c.fill({11, y + 3, 302, kRowH - 4}, t.misprint);
                c.fill({8, y, 302, kRowH - 4}, t.accent);
            } else {
                c.fill({8, y, 302, kRowH - 4}, t.raised);
            }
            if (!inDetail_) {
                const StoreItem& it = items_[idx];
                c.fill({8, y, 5, kRowH - 4}, sourceColor(it.source));
                std::string right = !it.lang.empty() ? it.lang : "";
                int rw = textWidth(bodyFont, right);
                c.text(bodyFont, 18, y + 4, fitText(bodyFont, it.title, 276 - rw),
                       on ? Color{255, 255, 255} : t.text);
                if (rw) c.text(bodyFont, 302 - rw, y + 4, right,
                               on ? Color{255, 255, 255} : t.accent);
            } else {
                const StoreVol& v = vols_[idx];
                std::string right = v.size ? sizeText(v.size) : (v.pages ? (std::to_string(v.pages) + "p") : "");
                if (v.existsOnSd) right = "SD" + (right.empty() ? "" : " \xc2\xb7 " + right);
                int rw = textWidth(bodyFont, right);
                c.text(bodyFont, 18, y + 4, fitText(bodyFont, v.label, 276 - rw),
                       on ? Color{255, 255, 255} : t.text);
                if (rw) c.text(bodyFont, 302 - rw, y + 4, right,
                               on ? Color{255, 255, 255} : (v.existsOnSd ? t.misprint : t.accent));
            }
        }
        if (total > kRows) {
            int track = kRows * kRowH - 4;
            int h = std::max(14, track * kRows / total);
            int y = kListY + (track - h) * first_ / (total - kRows);
            c.fill({315, y, 3, h}, t.dim);
        }
    }

    // Footer
    c.fill({0, kFootY, 320, 30}, t.raised);
    static const char* const keys[3] = {"X", "Y", "B"};
    const char* const names[3] = {i18n::kStoreFootSearch, nhentaiOnly_ ? i18n::kOptions : i18n::kStoreFootServer, i18n::kBack};
    for (int i = 0; i < 3; i++) {
        int x = i * 320 / 3;
        int kw = textWidth(bodyFont, keys[i]), w = kw + 6 + textWidth(bodyFont, names[i]);
        c.text(bodyFont, x + (107 - w) / 2, kFootY + 5, keys[i], t.accent);
        c.text(bodyFont, x + (107 - w) / 2 + kw + 6, kFootY + 5, names[i], t.text);
        if (i)
            for (int k = 0; k < 30; k++) c.fill({x + 1 - k / 10, kFootY + k, 2, 1}, t.bg);
    }
}

void Store::draw(Canvas& top, Canvas& bottom) {
    drawTop(top);
    drawBottom(bottom);
}

}  // namespace

Screen* makeStore(App& app, bool nhentaiOnly) { return new Store(app, nhentaiOnly); }
