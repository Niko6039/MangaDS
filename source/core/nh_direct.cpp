#include "nh_direct.h"
#include "../i18n.h"
#include "cbz.h"
#include "library.h"
#include "net.h"
#include "strutil.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

#ifdef __3DS__
#include "../platform.h"
#include <3ds.h>
#include <curl/curl.h>
#endif

namespace nh {

#ifndef __3DS__
void cleanup() {}
void logLine(const std::string&) {}
bool search(const std::string&, int, std::vector<Item>&, bool&, std::string& err,
            const std::string&, const std::vector<std::string>&, int, int, const std::string&) {
    err = i18n::kErrNhOnly3ds;
    return false;
}
bool detail(const std::string&, Detail&, std::string& err) {
    err = i18n::kErrNhOnly3ds;
    return false;
}
bool fetchCover(const std::string&, std::vector<uint8_t>&, std::string& err) {
    err = i18n::kErrNhOnly3ds;
    return false;
}
bool downloadCbz(const std::string&, const std::string&, std::string&, std::atomic<int>&,
                 std::atomic<int>&, std::atomic<bool>&, std::string& err) {
    err = i18n::kErrNhOnly3ds;
    return false;
}
#else

static const char* const kUa =
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36";
static const char* const kRef = "https://nhentai.net/";
static const char* const kApiBase = "https://nhentai.net/api/v2";
static const char* const kThumbBase = "https://t.nhentai.net/";
static const char* const kImgBase = "https://i.nhentai.net/";

static LightLock g_lock;
static bool g_lockInit = false;
static CURL* g_coverCurl = nullptr;
static std::map<std::string, Detail> g_detailCache;

struct NhPageCacheEntry {
    double cachedMs = 0.0;
    int numPages = 0;
    int total = 0;
    int perPage = 25;
    std::vector<Item> items;  // raw API order
};

struct NhAscState {
    int nextApiPage = 0;
    std::vector<std::string> seenIds;
};

static std::map<std::string, NhPageCacheEntry> g_nhPageCache;
static std::map<std::string, NhAscState> g_nhAscState;

static void nhLog(const std::string& line) {
#ifdef MANGADS_DEBUG_LOG
    std::string p = std::string(plat::kDataDir) + "/nh_debug.log";
    FILE* f = fopen(p.c_str(), "a");
    if (!f) return;
    fprintf(f, "%s\n", line.c_str());
    fclose(f);
#else
    (void)line;
#endif
}

void logLine(const std::string& line) { nhLog(line); }

static void ensureLock() {
    if (!g_lockInit) {
        LightLock_Init(&g_lock);
        g_lockInit = true;
    }
}

static bool ensureCurl(std::string& err) {
    ensureLock();
    return net::ensureInit(err);
}

void cleanup() {
    ensureLock();
    LightLock_Lock(&g_lock);
    g_detailCache.clear();
    g_nhPageCache.clear();
    g_nhAscState.clear();
    if (g_coverCurl) {
        curl_easy_cleanup(g_coverCurl);
        g_coverCurl = nullptr;
    }
    LightLock_Unlock(&g_lock);
}

// ---- Minimal zero-exception JSON parser ----
struct JVal {
    enum Type { Null, Bool, Num, Str, Arr, Obj } type = Null;
    bool b = false;
    double n = 0;
    std::string s;
    std::vector<JVal> arr;
    std::map<std::string, JVal> obj;

    const JVal* get(const char* key) const {
        if (type != Obj) return nullptr;
        auto it = obj.find(key);
        return it == obj.end() ? nullptr : &it->second;
    }
    std::string asStr() const { return type == Str ? s : ""; }
    int64_t asInt() const { return type == Num ? (int64_t)n : 0; }
};

class JParser {
public:
    JParser(const char* p, const char* end) : p_(p), end_(end) {}
    bool parse(JVal& out) {
        skipWs();
        return parseVal(out, 0);
    }

private:
    const char* p_;
    const char* end_;

