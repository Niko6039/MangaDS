// Wi-Fi Store client talking to the companion PC server (store_server/mangads_store_server.py).
// Displays cover photo, title, genres and description on the top screen, catalog/volumes below.
#include "../core/cbz.h"
#include "../core/image.h"
#include "../core/library.h"
#include "../core/net.h"
#include "../core/nh_direct.h"
#include "../core/strutil.h"
#include "../i18n.h"
#include "../worker.h"
#include "app.h"
#include "home_art.h"
#include "store_proto.h"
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

using namespace store_proto;

namespace {
const int kPanel = 168;
const int kTabsY = 24, kTabsH = 24;
const int kListY = 50, kRowH = 32, kRows = 5;
const int kFootY = 210;
const size_t kMaxCoverCache = 10;
const Color kInk = {18, 32, 42};

std::string stripVolDecor(const std::string& s) {
    std::string t = s;
    // Strip leading "[IT] ", "[EN] ", "[FR] "
    if (t.size() >= 5 && t[0] == '[') {
        size_t cl = t.find(']');
        if (cl != std::string::npos && cl <= 6) {
            t = t.substr(cl + 1);
            while (!t.empty() && t.front() == ' ') t.erase(t.begin());
        }
    }
    // Strip trailing " (N cap.)"
    size_t paren = t.rfind(" (");
    if (paren != std::string::npos && t.find("cap.)", paren) != std::string::npos) {
        t = t.substr(0, paren);
    }
    std::string norm;
    for (unsigned char c : t) {
        char lc = (char)tolower(c);
        if (lc == ' ' && (norm.empty() || norm.back() == ' ')) continue;
        norm += lc;
    }
    while (!norm.empty() && norm.back() == ' ') norm.pop_back();
    // Collapse leading zeros on numbers ("01" -> "1", "00" -> "0")
    std::string out;
    out.reserve(norm.size());
    for (size_t i = 0; i < norm.size();) {
        if (isdigit((unsigned char)norm[i])) {
            size_t j = i;
            while (j < norm.size() && isdigit((unsigned char)norm[j])) j++;
            while (i + 1 < j && norm[i] == '0') i++;
            out.append(norm, i, j - i);
            i = j;
        } else {
            out += norm[i++];
        }
    }
    return out;
}

bool isSubPartLabel(const std::string& normLow) {
    return normLow.find("parte") != std::string::npos ||
           normLow.find("part ") != std::string::npos ||
           normLow.find("cap.") != std::string::npos ||
           normLow.find("capitoli") != std::string::npos;
}

std::string extractVolNumber(const std::string& s) {
    std::string low = strutil::toLowerAscii(stripVolDecor(s));
    size_t pos = low.find("volume ");
    size_t skip = 7;
    if (pos == std::string::npos) {
        pos = low.find("vol.");
        skip = 4;
    }
    if (pos == std::string::npos) return "";
    size_t i = pos + skip;
    while (i < low.size() && (low[i] == ' ' || low[i] == '.')) i++;
    std::string num;
    while (i < low.size() && (isdigit((unsigned char)low[i]) || low[i] == '.')) num += low[i++];
    while (num.size() > 1 && num.front() == '0' && num[1] != '.') num.erase(num.begin());
    return num;
}

struct LocalCbzMeta {
    std::string path;
    std::string lowerBase;
    uint64_t key = 0;
    std::string xmlTitle;
    std::string xmlVol;
    std::string xmlSeries;
    std::string xmlWeb;
    std::string xmlNotes;
    std::string xmlLang;
};

LocalCbzMeta readCbzMeta(const std::string& path, uint64_t key = 0) {
    LocalCbzMeta m;
    m.path = path;
    m.lowerBase = strutil::toLowerAscii(baseName(path));
    m.key = key;
    Cbz book;
    std::string err;
    std::vector<uint8_t> infoRaw;
    if (book.open(path, err) && book.readInfo(infoRaw) && !infoRaw.empty()) {
        std::string xml(infoRaw.begin(), infoRaw.end());
        m.xmlTitle = xmlTag(xml, "Title");
        m.xmlVol = xmlTag(xml, "Volume");
        while (m.xmlVol.size() > 1 && m.xmlVol.front() == '0' && m.xmlVol[1] != '.') m.xmlVol.erase(m.xmlVol.begin());
        m.xmlSeries = xmlTag(xml, "Series");
        m.xmlWeb = xmlTag(xml, "Web");
        m.xmlNotes = xmlTag(xml, "Notes");
        m.xmlLang = strutil::toLowerAscii(xmlTag(xml, "LanguageISO"));
    }
    return m;
}

void extractSdSourceMeta(const StoreVol& vol, const StoreItem& detailItem,
                         const std::vector<StoreVol>& allVols,
                         std::string& outWeb, std::string& outSrc,
                         std::string& outSeries, std::string& outLang) {
    LocalCbzMeta primary = readCbzMeta(vol.sdPath, vol.sdKey);
    outWeb = primary.xmlWeb;
    outSrc = primary.xmlNotes;
    outSeries = primary.xmlSeries;
    outLang = primary.xmlLang;
    int extraChecked = 0;
    for (const auto& sv : allVols) {
        if (!sv.localSd || sv.sdPath.empty() || sv.sdPath == vol.sdPath) continue;
        if (!outWeb.empty() && !outSeries.empty()) break;
        if (++extraChecked > 3) break;
        LocalCbzMeta sib = readCbzMeta(sv.sdPath, sv.sdKey);
        if (outWeb.empty()) outWeb = sib.xmlWeb;
        if (outSrc.empty()) outSrc = sib.xmlNotes;
        if (outSeries.empty()) outSeries = sib.xmlSeries;
        if (outLang.empty()) outLang = sib.xmlLang;
    }
    if (outSeries.empty()) outSeries = detailItem.title;
    if (outSeries.empty()) outSeries = vol.label;
    if (outLang == "sd") outLang.clear();
}

void matchSdVolumes(std::vector<StoreVol>& remoteVols, const StoreItem& remoteItem,
                    const std::string& sdOriginPath) {
    std::vector<std::string> dirs;
    std::vector<LocalCbzMeta> locals;
    auto scanDir = [&](const std::string& d) {
        if (d.empty()) return;
        for (const auto& d0 : dirs) if (d0 == d) return;
        dirs.push_back(d);
        for (const auto& e : listFolder(d)) {
            if (!e.folder) locals.push_back(readCbzMeta(e.path, e.key));
        }
    };
    if (!sdOriginPath.empty()) {
        std::string lowP = strutil::toLowerAscii(sdOriginPath);
        if (lowP.size() >= 4 && lowP.compare(lowP.size() - 4, 4, ".cbz") == 0) {
            locals.push_back(readCbzMeta(sdOriginPath, bookKey(sdOriginPath, fileSize(sdOriginPath))));
            scanDir(parentOf(sdOriginPath));
        } else {
            scanDir(sdOriginPath);
        }
    }
    std::string remoteDir = std::string(plat::kMangaDir) + "/" +
                            (!remoteVols.empty() && !remoteVols[0].folder.empty()
                                 ? cleanRelPath(remoteVols[0].folder)
                                 : cleanName(remoteItem.title));
    scanDir(remoteDir);

    for (auto& rv : remoteVols) {
        std::string cleanFn = strutil::toLowerAscii(cleanName(rv.filename));
        std::string rStem = cleanFn;
        if (rStem.size() > 4 && rStem.compare(rStem.size() - 4, 4, ".cbz") == 0) {
            rStem = rStem.substr(0, rStem.size() - 4);
        }
        std::string normLbl = stripVolDecor(rv.label);
        std::string normRemoteStem = stripVolDecor(rStem);
        std::string rVolNum = extractVolNumber(rv.label);
        bool rSub = isSubPartLabel(normLbl);
        for (const auto& loc : locals) {
            std::string locStem = loc.lowerBase;
            if (locStem.size() > 4 && locStem.compare(locStem.size() - 4, 4, ".cbz") == 0) {
                locStem = locStem.substr(0, locStem.size() - 4);
            }
            std::string normLocTitle = stripVolDecor(loc.xmlTitle);
            std::string normLocStem = stripVolDecor(locStem);
            bool lSub = isSubPartLabel(!normLocTitle.empty() ? normLocTitle : normLocStem);
            bool hit = false;
            if (!cleanFn.empty() && loc.lowerBase == cleanFn) hit = true;
            else if (!normLocStem.empty() && !normRemoteStem.empty() && normLocStem == normRemoteStem) hit = true;
            else if (!normLocTitle.empty() && normLocTitle == normLbl) hit = true;
            else if (!rSub && !lSub && !rVolNum.empty()) {
                std::string lVolNum = !loc.xmlVol.empty() ? loc.xmlVol
                                                          : extractVolNumber(!loc.xmlTitle.empty() ? loc.xmlTitle : locStem);
                if (!lVolNum.empty() && lVolNum == rVolNum) hit = true;
            }
            if (hit) {
                rv.existsOnSd = true;
                rv.sdPath = loc.path;
                rv.sdKey = loc.key;
                break;
            }
        }
    }
}

std::string compactMissingPreview(const std::vector<StoreVol>& missing) {
    std::string out;
    size_t lim = std::min<size_t>(missing.size(), 3);
    for (size_t i = 0; i < lim; i++) {
        std::string t = missing[i].label;
        if (t.size() >= 5 && t[0] == '[') {
            size_t cl = t.find(']');
            if (cl != std::string::npos && cl <= 6) {
                t = t.substr(cl + 1);
                while (!t.empty() && t.front() == ' ') t.erase(t.begin());
            }
        }
        size_t paren = t.rfind(" (");
        if (paren != std::string::npos && t.find("cap.)", paren) != std::string::npos) {
            t = t.substr(0, paren);
        }
        if (!out.empty()) out += ", ";
        out += t;
    }
    if (missing.size() > 3) out += "...";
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
    bool pingServer(const std::string& host, int port, std::string& err,
                    bool& outNeedsAuth, std::vector<StoreSourceTab>& outSources,
                    std::vector<StoreSourceTab>& outExtraSources, int timeoutMs = 2500);
    void runJob(const JobReq& req);
    void requestCover(const StoreItem& it);
    void syncCoverCache();
    void refreshSdFlags();
    bool useDirectNh() const {
        if (!nhentaiOnly_ || nhUsePc_) return false;
        return currentSrcId() == "nhentai";
    }
    const char* nhModeLabel() const;
    void switchNhBackend(bool toPc, bool showToast, const std::string& reason = "");
    void cycleNhMode();
    void startConnect(bool forceDiscover, const std::string& host = "", int port = kDefaultPort);
    void startCatalog(bool append = false);
    void loadSdCatalog();
    void openSdItem(const StoreItem& it, bool keepSavedPos = false);
    void activateVolume(int idx);
    void startCheckSdMissing(const StoreVol& vol, bool autoInline = false);
    int listCount() const;
    void maybeLoadMore();
    void startOpenItem();
    void startDownload(const StoreVol& vol);
    void openSearch();
    void showLiveSuggestions(const std::string& initialSeed);
    std::vector<std::string> fetchSuggestionsNow(const std::string& prefix);
    void openServerMenu();
    void openFilterMenu();
    void openTermsGrid();
    void openSourceMenu();
    void enterManualIp();
    void enterStorePassword(bool retryCatalog = true);
    void selectSourceIndex(int idx);
    std::string currentSrcId() const;
    std::string currentSrcLabel() const;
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
    std::string password_;
    bool connected_ = false;
    bool inDetail_ = false;
    std::vector<StoreSourceTab> sources_;
    int src_ = 0;
    int tabOffset_ = 0;
    int page_ = 1;
    bool hasNext_ = false;
    bool loadingMore_ = false;
    std::string query_;
    StoreFilters filters_;
    std::vector<StoreItem> items_;
    StoreItem detailItem_;
    StoreItem sdOriginItem_;
    bool sdDirty_ = false;
    bool sdMergedView_ = false;
    bool sdAutoPendingConnect_ = false;
    bool directBootActive_ = false;
    bool directBootFallbackTried_ = false;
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
    bool lastPrepPhaseShown_ = false;
    double lastDlDrawMs_ = 0.0;

    // Completed results handed back to UI thread (guarded by lock_)
    bool resConnDone_ = false, resConnOk_ = false, resConnNeedsAuth_ = false;
    std::string resHost_;
    int resPort_ = kDefaultPort;
    std::vector<StoreSourceTab> resSources_;
    std::vector<StoreSourceTab> resExtraSources_;
    std::string resErr_, resStatus_, resToast_;
    bool resToastBad_ = false;
    bool resUnauthorized_ = false;
    bool resUpstreamBusy_ = false;
    bool resCatDone_ = false;
    bool resCatAppend_ = false;
    int resCatPage_ = 1;
    bool resCatHasNext_ = false;
    std::vector<StoreItem> resItems_;
    bool resCatSourcesDone_ = false;
    std::vector<StoreSourceTab> resCatSources_;
    bool resItemDone_ = false;
    bool resSdCheckDone_ = false;
    bool resSdAutoInline_ = false;
    std::string resSdOriginId_;
    StoreItem resDetail_;
    std::vector<StoreVol> resVols_;
    StoreVol resSdCheckedVol_;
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
    loadStoreCfg(host_, port_, nhMode_, password_);
    if (nhentaiOnly_) {
        if (nhMode_ == NhMode::DirectOnly) {
            sources_ = {
                {"sd", i18n::kStoreTabSd},
                {"nhentai", "nHentai"},
            };
        } else {
            sources_ = {
                {"sd", i18n::kStoreTabSd},
                {"nhentai", "nHentai"},
                {"mangaworldadult", "MangaAdult"},
            };
        }
        src_ = 1;
    } else {
        sources_ = {
            {"sd", i18n::kStoreTabSd},
            {"mangaworld", i18n::kStoreTabLocalized},
            {"mangadex", "MangaDex"},
            {"all", i18n::kStoreTabAll},
        };
        src_ = 1;
    }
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
            statusText_ = nhMode_ == NhMode::Auto
                              ? i18n::kStoreFindingPc
                              : (net::isRemoteHost(host_, port_) ? i18n::kStoreConnectingSrv : i18n::kStoreConnectingPc);
            startConnect(host_.empty());
        }
    } else if (!host_.empty()) {
        connected_ = true;
        directBootActive_ = true;
        startCatalog(false);
    } else {
        startConnect(true);
    }
}

