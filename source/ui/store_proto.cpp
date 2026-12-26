#include "store_proto.h"

#include "../core/library.h"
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

void loadStoreCfg(std::string& host, int& port, NhMode& nhMode) {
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

void saveStoreCfg(const std::string& host, int port, NhMode nhMode) {
    FILE* f = fopen(storeConfigPath().c_str(), "w");
    if (!f) return;
    if (!host.empty()) fprintf(f, "%s %d\n", host.c_str(), port);
    fprintf(f, "nhmode %d\n", (int)nhMode);
    fclose(f);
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

}  // namespace store_proto