    void skipWs() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\r' || *p_ == '\n')) p_++;
    }
    static void appendUtf8(std::string& out, uint32_t cp) {
        if (cp < 0x80) {
            out += (char)cp;
        } else if (cp < 0x800) {
            out += (char)(0xC0 | (cp >> 6));
            out += (char)(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            out += (char)(0xE0 | (cp >> 12));
            out += (char)(0x80 | ((cp >> 6) & 0x3F));
            out += (char)(0x80 | (cp & 0x3F));
        } else {
            out += (char)(0xF0 | (cp >> 18));
            out += (char)(0x80 | ((cp >> 12) & 0x3F));
            out += (char)(0x80 | ((cp >> 6) & 0x3F));
            out += (char)(0x80 | (cp & 0x3F));
        }
    }
    static int hex4(const char* s) {
        int v = 0;
        for (int i = 0; i < 4; i++) {
            char c = s[i];
            v <<= 4;
            if (c >= '0' && c <= '9') v |= c - '0';
            else if (c >= 'a' && c <= 'f') v |= c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') v |= c - 'A' + 10;
            else return -1;
        }
        return v;
    }
    bool parseStr(std::string& out) {
        if (p_ >= end_ || *p_ != '"') return false;
        p_++;
        out.clear();
        while (p_ < end_) {
            char c = *p_++;
            if (c == '"') return true;
            if (c == '\\') {
                if (p_ >= end_) return false;
                char e = *p_++;
                if (e == '"' || e == '\\' || e == '/') out += e;
                else if (e == 'b') out += '\b';
                else if (e == 'f') out += '\f';
                else if (e == 'n') out += '\n';
                else if (e == 'r') out += '\r';
                else if (e == 't') out += '\t';
                else if (e == 'u' && p_ + 4 <= end_) {
                    int cp = hex4(p_);
                    p_ += 4;
                    if (cp < 0) continue;
                    if (cp >= 0xD800 && cp <= 0xDBFF && p_ + 6 <= end_ && p_[0] == '\\' && p_[1] == 'u') {
                        int lo = hex4(p_ + 2);
                        if (lo >= 0xDC00 && lo <= 0xDFFF) {
                            p_ += 6;
                            uint32_t full = 0x10000 + (((uint32_t)(cp - 0xD800) << 10) | (uint32_t)(lo - 0xDC00));
                            appendUtf8(out, full);
                            continue;
                        }
                    }
                    appendUtf8(out, (uint32_t)cp);
                }
            } else {
                out += c;
            }
        }
        return false;
    }
    bool parseVal(JVal& out, int depth) {
        if (depth > 24 || p_ >= end_) return false;
        skipWs();
        if (p_ >= end_) return false;
        char c = *p_;
        if (c == '{') {
            p_++;
            out.type = JVal::Obj;
            skipWs();
            if (p_ < end_ && *p_ == '}') { p_++; return true; }
            while (p_ < end_) {
                skipWs();
                std::string k;
                if (!parseStr(k)) return false;
                skipWs();
                if (p_ >= end_ || *p_ != ':') return false;
                p_++;
                JVal v;
                if (!parseVal(v, depth + 1)) return false;
                out.obj[std::move(k)] = std::move(v);
                skipWs();
                if (p_ < end_ && *p_ == ',') { p_++; continue; }
                if (p_ < end_ && *p_ == '}') { p_++; return true; }
                return false;
            }
            return false;
        }
        if (c == '[') {
            p_++;
            out.type = JVal::Arr;
            skipWs();
            if (p_ < end_ && *p_ == ']') { p_++; return true; }
            while (p_ < end_) {
                JVal v;
                if (!parseVal(v, depth + 1)) return false;
                out.arr.push_back(std::move(v));
                skipWs();
                if (p_ < end_ && *p_ == ',') { p_++; continue; }
                if (p_ < end_ && *p_ == ']') { p_++; return true; }
                return false;
            }
            return false;
        }
        if (c == '"') {
            out.type = JVal::Str;
            return parseStr(out.s);
        }
        if (c == 't' && p_ + 4 <= end_ && memcmp(p_, "true", 4) == 0) {
            p_ += 4; out.type = JVal::Bool; out.b = true; return true;
        }
        if (c == 'f' && p_ + 5 <= end_ && memcmp(p_, "false", 5) == 0) {
            p_ += 5; out.type = JVal::Bool; out.b = false; return true;
        }
        if (c == 'n' && p_ + 4 <= end_ && memcmp(p_, "null", 4) == 0) {
            p_ += 4; out.type = JVal::Null; return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            char* e = nullptr;
            out.n = strtod(p_, &e);
            if (e == p_) return false;
            p_ = e;
            out.type = JVal::Num;
            return true;
        }
        return false;
    }
};

// ---- HTTPS helpers with embedded CA bundle + DoH ----
struct WriteCtx {
    std::vector<uint8_t>* buf;
    size_t maxBytes;
    std::atomic<bool>* cancel;
};

static size_t writeCb(char* ptr, size_t size, size_t nmemb, void* userdata) {
    WriteCtx* ctx = (WriteCtx*)userdata;
    if (ctx->cancel && ctx->cancel->load()) return 0;
    size_t total = size * nmemb;
    if (ctx->buf->size() + total > ctx->maxBytes) return 0;
    ctx->buf->insert(ctx->buf->end(), (uint8_t*)ptr, (uint8_t*)ptr + total);
    return total;
}

static int progressCb(void* userdata, curl_off_t, curl_off_t, curl_off_t, curl_off_t) {
    std::atomic<bool>* cancel = (std::atomic<bool>*)userdata;
    return (cancel && cancel->load()) ? 1 : 0;
}

static bool curlGet(CURL* c, const std::string& url, bool jsonAccept,
                    std::vector<uint8_t>& outBody, long& outCode, std::string& err,
                    size_t maxBytes, int timeoutMs, std::atomic<bool>* cancel) {
    outBody.clear();
    outCode = 0;
    std::string host = net::extractHost(url);
    if (host.empty()) {
        err = i18n::kErrBadUrl;
        return false;
    }
    std::string ip;
    if (!net::resolveDohIpv4(host, ip, err)) {
        nhLog("DOH " + host + " " + err);
        return false;
    }
    nhLog("DOH OK " + host + " -> " + ip);

    std::string resEntry = host + ":443:" + ip;
    struct curl_slist* resolve = curl_slist_append(nullptr, resEntry.c_str());
    struct curl_slist* hdrs = curl_slist_append(nullptr, jsonAccept
                                                             ? "Accept: application/json"
                                                             : "Accept: image/*,*/*");
    hdrs = curl_slist_append(hdrs, (std::string("Referer: ") + kRef).c_str());

    char errbuf[CURL_ERROR_SIZE];
    errbuf[0] = '\0';
    WriteCtx ctx{&outBody, maxBytes, cancel};
    curl_easy_reset(c);
    curl_easy_setopt(c, CURLOPT_ERRORBUFFER, errbuf);
    curl_easy_setopt(c, CURLOPT_URL, url.c_str());
    curl_easy_setopt(c, CURLOPT_RESOLVE, resolve);
    curl_easy_setopt(c, CURLOPT_HTTPHEADER, hdrs);
    curl_easy_setopt(c, CURLOPT_USERAGENT, kUa);
    curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 1L);
    curl_easy_setopt(c, CURLOPT_MAXREDIRS, 3L);
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, writeCb);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, &ctx);
    curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT_MS, 7000L);
    curl_easy_setopt(c, CURLOPT_TIMEOUT_MS, (long)timeoutMs);
    curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L);
    if (cancel) {
        curl_easy_setopt(c, CURLOPT_NOPROGRESS, 0L);
        curl_easy_setopt(c, CURLOPT_XFERINFOFUNCTION, progressCb);
        curl_easy_setopt(c, CURLOPT_XFERINFODATA, cancel);
    }
    net::applyStandardTlsOpts(c);

    CURLcode rc = curl_easy_perform(c);
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &outCode);
    curl_slist_free_all(hdrs);
    curl_slist_free_all(resolve);

    if (cancel && cancel->load()) {
        err = i18n::kCancelled;
        return false;
    }
    if (rc != CURLE_OK) {
        std::string detail = errbuf[0] ? std::string(errbuf) : std::string(curl_easy_strerror(rc));
        nhLog("GET FAIL " + url + " [" + resEntry + "] rc=" + std::to_string((int)rc) +
              " (" + detail + ") http=" + std::to_string((int)outCode));
        err = std::string(i18n::kErrNetShortPrefix) + std::to_string((int)rc) + "): " + detail;
        return false;
    }
    if (outCode == 404) {
        nhLog("GET 404 " + url);
        err = i18n::kErrHttp404;
        return false;
    }
    if (outCode == 429) {
        nhLog("GET 429 " + url);
        err = i18n::kErrHttp429;
        return false;
    }
    if (outCode != 200) {
        nhLog("GET HTTP " + std::to_string((int)outCode) + " " + url);
        err = "HTTP " + std::to_string((int)outCode);
        return false;
    }
    return true;
}

