#include "store_proto.h"

#include "../core/library.h"
#include "../core/net.h"
#include "../platform.h"
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sys/stat.h>

namespace store_proto {

namespace {

std::string storeConfigPath() { return std::string(plat::kDataDir) + "/store.txt"; }

std::string nhCoverCacheDir() { return std::string(plat::kDataDir) + "/nh_covers"; }

std::string unescapeXml(const std::string& s) {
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

void parseKv(const std::string& line, StoreItem& it) {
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
    else if (k == "rating") it.rating = unescapeField(v);
    else if (k == "cover") it.hasCover = (v == "1");
}

void parseVolKv(const std::string& line, StoreVol& v) {
    size_t eq = line.find('=');
    if (eq == std::string::npos) return;
    std::string k = line.substr(0, eq), val = line.substr(eq + 1);
    if (k == "id") v.id = val;
    else if (k == "label") v.label = unescapeField(val);
    else if (k == "folder") v.folder = unescapeField(val);
    else if (k == "filename") v.filename = unescapeField(val);
    else if (k == "size") v.size = strtoull(val.c_str(), nullptr, 10);
    else if (k == "pages") v.pages = atoi(val.c_str());
    else if (k == "chapters") v.chapters = atoi(val.c_str());
}

}  // namespace

std::string unescapeField(const std::string& s) {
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

std::string cleanRelPath(const std::string& path) {
    std::string out;
    size_t i = 0;
    while (i < path.size()) {
        size_t sep = path.find_first_of("/\\", i);
        std::string seg = (sep == std::string::npos) ? path.substr(i) : path.substr(i, sep - i);
        std::string cleaned = cleanName(seg);
        if (!cleaned.empty()) {
            if (!out.empty()) out += '/';
            out += cleaned;
        }
        if (sep == std::string::npos) break;
        i = sep + 1;
    }
    return out;
}

void parseLines(const std::vector<uint8_t>& body, std::vector<std::string>& lines) {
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

static bool isSixDigitsStr(const std::string& s) {
    if (s.size() != 6) return false;
    for (unsigned char ch : s) {
        if (ch < '0' || ch > '9') return false;
    }
    return true;
}

static std::string trimWs(const std::string& s) {
    size_t b = 0;
    while (b < s.size() && (s[b] == ' ' || s[b] == '\t' || s[b] == '\r' || s[b] == '\n')) b++;
    size_t e = s.size();
    while (e > b && (s[e - 1] == ' ' || s[e - 1] == '\t' || s[e - 1] == '\r' || s[e - 1] == '\n')) e--;
    return s.substr(b, e - b);
}

static std::string lowerAsciiStr(const std::string& s) {
    std::string out = s;
    for (char& ch : out) ch = (char)std::tolower((unsigned char)ch);
    return out;
}

PwTxtOverride parsePwTxtContent(const std::string& content) {
    PwTxtOverride ov;
    std::string raw = content;
    if (raw.size() >= 3 && (unsigned char)raw[0] == 0xEF && (unsigned char)raw[1] == 0xBB &&
        (unsigned char)raw[2] == 0xBF) {
        raw.erase(0, 3);
    }
    size_t pos = 0;
    while (pos < raw.size()) {
        size_t nl = raw.find('\n', pos);
        std::string line = trimWs((nl == std::string::npos) ? raw.substr(pos) : raw.substr(pos, nl - pos));
        pos = (nl == std::string::npos) ? raw.size() : nl + 1;
        if (line.empty() || line[0] == '#' || line[0] == ';') continue;

        size_t sep = line.find_first_of("=:");
        bool matchedKey = false;
        if (sep != std::string::npos) {
            std::string key = lowerAsciiStr(trimWs(line.substr(0, sep)));
            std::string val = trimWs(line.substr(sep + 1));
            if (key == "pw" || key == "password" || key == "store_password") {
                matchedKey = true;
                if (!val.empty()) {
                    ov.hasPassword = true;
                    ov.password = val;
                }
            } else if (key == "pin" || key == "extra_pin") {
                matchedKey = true;
                if (isSixDigitsStr(val)) {
                    ov.hasExtraPin = true;
                    ov.extraPin = val;
                }
            } else if (key == "url" || key == "server") {
                matchedKey = true;
                if (val.find("://") != std::string::npos) {
                    ov.hasUrl = true;
                    ov.url = val;
                }
            }
        }
        if (matchedKey) continue;

        std::string low = lowerAsciiStr(line);
        if (low.rfind("http://", 0) == 0 || low.rfind("https://", 0) == 0) {
            if (!ov.hasUrl) {
                ov.hasUrl = true;
                ov.url = line;
            }
        } else if (!ov.hasPassword) {
            ov.hasPassword = true;
            ov.password = line;
        } else if (isSixDigitsStr(line) && !ov.hasExtraPin) {
            ov.hasExtraPin = true;
            ov.extraPin = line;
        }
    }
    return ov;
}

PwTxtOverride loadPwTxtOverride() {
    const std::string cands[2] = {
        std::string(plat::kDataDir) + "/pw.txt",
        "sdmc:/pw.txt",
    };
    std::vector<uint8_t> bytes;
    for (const std::string& p : cands) {
        bytes.clear();
        if (readSmallFile(p, bytes, 4096) && !bytes.empty()) {
            std::string text((const char*)bytes.data(), bytes.size());
            PwTxtOverride ov = parsePwTxtContent(text);
            if (ov.hasPassword || ov.hasExtraPin || ov.hasUrl) return ov;
        }
    }
    return PwTxtOverride();
}

void loadStoreCfg(std::string& host, int& port, NhMode& nhMode, std::string& password) {
    host.clear();
    port = kDefaultPort;
    nhMode = NhMode::Auto;
    std::string curDefUrl = defaultStoreUrl();
    std::string curDefPw = defaultStorePassword();
    password = curDefPw;

    bool hasPwLine = false;
    bool hasDefUrlLine = false;
    bool hasDefPwLine = false;
    std::string storedDefUrl;
    std::string storedDefPw;

    FILE* f = fopen(storeConfigPath().c_str(), "r");
    if (f) {
        char line[256];
        while (fgets(line, sizeof line, f)) {
            size_t len = strlen(line);
            while (len > 0 && (line[len - 1] == '\r' || line[len - 1] == '\n')) line[--len] = '\0';
            char buf[200] = "";
            int v = 0;
            if (strncmp(line, "defurl ", 7) == 0) {
                storedDefUrl = line + 7;
                hasDefUrlLine = true;
            } else if (strcmp(line, "defurl") == 0) {
                storedDefUrl.clear();
                hasDefUrlLine = true;
            } else if (strncmp(line, "defpw ", 6) == 0) {
                storedDefPw = line + 6;
                hasDefPwLine = true;
            } else if (strcmp(line, "defpw") == 0) {
                storedDefPw.clear();
                hasDefPwLine = true;
            } else if (strncmp(line, "pw ", 3) == 0) {
                password = line + 3;
                hasPwLine = true;
            } else if (strcmp(line, "pw") == 0) {
                password.clear();
                hasPwLine = true;
            } else if (sscanf(line, "nhmode %d", &v) == 1) {
                if (v >= 0 && v <= 2) nhMode = (NhMode)v;
            } else if (host.empty() && sscanf(line, "%199s %d", buf, &v) >= 1 &&
                       strcmp(buf, "nhmode") != 0 && strcmp(buf, "defurl") != 0 && strcmp(buf, "defpw") != 0) {
                std::string parsedH;
                int parsedP = kDefaultPort;
                if (net::parseEndpoint(buf, parsedH, parsedP, kDefaultPort)) {
                    host = parsedH;
                    port = (v > 0 && v < 65536) ? v : parsedP;
                    if (port == 443 && host.rfind("https://", 0) != 0) host = "https://" + host;
                }
            }
        }
        fclose(f);
    }

    if ((!hasDefUrlLine && !curDefUrl.empty()) || (hasDefUrlLine && storedDefUrl != curDefUrl)) {
        host.clear();
        port = kDefaultPort;
    }
    if ((!hasDefPwLine && !curDefPw.empty()) || (hasDefPwLine && storedDefPw != curDefPw)) {
        password = curDefPw;
        hasPwLine = false;
    }

    if (host.empty() && !curDefUrl.empty()) {
        net::parseEndpoint(curDefUrl, host, port, kDefaultPort);
    }
    if (!hasPwLine && password.empty()) password = curDefPw;

    PwTxtOverride ov = loadPwTxtOverride();
    if (ov.hasUrl) {
        std::string parsedH;
        int parsedP = kDefaultPort;
        if (net::parseEndpoint(ov.url, parsedH, parsedP, kDefaultPort)) {
            host = parsedH;
            port = parsedP;
        }
    }
    if (ov.hasPassword) password = ov.password;
}

void saveStoreCfg(const std::string& host, int port, NhMode nhMode, const std::string& password) {
    FILE* f = fopen(storeConfigPath().c_str(), "w");
    if (!f) return;
    if (!host.empty()) fprintf(f, "%s %d\n", host.c_str(), port);
    fprintf(f, "nhmode %d\n", (int)nhMode);
    fprintf(f, "pw %s\n", password.c_str());
    fprintf(f, "defurl %s\n", defaultStoreUrl().c_str());
    fprintf(f, "defpw %s\n", defaultStorePassword().c_str());
    fclose(f);
}

static std::string decodeHexEnv(const char* hex) {
    std::string out;
    auto hexVal = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    for (size_t i = 0; hex[i] && hex[i + 1]; i += 2) {
        int hi = hexVal(hex[i]), lo = hexVal(hex[i + 1]);
        if (hi < 0 || lo < 0) break;
        out.push_back((char)((hi << 4) | lo));
    }
    return out;
}

std::string defaultStorePassword() {
#ifdef MANGADS_STORE_PW_HEX
    return decodeHexEnv(MANGADS_STORE_PW_HEX);
#else
    return "";
#endif
}

std::string defaultStoreUrl() {
#ifdef MANGADS_STORE_URL_HEX
    return decodeHexEnv(MANGADS_STORE_URL_HEX);
#else
    return "";
#endif
}

std::string defaultExtraPin() {
#ifdef MANGADS_EXTRA_PIN_HEX
    return decodeHexEnv(MANGADS_EXTRA_PIN_HEX);
#else
    return "277353";
#endif
}

std::string withPw(const std::string& path, const std::string& pw) {
    if (pw.empty()) return path;
    char sep = (path.find('?') != std::string::npos) ? '&' : '?';
    return path + sep + "pw=" + net::urlEncode(pw);
}

std::vector<StoreSourceTab> parsePingSources(const std::string& pingBody, const char* sdLabel, const char* allLabel) {
    std::vector<StoreSourceTab> out;
    out.push_back({"sd", sdLabel ? sdLabel : "SD"});
    size_t curLine = 0;
    std::string spec;
    while (curLine < pingBody.size()) {
        size_t nl = pingBody.find_first_of("\r\n", curLine);
        std::string line = (nl == std::string::npos) ? pingBody.substr(curLine) : pingBody.substr(curLine, nl - curLine);
        if (line.rfind("sources=", 0) == 0) {
            spec = line.substr(8);
            break;
        }
        if (nl == std::string::npos) break;
        curLine = nl + 1;
    }
    if (spec.empty()) return out;
    size_t cur = 0;
    while (cur < spec.size()) {
        size_t comma = spec.find(',', cur);
        std::string tok = (comma == std::string::npos) ? spec.substr(cur) : spec.substr(cur, comma - cur);
        size_t col = tok.find(':');
        if (col != std::string::npos && col > 0) {
            std::string sid = tok.substr(0, col);
            std::string lbl = tok.substr(col + 1);
            if (sid == "all" && allLabel) lbl = allLabel;
            if (!lbl.empty()) out.push_back({sid, lbl});
        }
        if (comma == std::string::npos) break;
        cur = comma + 1;
    }
    return out;
}

std::vector<StoreSourceTab> parsePingExtraSources(const std::string& pingBody, const char* sdLabel) {
    std::vector<StoreSourceTab> out;
    out.push_back({"sd", sdLabel ? sdLabel : "SD"});
    size_t curLine = 0;
    std::string spec;
    while (curLine < pingBody.size()) {
        size_t nl = pingBody.find_first_of("\r\n", curLine);
        std::string line = (nl == std::string::npos) ? pingBody.substr(curLine) : pingBody.substr(curLine, nl - curLine);
        if (line.rfind("extra_sources=", 0) == 0) {
            spec = line.substr(14);
            break;
        }
        if (nl == std::string::npos) break;
        curLine = nl + 1;
    }
    if (spec.empty()) return out;
    size_t cur = 0;
    while (cur < spec.size()) {
        size_t comma = spec.find(',', cur);
        std::string tok = (comma == std::string::npos) ? spec.substr(cur) : spec.substr(cur, comma - cur);
        size_t col = tok.find(':');
        if (col != std::string::npos && col > 0) {
            std::string sid = tok.substr(0, col);
            std::string lbl = tok.substr(col + 1);
            if (sid != "extra" && sid != "all" && !lbl.empty()) {
                out.push_back({sid, lbl});
            }
        }
        if (comma == std::string::npos) break;
        cur = comma + 1;
    }
    return out;
}

std::string xmlTag(const std::string& xml, const char* tag) {
    std::string open = std::string("<") + tag + ">";
    std::string close = std::string("</") + tag + ">";
    size_t a = xml.find(open);
    if (a == std::string::npos) return "";
    a += open.size();
    size_t b = xml.find(close, a);
    if (b == std::string::npos || b <= a) return "";
    return unescapeXml(xml.substr(a, b - a));
}

bool containsLower(const std::string& hay, const std::string& needleLower) {
    if (needleLower.empty()) return true;
    std::string h;
    h.reserve(hay.size());
    for (unsigned char c : hay) h += (char)tolower(c);
    return h.find(needleLower) != std::string::npos;
}

void parseCatalog(const std::vector<uint8_t>& body, std::vector<StoreItem>& out, int& outPage, bool& outHasNext) {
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

void logStore(const std::string& line) {
    std::string p = std::string(plat::kDataDir) + "/store_debug.log";
    FILE* f = fopen(p.c_str(), "a");
    if (!f) return;
    fprintf(f, "%s\n", line.c_str());
    fclose(f);
}

bool parseItemDetail(const std::vector<uint8_t>& body, StoreItem& outItem, std::vector<StoreVol>& outVols) {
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
            if (mode == 1) {
                outItem = item;
            } else if (mode == 2 && !vol.id.empty()) {
                std::string f = cleanRelPath(vol.folder);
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

std::string nhCoverCachePath(const std::string& coverId) {
    if (coverId.rfind("nh:", 0) != 0) return "";
    std::string code = cleanName(coverId.substr(3));
    if (code.empty()) return "";
    return nhCoverCacheDir() + "/" + code + ".jpg";
}

bool readSmallFile(const std::string& path, std::vector<uint8_t>& out, size_t maxBytes) {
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

void saveCoverCache(const std::string& path, const std::vector<uint8_t>& jpg) {
    if (path.empty() || jpg.empty()) return;
    mkdir(nhCoverCacheDir().c_str(), 0777);
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return;
    fwrite(jpg.data(), 1, jpg.size(), f);
    fclose(f);
}

Bitmap cropRgb(const Bitmap& b, int w, int h) {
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

std::vector<uint16_t> to565(const Bitmap& b, int w, int h) {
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

std::string StoreFilters::termsCsv() const {
    std::string out;
    for (size_t i = 0; i < terms.size(); i++) {
        if (i) out += ',';
        out += terms[i];
    }
    return out;
}

const std::vector<std::string>& standardGenres() {
    static const std::vector<std::string> kGenres = {
        "Adulti", "Arti Marziali", "Avventura", "Azione",
        "Commedia", "Doujinshi", "Drammatico", "Ecchi",
        "Fantasy", "Gender Bender", "Harem", "Hentai",
        "Horror", "Josei", "Lolicon", "Maturo",
        "Mecha", "Mistero", "Psicologico", "Romantico",
        "Sci-fi", "Scolastico", "Seinen", "Shotacon",
        "Shoujo", "Shoujo Ai", "Shounen", "Shounen Ai",
        "Slice of Life", "Smut", "Soprannaturale", "Sport",
        "Storico", "Tragico", "Yaoi", "Yuri",
    };
    return kGenres;
}

const std::vector<std::string>& popularNhTags() {
    static const std::vector<std::string> kTags = {
        "full color", "uncensored", "translated", "sole female",
        "sole male", "vanilla", "milf", "schoolgirl uniform",
        "stockings", "glasses", "tankoubon", "anthology",
        "netorare", "yuri", "yaoi", "futanari",
        "maid", "swimsuit", "bikini", "cheating",
        "elf", "demon girl", "catgirl", "bbm",
        "anal", "nakadashi", "ahegao", "bondage",
        "femdom", "harem", "tsundere", "incest",
        "teacher", "nurse", "waitress", "tall girl",
    };
    return kTags;
}

std::vector<std::string> parseSuggestLines(const std::vector<uint8_t>& body) {
    std::vector<std::string> lines, out;
    parseLines(body, lines);
    for (size_t i = 0; i < lines.size(); i++) {
        if (i == 0 && lines[i].rfind("OK", 0) == 0) continue;
        std::string s = unescapeField(lines[i]);
        while (!s.empty() && s.front() == ' ') s.erase(s.begin());
        while (!s.empty() && s.back() == ' ') s.pop_back();
        if (!s.empty()) out.push_back(std::move(s));
    }
    return out;
}

}  // namespace store_proto