Store::~Store() {
    stopNetThread();
    covers_.clear();
    coverOrder_.clear();
    items_.clear();
    vols_.clear();
    if (nhentaiOnly_) nh::cleanup();
    net::shutdown();
    app.worker.trim();
}

void Store::startNetThread() {
#ifdef __3DS__
    s32 prio = 0x30;
    svcGetThreadPriority(&prio, CUR_THREAD_HANDLE);
    int dlCore = plat::console().isNew ? 2 : -2;
    s32 dlPrio = std::max<s32>(0x18, prio - 1);
    thread_ = threadCreate([](void* arg) { ((Store*)arg)->threadMain(); }, this, 128 * 1024,
                           prio + 1, -2, false);
    threadRunning_ = (thread_ != nullptr);
    dlThread_ = threadCreate([](void* arg) { ((Store*)arg)->dlThreadMain(); }, this, 96 * 1024,
                             dlPrio, dlCore, false);
    if (!dlThread_ && dlCore != -2) {
        dlThread_ = threadCreate([](void* arg) { ((Store*)arg)->dlThreadMain(); }, this, 96 * 1024,
                                 dlPrio, -2, false);
    }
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
        bool deferBg = downloading_.load() && net::isRemoteHost(host_, port_);
        if (pendingMain_.kind != JobKind::None) {
            req = pendingMain_;
            pendingMain_.kind = JobKind::None;
        } else if (!pendingPrefetch_.empty() && !deferBg) {
            prefetchId = pendingPrefetch_.front();
            pendingPrefetch_.pop_front();
        } else if (!pendingCover_.empty() && !resCoverDone_) {
            covId = pendingCover_;
            pendingCover_.clear();
        } else if (!pendingCoverPrefetch_.empty() && !resCoverDone_ && !deferBg) {
            covId = pendingCoverPrefetch_.front();
            pendingCoverPrefetch_.pop_front();
        }
        S_UNLOCK();

        if (req.kind != JobKind::None) {
            runJob(req);
            continue;
        }
        if (!prefetchId.empty()) {
            std::string h, pw;
            int p;
            S_LOCK();
            h = host_;
            p = port_;
            pw = password_;
            S_UNLOCK();
            std::vector<uint8_t> body;
            std::map<std::string, std::string> hdr;
            int status = 0;
            std::string err;
            // Fire-and-forget trigger so the PC starts building queued volumes immediately
            // while the 3DS is still transferring the current volume.
            int prefTimeout = net::isRemoteHost(h, p) ? 10000 : 4000;
            net::httpGet(h, p, withPw("/prepare/" + prefetchId, pw), body, hdr, status, err, prefTimeout, 16384);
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

bool Store::pingServer(const std::string& host, int port, std::string& err,
                       bool& outNeedsAuth, std::vector<StoreSourceTab>& outSources,
                       std::vector<StoreSourceTab>& outExtraSources, int timeoutMs) {
    outNeedsAuth = false;
    outSources.clear();
    outExtraSources.clear();
    if (host.empty()) {
        err = i18n::kStoreNoServer;
        return false;
    }
    std::vector<uint8_t> body;
    std::map<std::string, std::string> hdr;
    int status = 0;
    if (!net::httpGet(host, port, "/ping", body, hdr, status, err, timeoutMs, 8192)) return false;
    if (status != 200) {
        err = i18n::storeInvalidServerHttp(status);
        return false;
    }
    std::string text(body.begin(), body.end());
    if (text.find("MANGADS_STORE") == std::string::npos) {
        err = i18n::kStoreUnrecognizedResp;
        return false;
    }
    outNeedsAuth = (text.find("auth=1") != std::string::npos);
    outSources = parsePingSources(text, i18n::kStoreTabSd, i18n::kStoreTabAll);
    outExtraSources = parsePingExtraSources(text, i18n::kStoreTabSd);
    return true;
}

void Store::runJob(const JobReq& req) {
    std::string h, pw;
    int p;
    NhMode mode;
    S_LOCK();
    h = host_;
    p = port_;
    pw = password_;
    mode = nhMode_;
    S_UNLOCK();

    if (req.kind == JobKind::Connect) {
        std::string err;
        bool ok = false;
        bool needsAuth = false;
        std::vector<StoreSourceTab> pingSources;
        std::vector<StoreSourceTab> pingExtraSources;
        std::string targetH = req.manualHost.empty() ? h : req.manualHost;
        int targetP = req.manualHost.empty() ? p : req.manualPort;
        bool isRemote = !req.forceDiscover && net::isRemoteHost(targetH, targetP);
        int pingMs = isRemote ? 65000 : (req.fastProbe ? 1200 : 2500);
        int discMs = req.fastProbe ? 1200 : 1800;

        if (!net::ensureInit(err)) {
            S_LOCK();
            resConnDone_ = true;
            resConnOk_ = false;
            resConnNeedsAuth_ = false;
            resErr_ = err;
            resStatus_ = i18n::kStoreOffline;
            S_UNLOCK();
            hasResult_ = true;
            return;
        }
        if (!req.forceDiscover && !targetH.empty()) {
            ok = pingServer(targetH, targetP, err, needsAuth, pingSources, pingExtraSources, pingMs);
        }
        if (!ok && req.manualHost.empty() && (!isRemote || req.forceDiscover)) {
            std::string dh;
            int dp = kDefaultPort;
            int lanPingMs = req.fastProbe ? 1200 : 2500;
            if (net::discover(kDiscPort, dh, dp, discMs) &&
                pingServer(dh, dp, err, needsAuth, pingSources, pingExtraSources, lanPingMs)) {
                targetH = dh;
                targetP = dp;
                ok = true;
            } else if (err.empty()) {
                err = i18n::kStorePcNotFound;
            }
        }
        logStore(std::string("CONNECT target=") + (targetH.empty() ? "<discover>" : net::buildBaseUrl(targetH, targetP)) +
                 " force=" + (req.forceDiscover ? "1" : "0") +
                 " ok=" + (ok ? "1" : "0") +
                 " auth=" + (needsAuth ? "1" : "0") +
                 " err=" + err);
        if (ok) saveStoreCfg(targetH, targetP, mode, pw);
        S_LOCK();
        resConnDone_ = true;
        resConnOk_ = ok;
        resConnNeedsAuth_ = needsAuth;
        if (ok) {
            host_ = resHost_ = targetH;
            port_ = resPort_ = targetP;
            resSources_ = std::move(pingSources);
            resExtraSources_ = std::move(pingExtraSources);
            resErr_.clear();
            resStatus_ = net::isHttpsHost(targetH, targetP) ? net::buildBaseUrl(targetH, targetP) : ("PC " + targetH);
        } else {
            resErr_ = err;
            resStatus_ = i18n::kStoreOffline;
        }
        S_UNLOCK();
        hasResult_ = true;
        return;
    }

    if (req.kind == JobKind::Catalog) {
        int effSort = req.filters.effectiveSort(nhentaiOnly_);
        std::string sortToken = (effSort == 1) ? "asc" : (effSort == 2 ? "desc" : "date");
        if (req.directNh) {
            std::vector<nh::Item> nhItems;
            bool gotNext = false;
            std::string err;
            bool ok = nh::search(req.query, std::max(1, req.page), nhItems, gotNext, err,
                                 req.filters.lang, req.filters.terms,
                                 req.filters.minFav, req.filters.maxFav, sortToken);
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
                    if (ni.favorites > 0) si.rating = std::to_string(ni.favorites);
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
        std::string srcId = req.srcId.empty() ? (nhentaiOnly_ ? "nhentai" : "all") : req.srcId;
        std::string reqLang = req.filters.lang.empty()
                                  ? (nhentaiOnly_ ? std::string("") : std::string(i18n::kStoreLangCode))
                                  : req.filters.lang;
        std::string rawPath = std::string("/catalog?src=") + net::urlEncode(srcId) +
                              "&q=" + net::urlEncode(req.query) +
                              "&page=" + std::to_string(std::max(1, req.page)) +
                              "&lang=" + net::urlEncode(reqLang);
        if (!req.filters.terms.empty()) {
            rawPath += "&genres=" + net::urlEncode(req.filters.termsCsv());
        }
        if (req.filters.minFav > 0 || req.filters.maxFav > 0 || req.filters.minScore10 > 0 ||
            req.filters.maxScore10 > 0 || req.filters.sortDir > 0) {
            if (nhentaiOnly_ && srcId == "nhentai") {
                if (req.filters.minFav > 0) rawPath += "&min_rating=" + std::to_string(req.filters.minFav);
                if (req.filters.maxFav > 0) rawPath += "&max_rating=" + std::to_string(req.filters.maxFav);
                if (req.filters.minFav > 0 || req.filters.maxFav > 0 || req.filters.sortDir > 0) {
                    rawPath += "&sort=" + sortToken;
                }
            } else {
                if (req.filters.minScore10 > 0) rawPath += "&min_rating=" + formatScore10(req.filters.minScore10);
                if (req.filters.maxScore10 > 0) rawPath += "&max_rating=" + formatScore10(req.filters.maxScore10);
                if (effSort == 1) rawPath += "&sort=asc";
                else if (effSort == 2) rawPath += "&sort=desc";
                else if (effSort == 3) rawPath += "&sort=newest";
            }
        }
        std::string path = withPw(rawPath, pw);
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        std::string err;
        int catTimeout = net::isRemoteHost(h, p) ? 65000 : 20000;
        bool ok = net::httpGet(h, p, path, body, hdr, status, err, catTimeout, 1u << 20);
        std::vector<StoreItem> parsed;
        std::vector<StoreSourceTab> hdrSources;
        bool hasHdrSources = false;
        int gotPage = req.page;
        bool gotNext = false;
        bool unauthorized = false;
        bool upstreamBusy = false;
        if (ok && status == 200) {
            parseCatalog(body, parsed, gotPage, gotNext);
            auto hsIt = hdr.find(nhentaiOnly_ ? "x-store-extra-sources" : "x-store-sources");
            if (hsIt != hdr.end() && !hsIt->second.empty()) {
                hdrSources = parseSourcesSpec(hsIt->second, i18n::kStoreTabSd, i18n::kStoreTabAll, nhentaiOnly_);
                hasHdrSources = hdrSources.size() > 1;
            }
        } else if (ok) {
            unauthorized = (status == 401);
            if (unauthorized) {
                err = std::string(i18n::kStorePasswordRequired);
            } else if (status == 429 || status == 503) {
                std::vector<std::string> errLines;
                parseLines(body, errLines);
                std::string bodyErr;
                if (!errLines.empty() && errLines[0].rfind("ERR ", 0) == 0) {
                    bodyErr = strutil::trimAscii(errLines[0].substr(4));
                }
                err = bodyErr.empty() ? std::string(i18n::kStoreUpstreamBusy) : bodyErr;
                upstreamBusy = true;
            } else {
                err = i18n::storeServerHttpErr(status);
            }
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
        if (unauthorized) resUnauthorized_ = true;
        if (upstreamBusy) resUpstreamBusy_ = true;
        if (ok) {
            resItems_ = std::move(parsed);
            if (hasHdrSources) {
                resCatSourcesDone_ = true;
                resCatSources_ = std::move(hdrSources);
            }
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
        if (nhentaiOnly_ && req.itemId.rfind("nh:", 0) == 0 && !nhUsePc_) {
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
        int itemTimeout = net::isRemoteHost(h, p) ? 45000 : 15000;
        bool ok = net::httpGet(h, p, withPw("/item/" + req.itemId, pw), body, hdr, status, err, itemTimeout, 1u << 20);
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
            bool unauth = (ok && status == 401);
            if (unauth) err = i18n::kStorePasswordRequired;
            else if (err.empty()) err = i18n::kStoreDetailsUnavail;
            S_LOCK();
            resItemDone_ = true;
            if (unauth) resUnauthorized_ = true;
            resToast_ = err;
            resToastBad_ = true;
            S_UNLOCK();
        }
        hasResult_ = true;
        return;
    }

    if (req.kind == JobKind::ResolveSd) {
        std::string rawPath = std::string("/resolve_sd?web=") + net::urlEncode(req.sdWeb) +
                              "&src=" + net::urlEncode(req.sdSrcHint) +
                              "&title=" + net::urlEncode(req.query) +
                              "&lang=" + net::urlEncode(req.sdLang);
        std::string path = withPw(rawPath, pw);
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        std::string err;
        int resTimeout = net::isRemoteHost(h, p) ? 45000 : 25000;
        bool ok = net::httpGet(h, p, path, body, hdr, status, err, resTimeout, 1u << 20);
        StoreItem item;
        std::vector<StoreVol> vols;
        bool parsedOk = (ok && status == 200 && parseItemDetail(body, item, vols));
        logStore(path + " http=" + std::to_string(status) + " ok=" + (parsedOk ? "1" : "0") +
                 " vols=" + std::to_string(vols.size()) + " err=" + err);
        if (parsedOk) {
            S_LOCK();
            resSdCheckDone_ = true;
            resSdAutoInline_ = req.sdAutoInline;
            resSdOriginId_ = req.sdOriginId;
            resDetail_ = std::move(item);
            resVols_ = std::move(vols);
            resSdCheckedVol_ = req.vol;
            resErr_.clear();
            S_UNLOCK();
        } else {
            bool unauth = (ok && status == 401);
            if (unauth) err = i18n::kStorePasswordRequired;
            else if (err.empty()) err = i18n::kStoreSdCheckNotFound;
            S_LOCK();
            resSdCheckDone_ = true;
            resSdAutoInline_ = req.sdAutoInline;
            resSdOriginId_ = req.sdOriginId;
            resDetail_ = StoreItem();
            resVols_.clear();
            resSdCheckedVol_ = req.vol;
            if (unauth) resUnauthorized_ = true;
            resErr_ = err;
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
            int covTimeout = net::isRemoteHost(h, p) ? 15000 : 8000;
            gotBytes = net::httpGet(h, p, withPw("/cover/" + req.coverId, pw), body, hdr, status, err, covTimeout, 256 * 1024) &&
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
    std::string h, pw;
    int p;
    S_LOCK();
    h = host_;
    p = port_;
    pw = password_;
    S_UNLOCK();

    downloading_ = true;
    prepPhase_ = true;
    cancelDl_ = false;
    dlDone_ = 0;
    dlTotal_ = vol.size;
    prepDone_ = 0;
    prepTotal_ = std::max(1, vol.pages);

    std::string err;
    std::string folder = cleanRelPath(vol.folder);
    std::string filename = cleanName(vol.filename);
    bool ready = false;

    double startMs = plat::nowMs();
    int prepTimeout = net::isRemoteHost(h, p) ? 35000 : 10000;
    while (!cancelDl_.load()) {
        std::vector<uint8_t> body;
        std::map<std::string, std::string> hdr;
        int status = 0;
        if (!net::httpGet(h, p, withPw("/prepare/" + vol.id, pw), body, hdr, status, err, prepTimeout, 16384)) {
            break;
        }
        std::string text(body.begin(), body.end());
        if (text.rfind("READY", 0) == 0) {
            uint64_t sz = strtoull(text.c_str() + 5, nullptr, 10);
            if (sz) dlTotal_ = sz;
            std::vector<std::string> lines;
            parseLines(body, lines);
            for (const auto& l : lines) {
                if (l.rfind("folder=", 0) == 0) folder = cleanRelPath(unescapeField(l.substr(7)));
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
            svcSleepThread(net::isRemoteHost(h, p) ? 1400000000LL : 250000000LL);
#endif
            continue;
        } else {
            err = text.size() > 4 ? text.substr(4) : i18n::kStorePrepError;
            while (!err.empty() && (err.back() == '\n' || err.back() == '\r')) err.pop_back();
            break;
        }
    }
    if (cancelDl_.load()) {
        err = i18n::kStoreDlCancelled;
        std::vector<uint8_t> cb;
        std::map<std::string, std::string> ch;
        int cs = 0;
        std::string ce;
        net::httpGet(h, p, withPw("/cancel/" + vol.id, pw), cb, ch, cs, ce, 2000, 512);
    }

    bool ok = false;
    if (ready && !cancelDl_.load()) {
        prepPhase_ = false;
        std::string dir = plat::kMangaDir;
        std::string rel = cleanRelPath(folder);
        if (!rel.empty()) {
            size_t pos = 0;
            while (pos < rel.size()) {
                size_t slash = rel.find('/', pos);
                std::string seg = (slash == std::string::npos) ? rel.substr(pos) : rel.substr(pos, slash - pos);
                if (!seg.empty()) {
                    dir += "/" + seg;
                    mkdir(dir.c_str(), 0777);
                }
                if (slash == std::string::npos) break;
                pos = slash + 1;
            }
        }
        if (filename.empty()) filename = "manga.cbz";
        std::string finalPath = dir + "/" + filename;
        std::string tmpPath = finalPath + ".part";
        std::map<std::string, std::string> hdr;
        int dlTimeout = net::isRemoteHost(h, p) ? 45000 : 20000;
        ok = net::httpDownloadFile(h, p, withPw("/download/" + vol.id, pw), tmpPath, dlDone_, dlTotal_,
                                   cancelDl_, hdr, err, dlTimeout);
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
#ifdef __3DS__
    LightEvent_Signal(&wake_);
#endif
}

const char* Store::nhModeLabel() const {
    if (nhMode_ == NhMode::PcOnly) return i18n::kStoreNhPcOnly;
    if (nhMode_ == NhMode::DirectOnly) return i18n::kStoreNhDirectOnly;
    return i18n::kStoreNhAuto;
}

void Store::switchNhBackend(bool toPc, bool showToast, const std::string& reason) {
    nhUsePc_ = toPc;
    if (!toPc) {
        std::string cur = currentSrcId();
        if (sources_.size() > 2) {
            sources_ = {
                {"sd", i18n::kStoreTabSd},
                {"nhentai", "nHentai"},
            };
            tabOffset_ = 0;
        }
        src_ = (cur == "sd") ? 0 : 1;
    }
    if (currentSrcId() != "sd") {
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
    }
#ifdef __3DS__
    S_LOCK();
    pendingCover_.clear();
    pendingCoverPrefetch_.clear();
    nhCoverUrls_.clear();
    S_UNLOCK();
#endif
    if (toPc) {
        if (showToast) app.toast(reason.empty() ? std::string(i18n::kStoreNhPcActive) : reason, App::kGood);
        if (currentSrcId() != "sd") startCatalog(false);
    } else {
        connected_ = true;
        if (showToast) app.toast(reason.empty() ? std::string(i18n::kStoreNhSwitchDirect) : reason, App::kQuiet);
        if (currentSrcId() != "sd") startCatalog(false);
    }
}

void Store::cycleNhMode() {
    nhMode_ = (NhMode)(((int)nhMode_ + 1) % 3);
    saveStoreCfg(host_, port_, nhMode_, password_);
    app.sound.play(Sfx::Toggle);
    if (nhMode_ == NhMode::DirectOnly) {
        switchNhBackend(false, true, std::string(i18n::kStoreModePrefix) + i18n::kStoreNhDirectOnly);
    } else if (nhMode_ == NhMode::PcOnly) {
        if (sources_.size() <= 2) {
            std::string cur = currentSrcId();
            sources_ = {{"sd", i18n::kStoreTabSd}, {"nhentai", "nHentai"}, {"mangaworldadult", "MangaAdult"}};
            src_ = (cur == "sd") ? 0 : 1;
        }
        nhUsePc_ = true;
        startConnect(host_.empty());
        app.toast(std::string(i18n::kStoreModePrefix) + i18n::kStoreNhPcOnly, App::kQuiet);
    } else {
        if (sources_.size() <= 2) {
            std::string cur = currentSrcId();
            sources_ = {{"sd", i18n::kStoreTabSd}, {"nhentai", "nHentai"}, {"mangaworldadult", "MangaAdult"}};
            src_ = (cur == "sd") ? 0 : 1;
        }
        nhUsePc_ = false;
        startConnect(host_.empty());
        app.toast(std::string(i18n::kStoreModePrefix) + i18n::kStoreNhAuto, App::kQuiet);
    }
}

void Store::startConnect(bool forceDiscover, const std::string& manualHost, int manualPort) {
    connected_ = false;
    errText_.clear();
    const std::string& tgtH = manualHost.empty() ? host_ : manualHost;
    int tgtP = manualHost.empty() ? port_ : manualPort;
    statusText_ = forceDiscover
                      ? std::string(i18n::kStoreFindingPcWifi)
                      : std::string(net::isRemoteHost(tgtH, tgtP) ? i18n::kStoreConnectingSrv : i18n::kStoreConnectingPc);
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
    std::string ql = strutil::toLowerAscii(query_);

    std::string sdRoot = nhentaiOnly_ ? (std::string(plat::kMangaDir) + "/nHentai") : std::string(plat::kMangaDir);
    std::vector<Item> sd = listFolder(sdRoot);
    std::vector<StoreItem> out;
    out.reserve(sd.size());
    for (const auto& entry : sd) {
        if (!nhentaiOnly_ && entry.folder) {
            if (strutil::toLowerAscii(entry.name) == "nhentai") continue;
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

        int effSort = filters_.effectiveSort(nhentaiOnly_);
        const bool needXmlFilter = !filters_.terms.empty() || !filters_.lang.empty() ||
                                   filters_.minScore10 > 0 || filters_.maxScore10 > 0 ||
                                   filters_.minFav > 0 || filters_.maxFav > 0 ||
                                   (effSort == 1 || effSort == 2);
        if (needXmlFilter && !entry.coverPath.empty()) {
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
                it.rating = xmlTag(xml, "CommunityRating");
                if (it.rating.empty()) it.rating = xmlTag(xml, "Rating");
                if (it.rating.empty()) {
                    std::string lowD = strutil::toLowerAscii(it.desc);
                    for (const char* pat : {"preferiti:", "favorites:"}) {
                        size_t p = lowD.find(pat);
                        if (p != std::string::npos) {
                            p += strlen(pat);
                            while (p < lowD.size() && (lowD[p] == ' ' || lowD[p] == ':')) p++;
                            std::string digits;
                            while (p < lowD.size() && isdigit((unsigned char)lowD[p])) digits += lowD[p++];
                            if (!digits.empty()) { it.rating = digits; break; }
                        }
                    }
                }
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
        if (nhentaiOnly_ && (filters_.minFav > 0 || filters_.maxFav > 0)) {
            if (!it.rating.empty()) {
                long fav = atol(it.rating.c_str());
                if (filters_.minFav > 0 && fav < filters_.minFav) continue;
                if (filters_.maxFav > 0 && fav > filters_.maxFav) continue;
            }
        } else if ((filters_.minScore10 > 0 || filters_.maxScore10 > 0) && !it.rating.empty()) {
            double val = strtod(it.rating.c_str(), nullptr);
            if (filters_.minScore10 > 0 && val + 1e-6 < filters_.minScore10 / 10.0) continue;
            if (filters_.maxScore10 > 0 && val - 1e-6 > filters_.maxScore10 / 10.0) continue;
        }
        if (!filters_.lang.empty() && filters_.lang != "all" && filters_.lang != "auto") {
            std::string il = strutil::toLowerAscii(it.lang);
            std::string fl = strutil::toLowerAscii(filters_.lang);
            if (fl == "english") fl = "en";
            else if (fl == "japanese") fl = "ja";
            else if (fl == "chinese") fl = "zh";
            else if (fl == "italian") fl = "it";
            if (!il.empty() && il != "sd" && il != fl) continue;
        }
        bool gOk = true;
        for (const auto& tg : filters_.terms) {
            if (!containsLower(it.genres, strutil::toLowerAscii(tg))) { gOk = false; break; }
        }
        if (!gOk) continue;
        if (!containsLower(it.title, ql) && !containsLower(it.genres, ql) && !containsLower(it.desc, ql))
            continue;
        out.push_back(std::move(it));
    }
    int sdEffSort = filters_.effectiveSort(nhentaiOnly_);
    if ((sdEffSort == 1 || sdEffSort == 2) && out.size() > 1) {
        bool asc = (sdEffSort == 1);
        std::stable_sort(out.begin(), out.end(), [asc](const StoreItem& a, const StoreItem& b) {
            bool ha = !a.rating.empty(), hb = !b.rating.empty();
            if (ha != hb) return ha;
            if (!ha) return false;
            double va = strtod(a.rating.c_str(), nullptr);
            double vb = strtod(b.rating.c_str(), nullptr);
            return asc ? (va < vb) : (va > vb);
        });
    }
    items_ = std::move(out);
    sel_ = first_ = 0;
    statusText_ = std::to_string(items_.size()) + i18n::kStoreInstalledSuffix;
    syncCoverCache();
}

void Store::openSdItem(const StoreItem& it, bool keepSavedPos) {
    if (it.source == "SD") sdOriginItem_ = it;
    detailItem_ = it;
    if (!keepSavedPos) {
        sdMergedView_ = false;
        sdAutoPendingConnect_ = false;
    }
    vols_.clear();
    if (!it.sdFolder) {
        StoreVol v;
        v.id = "sdv:" + it.sdPath;
        v.label = it.title;
        v.folder = "";
        v.filename = baseName(it.sdPath);
        v.size = fileSize(it.sdPath);
        v.existsOnSd = true;
        v.localSd = true;
        v.sdKey = it.sdKey;
        v.sdPath = it.sdPath;
        vols_.push_back(std::move(v));
    } else {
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
    }
    if (!keepSavedPos) {
        savedSel_ = sel_;
        savedFirst_ = first_;
    }
    sel_ = first_ = 0;
    inDetail_ = true;
    statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
    syncCoverCache();
}

void Store::startCheckSdMissing(const StoreVol& vol, bool autoInline) {
    std::string web, srcHint, series, lang;
    extractSdSourceMeta(vol, detailItem_, vols_, web, srcHint, series, lang);
    if (!connected_ || (nhentaiOnly_ && !nhUsePc_)) {
        if (autoInline) return;
        std::string srcName = srcHint;
        size_t op = srcName.find("Prepared by MangaDS Store (");
        if (op != std::string::npos) {
            size_t a = op + 27;
            size_t cl = srcName.find(')', a);
            if (cl != std::string::npos) srcName = srcName.substr(a, cl - a);
        }
        app.push(new Sheet(app, vol.label, i18n::storeSdCheckOfflineNote(srcName),
                           {{i18n::storeSdReadVol(vol.label), [this, vol] {
                                 app.worker.clearQueue();
                                 app.push(makeReader(app, vol.sdPath, vol.sdKey));
                             }, nullptr},
                            {i18n::kStoreDetectPcWifi, [this] { startConnect(true); }, nullptr},
                            {i18n::kCancel, nullptr, nullptr}}));
        return;
    }
    statusText_ = i18n::kStoreSdChecking;
    JobReq r;
    r.kind = JobKind::ResolveSd;
    r.sdWeb = web;
    r.sdSrcHint = srcHint;
    r.query = series;
    r.sdLang = lang;
    r.sdAutoInline = autoInline;
    r.sdOriginId = sdOriginItem_.id;
    r.vol = vol;
    enqueue(r);
}

void Store::activateVolume(int idx) {
    if (idx < 0 || idx >= (int)vols_.size()) return;
    StoreVol v = vols_[idx];
    if (v.localSd && !sdMergedView_) {
        startCheckSdMissing(v, false);
        return;
    }
    if (v.existsOnSd) {
        std::vector<Sheet::Row> rows;
        if (!v.sdPath.empty()) {
            rows.push_back({i18n::kStoreReadLocal, [this, v] {
                app.worker.clearQueue();
                app.push(makeReader(app, v.sdPath, v.sdKey));
            }, nullptr});
        }
        std::vector<StoreVol> missingVols;
        for (const auto& mv : vols_) {
            if (!mv.existsOnSd && !mv.localSd) missingVols.push_back(mv);
        }
        if (!missingVols.empty()) {
            rows.push_back({i18n::storeSdDownloadAllMissing((int)missingVols.size()), [this, missingVols] {
                                for (const auto& mv : missingVols) startDownload(mv);
                            }, nullptr});
        }
        if (!v.localSd) {
            rows.push_back({i18n::kStoreRedownload, [this, v] { startDownload(v); }, nullptr});
        }
        rows.push_back({i18n::kCancel, nullptr, nullptr});
        app.push(new Sheet(app, v.label, i18n::kStoreExistsOnSdNote, std::move(rows)));
        return;
    }
    startDownload(v);
}

std::string Store::currentSrcId() const {
    if (sources_.empty() || src_ < 0 || src_ >= (int)sources_.size()) return nhentaiOnly_ ? "nhentai" : "sd";
    return sources_[src_].id;
}

std::string Store::currentSrcLabel() const {
    if (sources_.empty() || src_ < 0 || src_ >= (int)sources_.size()) return nhentaiOnly_ ? "nHentai" : "SD";
    return sources_[src_].label;
}

void Store::selectSourceIndex(int idx) {
    if (sources_.empty()) return;
    std::string prevId = currentSrcId();
    int total = (int)sources_.size();
    src_ = ((idx % total) + total) % total;
    const int vis = std::min(4, total);
    if (src_ < tabOffset_) tabOffset_ = src_;
    if (src_ >= tabOffset_ + vis) tabOffset_ = src_ - vis + 1;
    tabOffset_ = std::max(0, std::min(tabOffset_, std::max(0, total - vis)));
    std::string nextId = currentSrcId();
    if (nhentaiOnly_ &&
        (((prevId == "nhentai") != (nextId == "nhentai")) ||
         ((prevId == "mangaworldadult") != (nextId == "mangaworldadult")))) {
        filters_.reset();
    }
    inDetail_ = false;
    sdOriginItem_ = StoreItem();
    sdMergedView_ = false;
    sdAutoPendingConnect_ = false;
    items_.clear();
    vols_.clear();
    sel_ = first_ = 0;
    coverId_.clear();
    oldCoverId_.clear();
    errText_.clear();
    startCatalog(false);
}

void Store::startCatalog(bool append) {
    std::string sid = currentSrcId();
    if (sid == "sd") {
        loadSdCatalog();
        return;
    }
    if (nhentaiOnly_ && !nhUsePc_ && sid == "mangaworldadult") {
        inDetail_ = false;
        items_.clear();
        vols_.clear();
        sel_ = first_ = 0;
        coverId_.clear();
        oldCoverId_.clear();
        page_ = 1;
        hasNext_ = false;
        loadingMore_ = false;
        statusText_ = i18n::kStorePcOffline;
        errText_ = i18n::kStoreExtraPcRequired;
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
        inDetail_ = false;
        items_.clear();
        vols_.clear();
        sel_ = first_ = 0;
        coverId_.clear();
        oldCoverId_.clear();
        errText_.clear();
        page_ = 1;
        hasNext_ = false;
        loadingMore_ = false;
#ifdef __3DS__
        S_LOCK();
        pendingCover_.clear();
        pendingCoverPrefetch_.clear();
        S_UNLOCK();
#endif
        statusText_ = query_.empty() ? std::string(i18n::kStoreLoadingCatalog) : (std::string(i18n::kStoreSearchingPrefix) + query_);
    }
    JobReq r;
    r.kind = JobKind::Catalog;
    r.src = src_;
    r.srcId = sid;
    r.directNh = useDirectNh();
    r.query = query_;
    r.filters = filters_;
    r.page = append ? (page_ + 1) : 1;
    r.append = append;
    enqueue(r);
}

int Store::listCount() const {
    if (inDetail_) return (int)vols_.size();
    return (int)items_.size() + ((hasNext_ || loadingMore_) && !items_.empty() ? 1 : 0);
}

void Store::maybeLoadMore() {
    if (inDetail_ || !hasNext_ || loadingMore_ || items_.empty() || items_.size() >= 200) return;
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
        if (!inDetail_ && connected_ && !downloading_.load()) {
            S_LOCK();
            pendingCoverPrefetch_.clear();
            int idx = sel_ + 1;
            if (idx >= 0 && idx < (int)items_.size()) {
                const StoreItem& nx = items_[idx];
                if (nx.hasCover && !nx.id.empty() && !covers_.count(nx.id)) {
                    pendingCoverPrefetch_.push_back(nx.id);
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
        std::string f = cleanRelPath(v.folder), fn = cleanName(v.filename);
        std::string path = std::string(plat::kMangaDir) + "/" + (f.empty() ? "" : f + "/") + fn;
        v.existsOnSd = !fn.empty() && exists(path);
        if (v.existsOnSd && v.sdPath.empty()) {
            v.sdPath = path;
            v.sdKey = bookKey(path, fileSize(path));
        }
    }
}

const StoreItem* Store::currentItem() const {
    if (inDetail_) return &detailItem_;
    if (items_.empty() || sel_ < 0 || sel_ >= (int)items_.size()) return nullptr;
    return &items_[sel_];
}

Color Store::sourceColor(const std::string& src) const {
    const Theme& t = app.theme();
    if (src == "MangaWorld") return t.accent;
    if (src == "MangaWorldAdult") return {244, 63, 94};
    if (src == "MangaDex") return {79, 170, 224};
    if (src == "nHentai") return {210, 125, 255};
    if (src == "MangaPill" || src == "ScanVF") return {34, 197, 94};
    if (src == "WeebCentral" || src == "FMTeam") return {129, 140, 248};
    if (src == "MangaKatana" || src == "SushiScan") return {249, 115, 22};
    if (src == "DynastyScans" || src == "LelScans") return {56, 189, 248};
    if (src == "NamiComi") return {45, 212, 191};
    return t.misprint;
}

class TermGridScreen : public Screen {
public:
    TermGridScreen(App& app, const char* title, std::vector<std::string> allTerms,
                   std::vector<std::string> initialSelected,
                   std::function<void(std::vector<std::string>)> onApply)
        : Screen(app), title_(title), terms_(std::move(allTerms)), onApply_(std::move(onApply)) {
        selected_.resize(terms_.size(), false);
        for (size_t i = 0; i < terms_.size(); i++) {
            for (const auto& s : initialSelected) {
                if (s == terms_[i]) selected_[i] = true;
            }
        }
    }
    bool overlay() const override { return true; }

    int update(const Input& in) override {
        const int cols = 3, visRows = 5;
        int n = (int)terms_.size();
        int dirty = kNothing;
        if (in.down & kB) { app.sound.play(Sfx::Back); app.pop(); return kBoth; }
        if (in.down & kX) { commit(); return kBoth; }
        if (in.down & kY) {
            std::fill(selected_.begin(), selected_.end(), false);
            app.sound.play(Sfx::Toggle);
            return kBottom;
        }
        if (in.down & kA && n > 0) {
            selected_[sel_] = !selected_[sel_];
            app.sound.play(Sfx::Toggle);
            dirty |= kBottom;
        }
        int old = sel_;
        if (n > 0) {
            if (in.repeat & kRight) sel_ = std::min(n - 1, sel_ + 1);
            if (in.repeat & kLeft) sel_ = std::max(0, sel_ - 1);
            if (in.repeat & kDown) sel_ = std::min(n - 1, sel_ + cols);
            if (in.repeat & kUp) sel_ = std::max(0, sel_ - cols);
        }
        int curRow = sel_ / cols;
        if (curRow < firstRow_) firstRow_ = curRow;
        if (curRow >= firstRow_ + visRows) firstRow_ = curRow - visRows + 1;
        if (sel_ != old) { app.sound.play(Sfx::Move); dirty |= kBottom; }

        if (in.touch) {
            if (!touching_) { touching_ = true; dragged_ = false; startX_ = in.tx; startY_ = lastY_ = in.ty; }
            if (startY_ >= 42 && startY_ < 208 && abs(in.ty - startY_) > 10) {
                dragged_ = true;
                int maxRow = std::max(0, (n + cols - 1) / cols - visRows);
                if (in.ty - lastY_ > 22 && firstRow_ > 0) { firstRow_--; lastY_ = in.ty; dirty |= kBottom; }
                if (lastY_ - in.ty > 22 && firstRow_ < maxRow) { firstRow_++; lastY_ = in.ty; dirty |= kBottom; }
            }
        } else if (touching_) {
            touching_ = false;
            if (!dragged_) {
                if (startY_ < 16) { app.sound.play(Sfx::Back); app.pop(); return kBoth; }
                if (startY_ >= 210) {
                    if (startX_ < 107) commit();
                    else if (startX_ < 213) {
                        std::fill(selected_.begin(), selected_.end(), false);
                        app.sound.play(Sfx::Toggle);
                        dirty |= kBottom;
                    } else { app.sound.play(Sfx::Back); app.pop(); return kBoth; }
                } else if (startY_ >= 42 && startY_ < 208) {
                    int row = firstRow_ + (startY_ - 42) / 32;
                    int col = std::min(cols - 1, std::max(0, (startX_ - 8) / 101));
                    int idx = row * cols + col;
                    if (idx >= 0 && idx < n) {
                        sel_ = idx;
                        selected_[idx] = !selected_[idx];
                        app.sound.play(Sfx::Toggle);
                        dirty |= kBottom;
                    }
                }
            }
        }
        return dirty;
    }

    void draw(Canvas&, Canvas& c) override {
        const Theme& t = app.theme();
        c.blend({0, 0, 320, 240}, {8, 12, 18}, 180);
        c.sheet(16, 8, t.raised);
        int cnt = 0;
        for (bool b : selected_) if (b) cnt++;
        std::string head = std::string(title_) + (cnt ? (" (" + std::to_string(cnt) + ")") : "");
        c.text(bodyFont, 14, 18, head, t.accent);

        const int cols = 3, visRows = 5;
        int n = (int)terms_.size();
        for (int r = 0; r < visRows; r++) {
            for (int col = 0; col < cols; col++) {
                int idx = (firstRow_ + r) * cols + col;
                if (idx >= n) break;
                int x = 8 + col * 101, y = 42 + r * 32, w = 96, h = 28;
                bool checked = selected_[idx], focus = (idx == sel_);
                Color bg = checked ? t.accent : t.bg;
                if (focus && !checked) bg = t.tone;
                c.fill({x, y, w, h}, bg);
                if (focus) {
                    c.fill({x, y, w, 2}, t.misprint);
                    c.fill({x, y + h - 2, w, 2}, t.misprint);
                }
                c.text(bodyFont, x + 6, y + 5, fitText(bodyFont, terms_[idx], w - 12),
                       checked ? Color{255, 255, 255} : t.text);
            }
        }
        c.fill({0, 210, 320, 30}, t.bg);
        const char* keys[3] = {"X", "Y", "B"};
        const char* lbls[3] = {i18n::kStoreGridApply, i18n::kStoreGridClear, i18n::kBack};
        for (int i = 0; i < 3; i++) {
            int x = i * 320 / 3;
            int kw = textWidth(bodyFont, keys[i]), tot = kw + 5 + textWidth(bodyFont, lbls[i]);
            c.text(bodyFont, x + (107 - tot) / 2, 215, keys[i], t.accent);
            c.text(bodyFont, x + (107 - tot) / 2 + kw + 5, 215, lbls[i], t.text);
        }
    }

private:
    void commit() {
        std::vector<std::string> res;
        for (size_t i = 0; i < terms_.size(); i++) {
            if (selected_[i]) res.push_back(terms_[i]);
        }
        app.sound.play(Sfx::Open);
        app.pop();
        if (onApply_) onApply_(std::move(res));
    }
    const char* title_;
    std::vector<std::string> terms_;
    std::vector<bool> selected_;
    std::function<void(std::vector<std::string>)> onApply_;
    int sel_ = 0, firstRow_ = 0;
    bool touching_ = false, dragged_ = false;
    int startX_ = 0, startY_ = 0, lastY_ = 0;
};

std::vector<std::string> Store::fetchSuggestionsNow(const std::string& prefix) {
    std::vector<std::string> out;
    std::string ql = strutil::toLowerAscii(prefix);

    // 1) Cache locale istantanea degli elementi già caricati o sulla SD
    for (const auto& it : items_) {
        if (it.title.empty()) continue;
        if (ql.empty() || containsLower(it.title, ql)) {
            if (std::find(out.begin(), out.end(), it.title) == out.end())
                out.push_back(it.title);
        }
        if (out.size() >= 14) break;
    }

    // 2) In modalità Store Extra Direct (senza PC), aggiungi i tag nHentai compatibili
    if (useDirectNh()) {
        for (const auto& tg : popularNhTags()) {
            if (ql.empty() || containsLower(tg, ql)) {
                if (std::find(out.begin(), out.end(), tg) == out.end())
                    out.push_back(tg);
            }
            if (out.size() >= 32) break;
        }
        return out;
    }

    std::string sid = currentSrcId();
    if (!connected_ || sid == "sd") return out;

    std::string h, pw;
    int p;
    S_LOCK();
    h = host_; p = port_; pw = password_;
    S_UNLOCK();

    std::string sugSrc = sid;
    std::string reqLang = filters_.lang.empty()
                              ? (nhentaiOnly_ ? std::string("") : std::string(i18n::kStoreLangCode))
                              : filters_.lang;
    std::string path = withPw(std::string("/suggest?src=") + net::urlEncode(sugSrc) +
                                  "&q=" + net::urlEncode(prefix) +
                                  "&lang=" + net::urlEncode(reqLang),
                              pw);
    std::vector<uint8_t> body;
    std::map<std::string, std::string> hdr;
    int status = 0;
    std::string err;
    int sugTimeout = net::isRemoteHost(h, p) ? 6000 : 2500;
    if (net::httpGet(h, p, path, body, hdr, status, err, sugTimeout, 65536) && status == 200) {
        std::vector<std::string> live = parseSuggestLines(body);
        if (!live.empty()) {
            for (const auto& s : live) {
                if (std::find(out.begin(), out.end(), s) == out.end()) out.push_back(s);
            }
        }
    }
    return out;
}

void Store::showLiveSuggestions(const std::string& initialSeed) {
    std::vector<std::string> live = fetchSuggestionsNow(initialSeed);
    std::vector<Sheet::Row> rows;
    rows.push_back({i18n::kStoreEditQuery, [this, initialSeed] {
                        query_ = initialSeed;
                        openSearch();
                    }, nullptr});
    if (live.empty()) {
        rows.push_back({i18n::kStoreNoSuggest, nullptr, nullptr});
    } else {
        for (const auto& s : live) {
            rows.push_back({s, [this, s] {
                                query_ = s;
                                inDetail_ = false;
                                startCatalog(false);
                            }, nullptr});
        }
    }
    std::string note = currentSrcLabel() + (initialSeed.empty() ? "" : (" : \"" + initialSeed + "\""));
    app.push(new Sheet(app, i18n::kStoreSuggestTitle, note, std::move(rows)));
}

void Store::openSearch() {
    std::vector<std::string> dict = fetchSuggestionsNow(query_);
    std::string out;
    bool middlePressed = false;
    if (!plat::askTextSearch(i18n::kStoreSearchPrompt, query_, out,
                             i18n::kStoreSuggestBtn, dict, middlePressed)) {
        return;
    }
    if (middlePressed) {
        showLiveSuggestions(out);
        return;
    }
    query_ = out;
    inDetail_ = false;
    startCatalog();
}

void Store::openTermsGrid() {
    std::string sid = currentSrcId();
    if (nhentaiOnly_ && (sid == "nhentai" || sid == "sd")) {
        std::vector<std::string> pool = popularNhTags();
        for (const auto& sel : filters_.terms) {
            if (std::find(pool.begin(), pool.end(), sel) == pool.end()) pool.insert(pool.begin(), sel);
        }
        app.push(new TermGridScreen(app, i18n::kStoreGridTagsHead, std::move(pool), filters_.terms,
                                    [this](std::vector<std::string> picked) {
                                        filters_.terms = std::move(picked);
                                        inDetail_ = false;
                                        startCatalog(false);
                                    }));
        return;
    }
    app.push(new TermGridScreen(app, i18n::kStoreGridGenresHead, standardGenres(), filters_.terms,
                                [this](std::vector<std::string> picked) {
                                    filters_.terms = std::move(picked);
                                    inDetail_ = false;
                                    startCatalog(false);
                                }));
}

void Store::openFilterMenu() {
    StoreFilters before = filters_;
    std::vector<Sheet::Row> rows;
    std::string sid = currentSrcId();
    if (nhentaiOnly_ && (sid == "nhentai" || sid == "sd")) {
        rows.push_back({i18n::kStoreFilterMinFavLabel, [this] {
                            static const int kPresets[7] = {0, 50, 100, 250, 500, 1000, 2500};
                            int next = 0;
                            for (int p : kPresets) {
                                if (p > filters_.minFav) { next = p; break; }
                            }
                            filters_.minFav = next;
                            if (filters_.maxFav > 0 && filters_.minFav > filters_.maxFav) filters_.maxFav = 0;
                            if (filters_.minFav > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            return filters_.minFav > 0 ? ("* " + std::to_string(filters_.minFav) + "+")
                                                       : std::string(i18n::kStoreStarsAny);
                        }});
        rows.push_back({i18n::kStoreFilterOrderLabel, [this] {
                            filters_.sortDir = (filters_.sortDir + 1) % 4;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            if (filters_.sortDir == 1) return i18n::kStoreOrderMinMax;
                            if (filters_.sortDir == 2) return i18n::kStoreOrderMaxMin;
                            if (filters_.sortDir == 3) return i18n::kStoreOrderRecent;
                            int eff = filters_.effectiveSort(true);
                            return std::string(i18n::kStoreOrderAuto) + " (" +
                                   (eff == 1 ? i18n::kStoreOrderMinMax : i18n::kStoreOrderRecent) + ")";
                        }});
        rows.push_back({i18n::kStoreFilterMaxFavLabel, [this] {
                            static const int kMaxPresets[6] = {0, 250, 500, 1000, 2500, 5000};
                            int next = 0;
                            for (int p : kMaxPresets) {
                                if (p > filters_.maxFav && p >= filters_.minFav) { next = p; break; }
                            }
                            filters_.maxFav = next;
                            if (filters_.maxFav > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            return filters_.maxFav > 0 ? std::to_string(filters_.maxFav)
                                                       : std::string(i18n::kStoreFavUnlimited);
                        }});
        rows.push_back({i18n::kStoreFilterLangLabel, [this] {
                            static const char* const codes[5] = {"", "english", "japanese", "chinese", "italian"};
                            int cur = 0;
                            for (int i = 0; i < 5; i++) if (filters_.lang == codes[i]) cur = i;
                            filters_.lang = codes[(cur + 1) % 5];
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            if (filters_.lang == "english") return "English";
                            if (filters_.lang == "japanese") return "Japanese";
                            if (filters_.lang == "chinese") return "Chinese";
                            if (filters_.lang == "italian") return "Italian";
                            return i18n::kStoreLangAll;
                        }});
        std::string tVal = filters_.terms.empty() ? i18n::kStoreLangAll : (std::to_string(filters_.terms.size()) + " sel.");
        rows.push_back({std::string(i18n::kStoreFilterTagsLabel), [this] { openTermsGrid(); }, nullptr, nullptr, tVal});
        rows.push_back({i18n::kStoreFilterCustomMin, [this] {
                            std::string init = filters_.minFav > 0 ? std::to_string(filters_.minFav) : "";
                            std::string out;
                            if (plat::askText(i18n::kStoreMinFavPrompt, init, out, true)) {
                                int v = std::max(0, atoi(out.c_str()));
                                filters_.minFav = v;
                                if (filters_.maxFav > 0 && filters_.minFav > filters_.maxFav) filters_.maxFav = 0;
                                if (filters_.minFav > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            }
                        }, [this]() -> std::string {
                            return filters_.minFav > 0 ? (std::to_string(filters_.minFav) + "+")
                                                       : std::string(i18n::kStoreStarsAny);
                        }});
        rows.push_back({i18n::kStoreFilterCustomMax, [this] {
                            std::string init = filters_.maxFav > 0 ? std::to_string(filters_.maxFav) : "";
                            std::string out;
                            if (plat::askText(i18n::kStoreMaxFavPrompt, init, out, true)) {
                                int v = std::max(0, atoi(out.c_str()));
                                filters_.maxFav = v;
                                if (filters_.maxFav > 0 && filters_.minFav > filters_.maxFav) filters_.minFav = filters_.maxFav;
                                if (filters_.maxFav > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            }
                        }, [this]() -> std::string {
                            return filters_.maxFav > 0 ? std::to_string(filters_.maxFav)
                                                       : std::string(i18n::kStoreFavUnlimited);
                        }});
        rows.push_back({i18n::kStoreFilterAddTag, [this] {
                            std::string tagOut;
                            bool mid = false;
                            if (plat::askTextSearch(i18n::kStoreTagPrompt, "", tagOut, nullptr, popularNhTags(), mid)) {
                                if (!tagOut.empty() && std::find(filters_.terms.begin(), filters_.terms.end(), tagOut) == filters_.terms.end()) {
                                    filters_.terms.push_back(tagOut);
                                    inDetail_ = false;
                                    startCatalog(false);
                                    return;
                                }
                            }
                            openFilterMenu();
                        }, nullptr});
    } else {
        rows.push_back({i18n::kStoreFilterStarsLabel, [this] {
                            static const int kMinPresets[8] = {0, 50, 60, 70, 75, 80, 85, 90};
                            int next = 0;
                            for (int p : kMinPresets) {
                                if (p > filters_.minScore10) { next = p; break; }
                            }
                            filters_.minScore10 = next;
                            if (filters_.maxScore10 > 0 && filters_.minScore10 > filters_.maxScore10)
                                filters_.maxScore10 = 0;
                            if (filters_.minScore10 > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            return filters_.minScore10 > 0 ? ("* " + formatScore10(filters_.minScore10) + "+")
                                                           : std::string(i18n::kStoreStarsAny);
                        }});
        rows.push_back({i18n::kStoreFilterOrderLabel, [this] {
                            filters_.sortDir = (filters_.sortDir + 1) % 4;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            if (filters_.sortDir == 1) return i18n::kStoreOrderMinMax;
                            if (filters_.sortDir == 2) return i18n::kStoreOrderMaxMin;
                            if (filters_.sortDir == 3) return i18n::kStoreOrderRecent;
                            if (filters_.minScore10 > 0 || filters_.maxScore10 > 0) {
                                return std::string(i18n::kStoreOrderAuto) + " (" + i18n::kStoreOrderMinMax + ")";
                            }
                            return i18n::kStoreOrderPopular;
                        }});
        rows.push_back({i18n::kStoreFilterMaxStarsLabel, [this] {
                            static const int kMaxPresets[9] = {0, 60, 70, 75, 80, 85, 90, 95, 100};
                            int next = 0;
                            for (int p : kMaxPresets) {
                                if (p > filters_.maxScore10 && p >= filters_.minScore10) { next = p; break; }
                            }
                            filters_.maxScore10 = next;
                            if (filters_.maxScore10 > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            app.sound.play(Sfx::Toggle);
                        }, [this]() -> std::string {
                            return filters_.maxScore10 > 0 ? ("* " + formatScore10(filters_.maxScore10))
                                                           : std::string(i18n::kStoreFavUnlimited);
                        }});
        if (!nhentaiOnly_) {
            rows.push_back({i18n::kStoreFilterLangLabel, [this] {
                                static const char* const codes[5] = {"", "all", "it", "en", "fr"};
                                int cur = 0;
                                for (int i = 0; i < 5; i++) if (filters_.lang == codes[i]) cur = i;
                                filters_.lang = codes[(cur + 1) % 5];
                                app.sound.play(Sfx::Toggle);
                            }, [this]() -> std::string {
                                if (filters_.lang == "all") return i18n::kStoreLangAll;
                                if (filters_.lang == "it") return "IT";
                                if (filters_.lang == "en") return "EN";
                                if (filters_.lang == "fr") return "FR";
                                return i18n::kStoreLangAuto;
                            }});
        }
        std::string gVal = filters_.terms.empty() ? i18n::kStoreLangAll : (std::to_string(filters_.terms.size()) + " sel.");
        rows.push_back({std::string(i18n::kStoreFilterGenresLabel), [this] { openTermsGrid(); }, nullptr, nullptr, gVal});
        rows.push_back({i18n::kStoreFilterCustomMin, [this] {
                            std::string init = filters_.minScore10 > 0
                                                   ? (filters_.minScore10 % 10 == 0
                                                          ? std::to_string(filters_.minScore10 / 10)
                                                          : std::to_string(filters_.minScore10))
                                                   : "";
                            std::string out;
                            if (plat::askText(i18n::kStoreMinScorePrompt, init, out, true)) {
                                filters_.minScore10 = parseScore10Input(out);
                                if (filters_.maxScore10 > 0 && filters_.minScore10 > filters_.maxScore10)
                                    filters_.maxScore10 = 0;
                                if (filters_.minScore10 > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            }
                        }, [this]() -> std::string {
                            return filters_.minScore10 > 0 ? ("* " + formatScore10(filters_.minScore10) + "+")
                                                           : std::string(i18n::kStoreStarsAny);
                        }});
        rows.push_back({i18n::kStoreFilterCustomMax, [this] {
                            std::string init = filters_.maxScore10 > 0
                                                   ? (filters_.maxScore10 % 10 == 0
                                                          ? std::to_string(filters_.maxScore10 / 10)
                                                          : std::to_string(filters_.maxScore10))
                                                   : "";
                            std::string out;
                            if (plat::askText(i18n::kStoreMaxScorePrompt, init, out, true)) {
                                filters_.maxScore10 = parseScore10Input(out);
                                if (filters_.maxScore10 > 0 && filters_.minScore10 > filters_.maxScore10)
                                    filters_.minScore10 = filters_.maxScore10;
                                if (filters_.maxScore10 > 0 && filters_.sortDir == 0) filters_.sortDir = 1;
                            }
                        }, [this]() -> std::string {
                            return filters_.maxScore10 > 0 ? ("* " + formatScore10(filters_.maxScore10))
                                                           : std::string(i18n::kStoreFavUnlimited);
                        }});
    }
    rows.push_back({i18n::kStoreFilterApply, [this] {
                        inDetail_ = false;
                        startCatalog(false);
                    }, nullptr});
    rows.push_back({i18n::kStoreFilterReset, [this] {
                        filters_.reset();
                        inDetail_ = false;
                        startCatalog(false);
                    }, nullptr});
    app.push(new Sheet(app, i18n::kStoreFilterTitle, i18n::kStoreFilterNote, std::move(rows),
                       [this, before] {
                           if (filters_ != before) {
                               inDetail_ = false;
                               startCatalog(false);
                           }
                       }));
}

void Store::enterManualIp() {
    std::string init = host_.empty() ? "https://" : net::buildBaseUrl(host_, port_);
    std::string out;
    if (!plat::askText(i18n::kStoreIpPrompt, init, out)) return;
    std::string h;
    int p = kDefaultPort;
    if (!net::parseEndpoint(out, h, p, kDefaultPort)) {
        h = out;
    }
    inDetail_ = false;
    startConnect(false, h, p);
}

void Store::enterStorePassword(bool retryCatalog) {
    std::string out;
    if (!plat::askText(i18n::kStorePasswordPrompt, password_, out)) return;
    while (!out.empty() && (out.back() == '\r' || out.back() == '\n')) out.pop_back();
    password_ = out;
    S_LOCK();
    saveStoreCfg(host_, port_, nhMode_, password_);
    S_UNLOCK();
    app.toast(i18n::kStorePasswordSaved, App::kGood);
    if (retryCatalog && connected_) {
        if (currentSrcId() != "sd") startCatalog(false);
        else if (inDetail_ && !sdOriginItem_.id.empty() && !vols_.empty()) startCheckSdMissing(vols_[0], true);
    }
}

void Store::openSourceMenu() {
    std::vector<Sheet::Row> rows;
    rows.reserve(sources_.size());
    for (int i = 0; i < (int)sources_.size(); i++) {
        std::string curMark = (i == src_) ? "*" : "";
        rows.push_back({sources_[i].label, [this, i] {
                            app.sound.play(Sfx::Toggle);
                            selectSourceIndex(i);
                        }, nullptr, nullptr, curMark});
    }
    app.push(new Sheet(app, i18n::kStoreChooseSourceTitle, i18n::kStoreChooseSourceNote, std::move(rows)));
}

void Store::openServerMenu() {
    std::string note;
    if (nhentaiOnly_) {
        std::string srvLabel = net::isHttpsHost(host_, port_) ? net::buildBaseUrl(host_, port_) : ("PC " + host_ + ":" + std::to_string(port_));
        note = std::string(nhModeLabel()) + " \xc2\xb7 " +
               (nhUsePc_ ? srvLabel
                         : std::string(i18n::kStoreDirectNote));
    } else {
        std::string srvLabel = net::isHttpsHost(host_, port_) ? net::buildBaseUrl(host_, port_) : (host_ + ":" + std::to_string(port_));
        note = connected_ ? (std::string(i18n::kStoreConnectedToPrefix) + srvLabel)
                          : (net::isRemoteHost(host_, port_)
                                 ? (std::string(i18n::kStoreOffline) + " \xc2\xb7 " + srvLabel)
                                 : std::string(i18n::kStoreStartServerHint));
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
        rows.push_back({std::string(i18n::kStoreSwitchSource) + currentSrcLabel(), [this] { openSourceMenu(); }, nullptr});
        rows.push_back({std::string(i18n::kStoreModePrefix) + nhModeLabel(), [this] { cycleNhMode(); }, nullptr});
        if (nhMode_ != NhMode::DirectOnly) {
            rows.push_back({i18n::kStoreDetectPcWifi, [this] {
                                inDetail_ = false;
                                nhUsePc_ = true;
                                startConnect(true);
                            }, nullptr});
            rows.push_back({i18n::kStoreEnterIpPort, [this] { enterManualIp(); }, nullptr});
            rows.push_back({std::string(i18n::kStorePasswordMenu) +
                                (password_.empty() ? i18n::kStorePasswordEmpty : i18n::kStorePasswordSet),
                            [this] { enterStorePassword(true); }, nullptr});
        }
        rows.push_back({i18n::kStoreReloadCatalog, [this] { inDetail_ = false; query_.clear(); startCatalog(); }, nullptr});
        rows.push_back({i18n::kSettings, [this] { app.push(makeSettings(app)); }, nullptr});
        app.push(new Sheet(app, i18n::kStoreExtraSheetTitle, note, rows));
        return;
    }
    rows.push_back({std::string(i18n::kStoreSwitchSource) + currentSrcLabel(), [this] { openSourceMenu(); }, nullptr});
    rows.push_back({i18n::kStoreDetectPcWifi, [this] { inDetail_ = false; startConnect(true); }, nullptr});
    rows.push_back({i18n::kStoreEnterIpPort, [this] { enterManualIp(); }, nullptr});
    rows.push_back({std::string(i18n::kStorePasswordMenu) +
                        (password_.empty() ? i18n::kStorePasswordEmpty : i18n::kStorePasswordSet),
                    [this] { enterStorePassword(true); }, nullptr});
    rows.push_back({i18n::kStoreReloadCatalog, [this] { inDetail_ = false; query_.clear(); startCatalog(); }, nullptr});
    rows.push_back({i18n::kSettings, [this] { app.push(makeSettings(app)); }, nullptr});
    app.push(new Sheet(app, i18n::kStoreServerSheetTitle, note, rows));
}

void Store::back() {
    if (inDetail_) {
        app.sound.play(Sfx::Back);
        sdAutoPendingConnect_ = false;
        if (!sdMergedView_ && !sdOriginItem_.id.empty() && detailItem_.id != sdOriginItem_.id) {
            openSdItem(sdOriginItem_, true);
            return;
        }
        sdMergedView_ = false;
        sdOriginItem_ = StoreItem();
        inDetail_ = false;
        if (sdDirty_ && currentSrcId() == "sd") {
            sdDirty_ = false;
            int oldS = savedSel_, oldF = savedFirst_;
            loadSdCatalog();
            if (!items_.empty()) {
                sel_ = std::max(0, std::min(oldS, (int)items_.size() - 1));
                first_ = std::max(0, std::min(oldF, std::max(0, (int)items_.size() - kRows)));
            }
        } else {
            sel_ = savedSel_;
            first_ = savedFirst_;
        }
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
        if (listCount() > kRows && startY_ >= kListY && startY_ < kFootY && abs(in.ty - startY_) > 18) {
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

    if (inDetail_ && startY_ >= kTabsY && startY_ < kTabsY + kTabsH) {
        back();
        return kBoth;
    }

    if (startY_ >= kFootY) {
        if (startX_ < 80) {
            app.sound.play(Sfx::Open);
            openSearch();
        } else if (startX_ < 160) {
            app.sound.play(Sfx::Open);
            openServerMenu();
        } else if (startX_ < 240) {
            app.sound.play(Sfx::Open);
            openFilterMenu();
        } else {
            back();
        }
        return kBoth;
    }
    if (!inDetail_ && startY_ >= kTabsY && startY_ < kTabsY + kTabsH) {
        int total = (int)sources_.size();
        if (total > 4) {
            if (startX_ < 14) {
                app.sound.play(Sfx::Toggle);
                selectSourceIndex(src_ - 1);
                return kBoth;
            }
            if (startX_ >= 306) {
                app.sound.play(Sfx::Toggle);
                selectSourceIndex(src_ + 1);
                return kBoth;
            }
            int slot = std::min(3, std::max(0, (startX_ - 14) / 73));
            int tab = tabOffset_ + slot;
            if (tab < total && tab != src_) {
                app.sound.play(Sfx::Toggle);
                selectSourceIndex(tab);
                return kBoth;
            }
            return kNothing;
        }
        int tabW = std::max(1, 320 / std::max(1, total));
        int tab = std::min(total - 1, std::max(0, startX_ / tabW));
        if (tab != src_) {
            app.sound.play(Sfx::Toggle);
            selectSourceIndex(tab);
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
                    activateVolume(sel_);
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
        bool cDone, cOk, cNeedsAuth, catDone, catAppend, catHasNext, catSrcDone, itDone, sdCheckDone, sdAutoInl, covDone, dlDone, dlOk, tBad, unauth, upstreamBusy;
        std::string h, err, st, toast, covId, dlVid, sdOrigId;
        int p = kDefaultPort, catPage = 1;
        std::vector<StoreSourceTab> newSources;
        std::vector<StoreSourceTab> newExtraSources;
        std::vector<StoreSourceTab> newCatSources;
        std::vector<StoreItem> newItems;
        StoreItem newDetail;
        std::vector<StoreVol> newVols;
        StoreVol checkedVol;
        CoverImg newCov;

        S_LOCK();
        cDone = resConnDone_; resConnDone_ = false; cOk = resConnOk_; cNeedsAuth = resConnNeedsAuth_; resConnNeedsAuth_ = false;
        h = resHost_; p = resPort_; err = resErr_; st = resStatus_;
        if (cDone) {
            newSources.swap(resSources_);
            newExtraSources.swap(resExtraSources_);
        }
        toast = resToast_; resToast_.clear(); tBad = resToastBad_;
        unauth = resUnauthorized_; resUnauthorized_ = false;
        upstreamBusy = resUpstreamBusy_; resUpstreamBusy_ = false;
        catDone = resCatDone_; resCatDone_ = false;
        catAppend = resCatAppend_; catPage = resCatPage_; catHasNext = resCatHasNext_;
        catSrcDone = resCatSourcesDone_; resCatSourcesDone_ = false;
        if (catSrcDone) newCatSources.swap(resCatSources_);
        if (catDone) newItems.swap(resItems_);
        itDone = resItemDone_; resItemDone_ = false;
        sdCheckDone = resSdCheckDone_; resSdCheckDone_ = false;
        sdAutoInl = resSdAutoInline_; resSdAutoInline_ = false;
        sdOrigId = resSdOriginId_; resSdOriginId_.clear();
        if (itDone || sdCheckDone) { newDetail = std::move(resDetail_); newVols.swap(resVols_); }
        if (sdCheckDone) checkedVol = std::move(resSdCheckedVol_);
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
                    if (!newExtraSources.empty()) {
                        std::string prevId = currentSrcId();
                        sources_ = std::move(newExtraSources);
                        int matchedIdx = std::min(1, (int)sources_.size() - 1);
                        for (int i = 0; i < (int)sources_.size(); i++) {
                            if (sources_[i].id == prevId) {
                                matchedIdx = i;
                                break;
                            }
                        }
                        src_ = std::max(0, matchedIdx);
                        int vis = std::min(4, (int)sources_.size());
                        if (src_ < tabOffset_) tabOffset_ = src_;
                        if (src_ >= tabOffset_ + vis) tabOffset_ = src_ - vis + 1;
                        tabOffset_ = std::max(0, std::min(tabOffset_, std::max(0, (int)sources_.size() - vis)));
                    }
                    if (cNeedsAuth && password_.empty()) {
                        nhUsePc_ = true;
                        enterStorePassword(true);
                    } else {
                        switchNhBackend(true, true, std::string(i18n::kStoreConnectedPcPrefix) + h);
                        if (inDetail_ && sdAutoPendingConnect_ && currentSrcId() == "sd" && !vols_.empty()) {
                            sdAutoPendingConnect_ = false;
                            startCheckSdMissing(vols_[0], true);
                        }
                    }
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
                if (cOk) {
                    host_ = h;
                    port_ = p;
                    if (!newSources.empty()) {
                        std::string prevId = currentSrcId();
                        sources_ = std::move(newSources);
                        int matchedIdx = 0;
                        for (int i = 0; i < (int)sources_.size(); i++) {
                            if (sources_[i].id == prevId) {
                                matchedIdx = i;
                                break;
                            }
                        }
                        src_ = matchedIdx;
                        int vis = std::min(4, (int)sources_.size());
                        if (src_ < tabOffset_) tabOffset_ = src_;
                        if (src_ >= tabOffset_ + vis) tabOffset_ = src_ - vis + 1;
                        tabOffset_ = std::max(0, std::min(tabOffset_, std::max(0, (int)sources_.size() - vis)));
                    }
                    if (currentSrcId() != "sd") {
                        statusText_ = st;
                        if (cNeedsAuth && password_.empty()) enterStorePassword(true);
                        else startCatalog(false);
                    } else if (inDetail_ && sdAutoPendingConnect_ && !vols_.empty()) {
                        sdAutoPendingConnect_ = false;
                        if (!cNeedsAuth || !password_.empty()) startCheckSdMissing(vols_[0], true);
                    }
                } else if (currentSrcId() != "sd") {
                    statusText_ = st;
                }
            }
            dirty |= kBoth;
        }
        if (catDone) {
            loadingMore_ = false;
            bool needFallbackReload = false;
            if (catSrcDone && !newCatSources.empty()) {
                std::string prevId = currentSrcId();
                sources_ = std::move(newCatSources);
                int matchedIdx = -1;
                for (int i = 0; i < (int)sources_.size(); i++) {
                    if (sources_[i].id == prevId) { matchedIdx = i; break; }
                }
                if (matchedIdx >= 0) {
                    src_ = matchedIdx;
                } else {
                    src_ = std::min(1, (int)sources_.size() - 1);
                    if (err.empty() && newItems.empty() && src_ > 0) needFallbackReload = true;
                }
                int vis = std::min(4, (int)sources_.size());
                if (src_ < tabOffset_) tabOffset_ = src_;
                if (src_ >= tabOffset_ + vis) tabOffset_ = src_ - vis + 1;
                tabOffset_ = std::max(0, std::min(tabOffset_, std::max(0, (int)sources_.size() - vis)));
            }
            if (err.empty()) {
                connected_ = true;
                directBootActive_ = false;
                page_ = catPage;
                hasNext_ = catHasNext && items_.size() < 200;
                if (catAppend) {
                    std::map<std::string, bool> seen;
                    for (const auto& ex : items_) seen[ex.id] = true;
                    int added = 0;
                    for (auto& ni : newItems) {
                        if (!seen.count(ni.id) && items_.size() < 200) {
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
                if (needFallbackReload) startCatalog(false);
            } else if (nhentaiOnly_ && nhUsePc_ && nhMode_ == NhMode::Auto && !unauth && !upstreamBusy) {
                switchNhBackend(false, true, i18n::kStorePcDroppedDirect);
            } else if (!unauth && directBootActive_ && !directBootFallbackTried_ && !nhentaiOnly_ && !net::isRemoteHost(host_, port_)) {
                directBootActive_ = false;
                directBootFallbackTried_ = true;
                startConnect(true);
            } else {
                if (!unauth && directBootActive_) connected_ = false;
                directBootActive_ = false;
                if (!catAppend) {
                    items_.clear();
                    errText_ = err;
                }
                statusText_ = catAppend ? (host_ + " \xc2\xb7 " + std::to_string(items_.size()))
                                        : (connected_ ? std::string(i18n::kStoreError) : std::string(i18n::kStoreOffline));
            }
            dirty |= kBoth;
        }
        if (unauth) {
            enterStorePassword(true);
            dirty |= kBoth;
        }
        if (itDone) {
            sdOriginItem_ = StoreItem();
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
        if (sdCheckDone) {
            if (sdAutoInl) {
                if (inDetail_ && !sdOriginItem_.id.empty() && sdOrigId == sdOriginItem_.id) {
                    if (!newDetail.id.empty()) {
                        std::string sdPathHint = sdOriginItem_.sdFolder ? sdOriginItem_.sdPath : checkedVol.sdPath;
                        matchSdVolumes(newVols, newDetail, sdPathHint);
                        std::vector<StoreVol> missingVols, haveVols;
                        for (const auto& rv : newVols) {
                            if (rv.existsOnSd) haveVols.push_back(rv);
                            else missingVols.push_back(rv);
                        }
                        int missCnt = (int)missingVols.size();
                        std::vector<StoreVol> merged;
                        merged.reserve(newVols.size() + vols_.size());
                        for (auto& mv : missingVols) merged.push_back(std::move(mv));
                        for (auto& hv : haveVols) merged.push_back(std::move(hv));
                        for (const auto& lv : vols_) {
                            if (lv.sdPath.empty()) continue;
                            bool seenPath = false;
                            for (const auto& mv : merged) {
                                if (mv.sdPath == lv.sdPath) { seenPath = true; break; }
                            }
                            if (!seenPath) merged.push_back(lv);
                        }
                        vols_ = std::move(merged);
                        sel_ = first_ = 0;
                        sdMergedView_ = true;
                        detailItem_.source = newDetail.source;
                        if (!newDetail.lang.empty()) detailItem_.lang = newDetail.lang;
                        if (!newDetail.genres.empty()) detailItem_.genres = newDetail.genres;
                        if (!newDetail.desc.empty()) detailItem_.desc = newDetail.desc;
                        if (!newDetail.status.empty()) detailItem_.status = newDetail.status;
                        if (!newDetail.rating.empty()) detailItem_.rating = newDetail.rating;
                        detailItem_.info = newDetail.info;
                        statusText_ = missCnt > 0 ? i18n::storeSdMissingStatus(missCnt, newDetail.source)
                                                  : i18n::storeSdAllPresentStatus(newDetail.source);
                    } else {
                        statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
                    }
                }
                dirty |= kBoth;
            } else if (!newDetail.id.empty()) {
                std::string sdPathHint = sdOriginItem_.sdFolder ? sdOriginItem_.sdPath : checkedVol.sdPath;
                matchSdVolumes(newVols, newDetail, sdPathHint);
                std::vector<StoreVol> missingVols;
                for (const auto& rv : newVols) {
                    if (!rv.existsOnSd) missingVols.push_back(rv);
                }
                int totalCnt = (int)newVols.size();
                int missCnt = (int)missingVols.size();
                int haveCnt = totalCnt - missCnt;
                statusText_ = missCnt > 0 ? i18n::storeSdMissingStatus(missCnt, newDetail.source)
                                          : countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
                std::string note = missCnt == 0
                                       ? i18n::storeSdCheckResultAllHave(newDetail.source, newDetail.lang, totalCnt)
                                       : i18n::storeSdCheckResultMissing(newDetail.source, newDetail.lang, missCnt, totalCnt,
                                                                         compactMissingPreview(missingVols));
                std::vector<Sheet::Row> rows;
                if (missCnt > 0) {
                    rows.push_back({i18n::storeSdShowMissing(missCnt), [this, newDetail, missingVols] {
                                        detailItem_ = newDetail;
                                        vols_ = missingVols;
                                        inDetail_ = true;
                                        sel_ = first_ = 0;
                                        statusText_ = i18n::storeSdMissingStatus((int)vols_.size(), detailItem_.source);
                                        syncCoverCache();
                                    }, nullptr});
                    if (haveCnt > 0) {
                        rows.push_back({i18n::storeSdShowAllVols(totalCnt), [this, newDetail, newVols] {
                                            detailItem_ = newDetail;
                                            vols_ = newVols;
                                            inDetail_ = true;
                                            sel_ = first_ = 0;
                                            statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
                                            syncCoverCache();
                                        }, nullptr});
                    }
                    rows.push_back({i18n::storeSdDownloadAllMissing(missCnt), [this, missingVols] {
                                        for (const auto& mv : missingVols) startDownload(mv);
                                    }, nullptr});
                }
                rows.push_back({i18n::storeSdReadVol(checkedVol.label), [this, checkedVol] {
                                    app.worker.clearQueue();
                                    app.push(makeReader(app, checkedVol.sdPath, checkedVol.sdKey));
                                }, nullptr});
                rows.push_back({i18n::kCancel, nullptr, nullptr});
                app.push(new Sheet(app, newDetail.source + " \xc2\xb7 " + newDetail.title, note, std::move(rows)));
            } else {
                statusText_ = countText((int)vols_.size(), i18n::kVolumeOne, i18n::kVolumeMany);
                app.push(new Sheet(app, checkedVol.label, err.empty() ? std::string(i18n::kStoreSdCheckNotFound) : err,
                                   {{i18n::storeSdReadVol(checkedVol.label), [this, checkedVol] {
                                         app.worker.clearQueue();
                                         app.push(makeReader(app, checkedVol.sdPath, checkedVol.sdKey));
                                     }, nullptr},
                                    {i18n::kCancel, nullptr, nullptr}}));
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
                sdDirty_ = true;
                if (currentSrcId() == "sd" && !inDetail_) {
                    sdDirty_ = false;
                    loadSdCatalog();
                } else {
                    refreshSdFlags();
                }
            }
            dirty |= kBoth;
        }
    }

    if (downloading_.load()) {
        uint64_t cur = dlDone_.load();
        int pr = prepDone_.load();
        bool pph = prepPhase_.load();
        if (cur != lastDlShown_ || pr != lastPrepShown_ || pph != lastPrepPhaseShown_) {
            double now = plat::nowMs();
            uint64_t tot = dlTotal_.load();
            if (pph != lastPrepPhaseShown_ || now - lastDlDrawMs_ >= 400.0 ||
                (tot > 0 && cur >= tot)) {
                lastDlShown_ = cur;
                lastPrepShown_ = pr;
                lastPrepPhaseShown_ = pph;
                lastDlDrawMs_ = now;
                dirty |= kBottom;
            }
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
    if (in.down & kSelect) {
        app.sound.play(Sfx::Open);
        openFilterMenu();
        return kBoth;
    }
    if (in.down & kStart) {
        app.sound.play(Sfx::Open);
        app.push(makeSettings(app));
        return kBoth;
    }
    if (!inDetail_ && (in.down & (kL | kR))) {
        app.sound.play(Sfx::Toggle);
        selectSourceIndex(src_ + ((in.down & kR) ? 1 : -1));
        return kBoth;
    }

    int total = listCount();
    if (in.down & kA && total > 0 &&
        (connected_ || currentSrcId() == "sd" || (inDetail_ && (detailItem_.source == "SD" || !sdOriginItem_.id.empty())))) {
        app.sound.play(Sfx::Open);
        if (!inDetail_ && sel_ == (int)items_.size()) {
            startCatalog(true);
        } else if (inDetail_) {
            activateVolume(sel_);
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
                                                     : (errText_ + (net::isRemoteHost(host_, port_)
                                                                        ? i18n::kStoreRemoteHintSuffix
                                                                        : i18n::kStoreServerHintSuffix)))
                                     : ((nhentaiOnly_ && useDirectNh())
                                            ? std::string(i18n::kStoreNhConnectingMsg)
                                            : (connected_ ? std::string(i18n::kStoreSearchOrFilterMsg)
                                                          : (net::isRemoteHost(host_, port_)
                                                                 ? std::string(i18n::kStoreConnectingSrvMsg)
                                                                 : std::string(i18n::kStoreSearchingPcMsg)))));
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

    const Cover* sdCov = !it->sdCoverPath.empty() ? app.worker.cover(it->sdKey, it->sdCoverPath) : nullptr;
    auto drawCover = [&](const std::string& cid, int edge) {
        if (sdCov && cid == it->id && !sdCov->bad && sdCov->pixels.size() == (size_t)kCoverW * kCoverH) {
            top.slantImage(edge, kCoverW, kCoverH, sdCov->pixels.data());
            return;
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
    const std::string& dispGenres = !it->genres.empty() ? it->genres : (sdCov ? sdCov->genres : it->genres);
    if (!dispGenres.empty()) {
        y += 2;
        for (const auto& l : wrapText(bodyFont, dispGenres, w, 2)) {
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

    // Bottom info strip (source + lang + rating + status/info + selected volume chapters)
    std::string meta = it->source;
    if (!it->lang.empty()) meta += " \xc2\xb7 " + it->lang;
    if (!it->rating.empty()) meta += " \xc2\xb7 *" + it->rating;
    if (inDetail_ && sel_ >= 0 && sel_ < (int)vols_.size() && vols_[sel_].chapters > 0) {
        meta += " \xc2\xb7 " + std::to_string(vols_[sel_].chapters) + " cap.";
        if (vols_[sel_].pages > 0) meta += " (" + std::to_string(vols_[sel_].pages) + "p)";
    } else if (!it->info.empty()) {
        meta += " \xc2\xb7 " + it->info;
    } else if (!it->status.empty()) {
        meta += " \xc2\xb7 " + it->status;
    }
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
        bool isSd = currentSrcId() == "sd";
        std::string title = inDetail_
                                ? detailItem_.title
                                : (isSd ? (nhentaiOnly_ ? std::string(i18n::kStoreHeaderExtraSd) : std::string(i18n::kStoreHeaderSd))
                                        : (currentSrcLabel() + " \xc2\xb7 P." + std::to_string(page_)));
        bool checking = (statusText_ == i18n::kStoreSdChecking);
        int sw = textWidth(bodyFont, statusText_);
        c.text(bodyFont, 10, 2, fitText(bodyFont, title, std::max(80, 296 - sw)), t.text);
        c.text(bodyFont, 310 - sw, 2, statusText_, (checking || (!connected_ && !isSd)) ? t.accent : t.dim);
    }

    // Source tabs (catalog) or back hint bar (detail)
    c.fill({0, kTabsY, 320, kTabsH}, t.tone);
    if (!inDetail_) {
        int totalTabs = (int)sources_.size();
        if (totalTabs > 4) {
            int vis = 4;
            for (int i = 0; i < vis && tabOffset_ + i < totalTabs; i++) {
                int idx = tabOffset_ + i;
                bool on = (idx == src_);
                int tx = 14 + i * 73;
                if (on) c.fill({tx, kTabsY, 73, kTabsH}, t.accent);
                std::string lbl = fitText(bodyFont, sources_[idx].label, 68);
                int lw = textWidth(bodyFont, lbl);
                c.text(bodyFont, tx + (73 - lw) / 2, kTabsY + 3, lbl, on ? Color{255, 255, 255} : kInk);
            }
            c.text(bodyFont, 3, kTabsY + 3, "<", tabOffset_ > 0 ? t.accent : t.dim);
            c.text(bodyFont, 309, kTabsY + 3, ">", (tabOffset_ + 4 < totalTabs) ? t.accent : t.dim);
        } else {
            int tabW = std::max(1, 320 / std::max(1, totalTabs));
            for (int i = 0; i < totalTabs; i++) {
                bool on = (i == src_);
                int tx = i * tabW;
                if (on) c.fill({tx, kTabsY, tabW, kTabsH}, t.accent);
                std::string lbl = fitText(bodyFont, sources_[i].label, tabW - 4);
                int lw = textWidth(bodyFont, lbl);
                c.text(bodyFont, tx + (tabW - lw) / 2, kTabsY + 3, lbl, on ? Color{255, 255, 255} : kInk);
            }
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
        std::string empty = (currentSrcId() == "sd" && !inDetail_)
                                ? (nhentaiOnly_ ? std::string(i18n::kStoreEmptyExtraSd) : std::string(i18n::kStoreEmptySd))
                                : (busy_.load()
                                       ? (nhentaiOnly_ && useDirectNh() ? std::string(i18n::kStoreEmptyNhDoh) : std::string(i18n::kStoreEmptyLoading))
                                       : (!errText_.empty() ? errText_
                                                            : (connected_ ? (inDetail_ ? std::string(i18n::kStoreEmptyChapters)
                                                                                       : (nhentaiOnly_ ? std::string(i18n::kStoreEmptyNhNone) : std::string(i18n::kStoreEmptySearch)))
                                                                          : (net::isRemoteHost(host_, port_)
                                                                                 ? std::string(i18n::kStoreRemoteOffline)
                                                                                 : std::string(i18n::kStoreEmptyOffline)))));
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
                std::string right;
                if (!it.rating.empty()) right = "*" + it.rating;
                if (!it.lang.empty()) {
                    if (!right.empty()) right += " \xc2\xb7 ";
                    right += it.lang;
                }
                int rw = textWidth(bodyFont, right);
                c.text(bodyFont, 18, y + 4, fitText(bodyFont, it.title, 276 - rw),
                       on ? Color{255, 255, 255} : t.text);
                if (rw) c.text(bodyFont, 302 - rw, y + 4, right,
                               on ? Color{255, 255, 255} : t.accent);
            } else {
                const StoreVol& v = vols_[idx];
                std::string right;
                if (v.chapters > 0) {
                    right = std::to_string(v.chapters) + " cap.";
                    if (v.pages > 0) right += " \xc2\xb7 " + std::to_string(v.pages) + "p";
                } else if (v.size) {
                    right = sizeText(v.size);
                } else if (v.pages) {
                    right = std::to_string(v.pages) + "p";
                }
                if (v.existsOnSd) {
                    right = "SD" + (right.empty() ? "" : " \xc2\xb7 " + right);
                } else if (!sdOriginItem_.id.empty()) {
                    right = std::string(i18n::kStoreMissingBadge) + (right.empty() ? "" : " \xc2\xb7 " + right);
                }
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
    static const char* const keys[4] = {"X", "Y", "SEL", "B"};
    const char* const names[4] = {
        i18n::kStoreFootSearch,
        i18n::kStoreFootServer,
        i18n::kStoreFootFilters,
        i18n::kBack,
    };
    for (int i = 0; i < 4; i++) {
        int x = i * 80;
        bool lit = (i == 2 && filters_.active());
        if (lit) c.fill({x + 2, kFootY + 2, 76, 26}, t.tone);
        int kw = textWidth(bodyFont, keys[i]), w = kw + 4 + textWidth(bodyFont, names[i]);
        c.text(bodyFont, x + (80 - w) / 2, kFootY + 5, keys[i], lit ? t.misprint : t.accent);
        c.text(bodyFont, x + (80 - w) / 2 + kw + 4, kFootY + 5, names[i], t.text);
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