static std::string detectLang(const std::string& title) {
    std::string low = strutil::toLowerAscii(title);
    if (low.find("[italian]") != std::string::npos || low.find("[ita]") != std::string::npos) return "IT";
    if (low.find("[english]") != std::string::npos || low.find("[eng]") != std::string::npos) return "EN";
    if (low.find("[spanish]") != std::string::npos) return "ES";
    if (low.find("[french]") != std::string::npos) return "FR";
    if (low.find("[chinese]") != std::string::npos) return "ZH";
    if (low.find("[japanese]") != std::string::npos) return "JA";
    return "";
}

static std::string extractCode(const std::string& q) {
    size_t u = q.find("nhentai.net/g/");
    if (u != std::string::npos) {
        u += 14;
        std::string digits;
        while (u < q.size() && q[u] >= '0' && q[u] <= '9') digits += q[u++];
        if (!digits.empty()) return digits;
    }
    std::string t = strutil::trimAscii(q);
    if (!t.empty() && t.front() == '#') t.erase(t.begin());
    if (t.rfind("nh:", 0) == 0) t = t.substr(3);
    if (!t.empty() && t.size() <= 8) {
        bool allDigits = true;
        for (char c : t)
            if (c < '0' || c > '9') allDigits = false;
        if (allDigits) return t;
    }
    return "";
}

