#pragma once
// Protocol types, wire parsers, store config persistence and cover cache helpers for Store UI.

#include "../core/image.h"
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace store_proto {

constexpr int kDiscPort = 8788;
constexpr int kDefaultPort = 8787;

struct StoreSourceTab {
    std::string id;
    std::string label;
};

struct StoreItem {
    std::string id, title, source, genres, desc, status, lang, info, rating;
    bool hasCover = false;
    bool sdFolder = false;
    uint64_t sdKey = 0;
    std::string sdPath, sdCoverPath;
};

struct StoreVol {
    std::string id, label, folder, filename;
    uint64_t size = 0;
    int pages = 0;
    int chapters = 0;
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

enum class JobKind { None, Connect, Catalog, Item, ResolveSd, Cover, Download };

enum class NhMode { Auto = 0, PcOnly = 1, DirectOnly = 2 };

struct StoreFilters {
    int ratingLevel = 0;  // Regular: 0=Any, 1=6+, 2=7+, 3=8+, 4=9+ | MWAdult: 0=Any, 1=5+, 2=6+, 3=7+, 4=8+, 5=9+
    int minFav = 0;       // Extra (nHentai): soglia minima preferiti (0 = qualsiasi)
    int maxFav = 0;       // Extra (nHentai): soglia massima preferiti (0 = nessun limite)
    int sortDir = 0;      // 0=Auto, 1=MinToMax, 2=MaxToMin, 3=Recent
    std::string lang;     // Regular: "", "all", "it", "en", "fr" | Extra: "", "english", "japanese", "chinese", "italian"
    std::vector<std::string> terms;  // Generi (Regular) o Tag (Extra)

    bool active() const {
        return ratingLevel > 0 || minFav > 0 || maxFav > 0 || sortDir > 0 || !lang.empty() || !terms.empty();
    }
    bool operator!=(const StoreFilters& o) const {
        return ratingLevel != o.ratingLevel || minFav != o.minFav || maxFav != o.maxFav ||
               sortDir != o.sortDir || lang != o.lang || terms != o.terms;
    }
    void reset() {
        ratingLevel = 0;
        minFav = 0;
        maxFav = 0;
        sortDir = 0;
        lang.clear();
        terms.clear();
    }
    int effectiveSort(bool isExtra) const {
        if (sortDir != 0) return sortDir;
        if (isExtra && (minFav > 0 || maxFav > 0 || ratingLevel > 0)) return 1;  // Min -> Max di default con filtro attivo
        if (!isExtra && ratingLevel > 0) return 2;
        return 3;
    }
    std::string termsCsv() const;
};

struct JobReq {
    JobKind kind = JobKind::None;
    int src = 0;
    std::string srcId;
    int page = 1;
    bool append = false;
    bool directNh = false;
    bool fastProbe = false;
    std::string query;
    StoreFilters filters;
    std::string itemId;
    std::string coverId;
    std::string sdWeb;
    std::string sdSrcHint;
    std::string sdLang;
    std::string sdOriginId;
    bool sdAutoInline = false;
    StoreVol vol;
    bool forceDiscover = false;
    std::string manualHost;
    int manualPort = kDefaultPort;
};

const std::vector<std::string>& standardGenres();
const std::vector<std::string>& popularNhTags();
std::vector<std::string> parseSuggestLines(const std::vector<uint8_t>& body);

struct PwTxtOverride {
    bool hasPassword = false;
    std::string password;
    bool hasExtraPin = false;
    std::string extraPin;
    bool hasUrl = false;
    std::string url;
};

PwTxtOverride parsePwTxtContent(const std::string& content);
PwTxtOverride loadPwTxtOverride();

std::string defaultStorePassword();
std::string defaultStoreUrl();
std::string defaultExtraPin();
std::string withPw(const std::string& path, const std::string& pw);
std::vector<StoreSourceTab> parseSourcesSpec(const std::string& spec, const char* sdLabel, const char* allLabel, bool skipExtra = false);
std::vector<StoreSourceTab> parsePingSources(const std::string& pingBody, const char* sdLabel, const char* allLabel);
std::vector<StoreSourceTab> parsePingExtraSources(const std::string& pingBody, const char* sdLabel);
void loadStoreCfg(std::string& host, int& port, NhMode& nhMode, std::string& password);
void saveStoreCfg(const std::string& host, int port, NhMode nhMode, const std::string& password);

std::string unescapeField(const std::string& s);
std::string cleanRelPath(const std::string& path);
std::string xmlTag(const std::string& xml, const char* tag);
bool containsLower(const std::string& hay, const std::string& needleLower);
void parseLines(const std::vector<uint8_t>& body, std::vector<std::string>& lines);
void parseCatalog(const std::vector<uint8_t>& body, std::vector<StoreItem>& out, int& outPage, bool& outHasNext);
bool parseItemDetail(const std::vector<uint8_t>& body, StoreItem& outItem, std::vector<StoreVol>& outVols);
void logStore(const std::string& line);

std::string nhCoverCachePath(const std::string& coverId);
bool readSmallFile(const std::string& path, std::vector<uint8_t>& out, size_t maxBytes);
void saveCoverCache(const std::string& path, const std::vector<uint8_t>& jpg);

Bitmap cropRgb(const Bitmap& b, int w, int h);
std::vector<uint16_t> to565(const Bitmap& b, int w, int h);

}  // namespace store_proto