static std::string lstripSlash(const std::string& s) {
    size_t i = 0;
    while (i < s.size() && s[i] == '/') i++;
    return s.substr(i);
}

static std::string joinCsv(const std::vector<std::string>& v, size_t maxN) {
    std::string out;
    size_t n = std::min(v.size(), maxN);
    for (size_t i = 0; i < n; i++) {
        if (!out.empty()) out += ", ";
        out += v[i];
    }
    return out;
}

static bool parseDetailJson(const std::vector<uint8_t>& body, Detail& out) {
    JVal root;
    JParser parser((const char*)body.data(), (const char*)body.data() + body.size());
    if (!parser.parse(root) || root.type != JVal::Obj) return false;
    const JVal* idv = root.get("id");
    if (!idv) return false;

    out = Detail();
    out.item.code = std::to_string((long long)idv->asInt());

    const JVal* tv = root.get("title");
    std::string title;
    if (tv && tv->type == JVal::Obj) {
        const JVal* pr = tv->get("pretty");
        const JVal* en = tv->get("english");
        const JVal* jp = tv->get("japanese");
        if (pr && !pr->asStr().empty()) title = pr->asStr();
        else if (en && !en->asStr().empty()) title = en->asStr();
        else if (jp && !jp->asStr().empty()) title = jp->asStr();
    } else if (tv && tv->type == JVal::Str) {
        title = tv->s;
    }
    out.item.title = title.empty() ? ("nHentai #" + out.item.code) : title;

    const JVal* cov = root.get("cover");
    if (cov && cov->type == JVal::Obj) {
        const JVal* cp = cov->get("path");
        if (cp && !cp->asStr().empty()) {
            out.fullCoverUrl = std::string(kThumbBase) + lstripSlash(cp->asStr());
            out.item.coverUrl = out.fullCoverUrl;
        }
    }
    const JVal* th = root.get("thumbnail");
    if (th && th->type == JVal::Obj && out.item.coverUrl.empty()) {
        const JVal* tp = th->get("path");
        if (tp && !tp->asStr().empty())
            out.item.coverUrl = std::string(kThumbBase) + lstripSlash(tp->asStr());
    }

    std::vector<std::string> artists, parodies, tags, langs;
    std::string langCode;
    const JVal* tagArr = root.get("tags");
    if (tagArr && tagArr->type == JVal::Arr) {
        for (const auto& t : tagArr->arr) {
            const JVal* tt = t.get("type");
            const JVal* tn = t.get("name");
            if (!tt || !tn) continue;
            std::string type = tt->asStr(), name = tn->asStr();
            if (name.empty()) continue;
            if (type == "artist") artists.push_back(name);
            else if (type == "parody") parodies.push_back(name);
            else if (type == "tag") tags.push_back(name);
            else if (type == "language") {
                langs.push_back(name);
                if (name == "italian") langCode = "IT";
                else if (name == "english" && langCode.empty()) langCode = "EN";
                else if (name == "japanese" && langCode.empty()) langCode = "JA";
            }
        }
    }

    std::vector<std::string> chips;
    if (!artists.empty()) chips.push_back(joinCsv(artists, 2));
    if (!parodies.empty()) chips.push_back(joinCsv(parodies, 2));
    for (size_t i = 0; i < tags.size() && i < 6; i++) chips.push_back(tags[i]);
    out.item.genres = joinCsv(chips, 8);

    const JVal* pv = root.get("pages");
    std::vector<std::pair<int64_t, std::string>> sorted;
    if (pv && pv->type == JVal::Arr) {
        for (const auto& p : pv->arr) {
            const JVal* pp = p.get("path");
            const JVal* pn = p.get("number");
            if (pp && !pp->asStr().empty()) {
                sorted.push_back({pn ? pn->asInt() : (int64_t)sorted.size(), lstripSlash(pp->asStr())});
            }
        }
        std::sort(sorted.begin(), sorted.end(),
                  [](const auto& a, const auto& b) { return a.first < b.first; });
        for (const auto& kv : sorted) out.pageUrls.push_back(std::string(kImgBase) + kv.second);
    }

    const JVal* np = root.get("num_pages");
    const JVal* nf = root.get("num_favorites");
    out.item.pages = np ? (int)np->asInt() : (int)out.pageUrls.size();
    if (out.item.pages == 0) out.item.pages = (int)out.pageUrls.size();
    out.item.favorites = nf ? (int)nf->asInt() : 0;
    out.item.lang = langCode.empty() ? detectLang(out.item.title) : langCode;
    out.item.info = "#" + out.item.code + " \xc2\xb7 " + std::to_string(out.item.pages) + "p";
    out.item.desc = i18n::nhDetailDesc(out.item.code, out.item.favorites, langs.empty() ? "" : joinCsv(langs, 4));
    return true;
}

bool detail(const std::string& code, Detail& outDetail, std::string& err) {
    if (!ensureCurl(err)) return false;
    LightLock_Lock(&g_lock);
    auto cit = g_detailCache.find(code);
    if (cit != g_detailCache.end()) {
        outDetail = cit->second;
        LightLock_Unlock(&g_lock);
        return true;
    }
    LightLock_Unlock(&g_lock);

    CURL* c = curl_easy_init();
    if (!c) { err = i18n::kErrCurlInitShort; return false; }
    std::vector<uint8_t> body;
    long httpCode = 0;
    bool ok = curlGet(c, std::string(kApiBase) + "/galleries/" + code, true, body, httpCode, err,
                      1u << 20, 15000, nullptr);
    curl_easy_cleanup(c);
    if (!ok) return false;
    if (!parseDetailJson(body, outDetail)) {
        err = i18n::kErrBadJson;
        return false;
    }
    LightLock_Lock(&g_lock);
    if (g_detailCache.size() > 24) g_detailCache.clear();
    g_detailCache[code] = outDetail;
    LightLock_Unlock(&g_lock);
    return true;
}



static void parseSearchArray(const JVal* res, std::vector<Item>& out) {
    out.clear();
    if (!res || res->type != JVal::Arr) return;
    for (const auto& obj : res->arr) {
        const JVal* idv = obj.get("id");
        if (!idv) continue;
        const JVal* nf = obj.get("num_favorites");
        int favs = nf ? (int)nf->asInt() : 0;
        Item it;
        it.code = std::to_string((long long)idv->asInt());
        const JVal* en = obj.get("english_title");
        const JVal* jp = obj.get("japanese_title");
        if (en && !en->asStr().empty()) it.title = en->asStr();
        else if (jp && !jp->asStr().empty()) it.title = jp->asStr();
        else it.title = "nHentai #" + it.code;
        const JVal* th = obj.get("thumbnail");
        if (th && !th->asStr().empty()) it.coverUrl = std::string(kThumbBase) + lstripSlash(th->asStr());
        const JVal* np = obj.get("num_pages");
        it.pages = np ? (int)np->asInt() : 0;
        it.favorites = favs;
        it.lang = detectLang(it.title);
        it.info = "#" + it.code + " \xc2\xb7 " + std::to_string(it.pages) + "p";
        it.desc = i18n::nhSearchDesc(it.code, it.pages, it.favorites);
        out.push_back(std::move(it));
    }
}

static bool fetchSearchPageCached(const std::string& cacheKeyPrefix, const std::string& url,
                                  int apiPage, NhPageCacheEntry& outEntry, std::string& err) {
    std::string key = cacheKeyPrefix + "|" + std::to_string(apiPage);
    double now = plat::nowMs();
    LightLock_Lock(&g_lock);
    auto it = g_nhPageCache.find(key);
    if (it != g_nhPageCache.end() && (now - it->second.cachedMs) < 300000.0) {
        outEntry = it->second;
        LightLock_Unlock(&g_lock);
        return true;
    }
    LightLock_Unlock(&g_lock);

    CURL* c = curl_easy_init();
    if (!c) { err = i18n::kErrCurlInitShort; return false; }
    std::vector<uint8_t> body;
    long httpCode = 0;
    bool ok = false;
    for (int attempt = 0; attempt < 3; attempt++) {
        if (attempt > 0) svcSleepThread(1500000000LL * attempt);
        ok = curlGet(c, url, true, body, httpCode, err, 2u << 20, 15000, nullptr);
        if (ok || (httpCode != 429 && httpCode != 503)) break;
    }
    curl_easy_cleanup(c);
    if (!ok) {
        if (httpCode == 429) err = i18n::kErrNhBusy429;
        return false;
    }

    JVal root;
    JParser parser((const char*)body.data(), (const char*)body.data() + body.size());
    if (!parser.parse(root) || root.type != JVal::Obj) {
        err = i18n::kErrBadJson;
        return false;
    }
    const JVal* res = root.get("result");
    if (!res || res->type != JVal::Arr) {
        err = i18n::kErrNoResultField;
        return false;
    }
    outEntry = NhPageCacheEntry();
    outEntry.cachedMs = plat::nowMs();
    const JVal* np = root.get("num_pages");
    const JVal* tot = root.get("total");
    const JVal* pp = root.get("per_page");
    outEntry.numPages = np ? (int)np->asInt() : 0;
    outEntry.total = tot ? (int)tot->asInt() : 0;
    outEntry.perPage = std::max(1, pp ? (int)pp->asInt() : 25);
    parseSearchArray(res, outEntry.items);

    LightLock_Lock(&g_lock);
    if (g_nhPageCache.size() >= 16) g_nhPageCache.clear();
    g_nhPageCache[key] = outEntry;
    LightLock_Unlock(&g_lock);
    return true;
}

bool search(const std::string& query, int page, std::vector<Item>& outItems, bool& outHasNext,
            std::string& err, const std::string& langFilter,
            const std::vector<std::string>& tagsFilter, int minFavorites,
            int maxFavorites, const std::string& sortMode) {
    outItems.clear();
    outHasNext = false;
    if (!ensureCurl(err)) return false;
    page = std::max(1, page);

    std::string code = extractCode(query);
    if (!code.empty()) {
        Detail d;
        if (!detail(code, d, err)) return false;
        outItems.push_back(d.item);
        outHasNext = false;
        return true;
    }

    int minF = std::max(0, minFavorites);
    int maxF = std::max(0, maxFavorites);
    if (maxF > 0 && minF > maxF) std::swap(minF, maxF);

    std::string fullQ = strutil::trimAscii(query);
    if (!langFilter.empty() && langFilter != "all" && langFilter != "auto") {
        std::string lf = strutil::toLowerAscii(langFilter);
        if (lf == "en") lf = "english";
        else if (lf == "ja" || lf == "jp") lf = "japanese";
        else if (lf == "zh" || lf == "cn") lf = "chinese";
        if (!fullQ.empty()) fullQ += ' ';
        if (lf == "it" || lf == "italian") fullQ += "\"[italian]\"";
        else fullQ += "language:" + lf;
    }
    for (const auto& tg : tagsFilter) {
        std::string ts = strutil::trimAscii(tg);
        if (ts.empty()) continue;
        if (!fullQ.empty()) fullQ += ' ';
        if (ts.find(' ') != std::string::npos) fullQ += "tag:\"" + ts + "\"";
        else fullQ += "tag:" + ts;
    }
    if (minF > 0) {
        if (!fullQ.empty()) fullQ += ' ';
        fullQ += "favorites:>=" + std::to_string(minF);
    }
    if (maxF > 0) {
        if (!fullQ.empty()) fullQ += ' ';
        fullQ += "favorites:<=" + std::to_string(maxF);
    }

    std::string sm = strutil::toLowerAscii(strutil::trimAscii(sortMode));
    std::string mode = "date";
    if (sm == "asc" || sm == "min" || sm == "min_to_max") mode = "asc";
    else if (sm == "desc" || sm == "max" || sm == "max_to_min" || sm == "popular") mode = "desc";
    else if (sm == "date" || sm == "recent" || sm == "newest") mode = "date";
    else if (minF > 0 || maxF > 0) mode = "asc";

    auto matchesRange = [&](const Item& it) -> bool {
        if (minF > 0 && it.favorites < minF) return false;
        if (maxF > 0 && it.favorites > maxF) return false;
        return true;
    };

    if (mode == "asc") {
        std::string qUse = fullQ.empty() ? "pages:>0" : fullQ;
        std::string encQ = net::urlEncode(qUse);
        std::string ckPrefix = qUse + "|popular";
        auto makeUrl = [&](int p) {
            return std::string(kApiBase) + "/search?query=" + encQ + "&page=" + std::to_string(p) + "&sort=popular";
        };
        NhPageCacheEntry firstEntry;
        if (!fetchSearchPageCached(ckPrefix, makeUrl(1), 1, firstEntry, err)) return false;
        int numPages = firstEntry.numPages;
        if (numPages <= 0) return true;

        NhAscState st;
        LightLock_Lock(&g_lock);
        if (page == 1 || g_nhAscState.find(qUse) == g_nhAscState.end()) {
            st.nextApiPage = std::max(1, numPages - (page - 1));
        } else {
            st = g_nhAscState[qUse];
        }
        LightLock_Unlock(&g_lock);

        auto alreadySeen = [&](const std::string& codeStr) -> bool {
            return std::find(st.seenIds.begin(), st.seenIds.end(), codeStr) != st.seenIds.end();
        };

        std::vector<Item> collected;
        int curAp = st.nextApiPage;
        int fetches = 0;
        while (curAp >= 1 && fetches < 2 && collected.size() < 12) {
            NhPageCacheEntry pg;
            if (curAp == 1) pg = firstEntry;
            else if (!fetchSearchPageCached(ckPrefix, makeUrl(curAp), curAp, pg, err)) return false;
            fetches++;
            curAp--;
            for (int idx = (int)pg.items.size() - 1; idx >= 0; idx--) {
                const Item& it = pg.items[idx];
                if (!matchesRange(it) || alreadySeen(it.code)) continue;
                st.seenIds.push_back(it.code);
                collected.push_back(it);
            }
        }
        std::stable_sort(collected.begin(), collected.end(), [](const Item& a, const Item& b) {
            return a.favorites < b.favorites;
        });
        st.nextApiPage = curAp;
        if (st.seenIds.size() > 1000) {
            st.seenIds.erase(st.seenIds.begin(), st.seenIds.end() - 400);
        }
        LightLock_Lock(&g_lock);
        g_nhAscState[qUse] = std::move(st);
        LightLock_Unlock(&g_lock);
        outItems = std::move(collected);
        outHasNext = (curAp >= 1);
        return true;
    }

    std::string url;
    std::string qUse = fullQ.empty() ? "pages:>0" : fullQ;
    std::string cacheGroup;
    if (mode == "desc") {
        url = std::string(kApiBase) + "/search?query=" + net::urlEncode(qUse) +
              "&page=" + std::to_string(page) + "&sort=popular";
        cacheGroup = qUse + "|popular";
    } else if (fullQ.empty()) {
        url = std::string(kApiBase) + "/galleries?page=" + std::to_string(page);
        cacheGroup = "|galleries";
    } else {
        url = std::string(kApiBase) + "/search?query=" + net::urlEncode(qUse) +
              "&page=" + std::to_string(page) + "&sort=date";
        cacheGroup = qUse + "|date";
    }

    NhPageCacheEntry pg;
    if (!fetchSearchPageCached(cacheGroup, url, page, pg, err)) return false;
    for (const auto& it : pg.items) {
        if (matchesRange(it)) outItems.push_back(it);
    }
    if (mode == "desc" && outItems.size() > 1) {
        std::stable_sort(outItems.begin(), outItems.end(), [](const Item& a, const Item& b) {
            return a.favorites > b.favorites;
        });
    }
    outHasNext = !pg.items.empty() && (pg.numPages > 0 ? page < pg.numPages : pg.items.size() >= 20);
    return true;
}

bool fetchCover(const std::string& url, std::vector<uint8_t>& outBytes, std::string& err) {
    if (url.empty()) { err = i18n::kErrNoCover; return false; }
    if (!ensureCurl(err)) return false;
    // Reuse a persistent easy handle so TCP + TLS 1.2 session stay warm across covers.
    if (!g_coverCurl) {
        g_coverCurl = curl_easy_init();
        if (!g_coverCurl) { err = i18n::kErrCurlInitShort; return false; }
    }
    long httpCode = 0;
    bool ok = curlGet(g_coverCurl, url, false, outBytes, httpCode, err, 384 * 1024, 12000, nullptr);
    if (!ok) {
        nhLog("COVER FAIL " + url + " -> " + err);
        // Reset handle on transport error so next request starts clean.
        curl_easy_cleanup(g_coverCurl);
        g_coverCurl = nullptr;
    }
    return ok && !outBytes.empty();
}

static const char* sniffExt(const std::vector<uint8_t>& d) {
    if (d.size() >= 12 && memcmp(d.data(), "RIFF", 4) == 0 && memcmp(d.data() + 8, "WEBP", 4) == 0)
        return ".webp";
    if (d.size() >= 4 && d[0] == 0x89 && d[1] == 0x50 && d[2] == 0x4E && d[3] == 0x47)
        return ".png";
    return ".jpg";
}

bool downloadCbz(const std::string& code, const std::string& tmpPath, std::string& outFilename,
                 std::atomic<int>& donePages, std::atomic<int>& totalPages,
                 std::atomic<bool>& cancel, std::string& err) {
    Detail det;
    if (!detail(code, det, err)) return false;
    if (det.pageUrls.empty()) {
        err = i18n::kErrNoPagesFound;
        return false;
    }
    outFilename = cleanName("#" + det.item.code + " - " + det.item.title) + ".cbz";
    if (outFilename.size() > 96) {
        outFilename = cleanName("#" + det.item.code + " - " + det.item.title.substr(0, 72)) + ".cbz";
    }

    bool ok = true;
    bool createdTmp = false;
    {
        ZipWriter zip(tmpPath);
        if (!zip.ok()) {
            err = i18n::kErrSdWrite;
            return false;
        }
        createdTmp = true;

        CURL* c = curl_easy_init();
        if (!c) {
            err = i18n::kErrCurlInitShort;
            ok = false;
        } else {
            int total = (int)det.pageUrls.size();
            totalPages = total;
            donePages = 0;

            // Optional real cover as page 0000
            std::string covUrl = det.fullCoverUrl.empty() ? det.item.coverUrl : det.fullCoverUrl;
            bool hasCover = false;
            if (!covUrl.empty() && !cancel.load()) {
                std::vector<uint8_t> cov;
                long httpCode = 0;
                std::string cerr;
                if (curlGet(c, covUrl, false, cov, httpCode, cerr, 1u << 20, 12000, &cancel) && !cov.empty()) {
                    std::string cname = std::string("0000_cover") + sniffExt(cov);
                    if (zip.add(cname, cov)) hasCover = true;
                }
            }

            std::vector<uint8_t> page;
            for (int i = 0; i < total && ok; i++) {
                if (cancel.load()) { ok = false; err = i18n::kStoreDlCancelled; break; }
                long httpCode = 0;
                if (!curlGet(c, det.pageUrls[i], false, page, httpCode, err, 8u << 20, 25000, &cancel)) {
                    ok = false;
                    break;
                }
                char nameBuf[32];
                snprintf(nameBuf, sizeof nameBuf, "%04d%s", i + 1, sniffExt(page));
                if (!zip.add(nameBuf, page)) {
                    ok = false;
                    err = i18n::kErrNetSdFull;
                    break;
                }
                donePages = i + 1;
            }

            if (ok) {
                std::string xml = "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<ComicInfo>\n"
                                  "  <Series>nHentai</Series>\n"
                                  "  <Title>" + strutil::xmlEscape(det.item.title) + "</Title>\n"
                                  "  <Genre>" + strutil::xmlEscape(det.item.genres) + "</Genre>\n"
                                  "  <Summary>" + strutil::xmlEscape(det.item.desc) + "</Summary>\n"
                                  "  <LanguageISO>" + strutil::xmlEscape(det.item.lang) + "</LanguageISO>\n"
                                  "  <PageCount>" + std::to_string(total + (hasCover ? 1 : 0)) + "</PageCount>\n"
                                  "</ComicInfo>\n";
                if (!zip.add("ComicInfo.xml", (const uint8_t*)xml.data(), xml.size())) {
                    ok = false;
                    err = i18n::kErrNetSdFull;
                }
            }
            if (ok && !zip.finish()) {
                ok = false;
                err = zip.closeFailed() ? i18n::kErrNetSdClose : i18n::kErrNetSdFull;
            }

            curl_easy_cleanup(c);
        }
    }
    if (createdTmp && !ok) remove(tmpPath.c_str());
    return ok;
}

#endif

}  // namespace nh
