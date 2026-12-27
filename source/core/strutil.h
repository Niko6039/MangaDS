#pragma once
// Shared ASCII string and minimal XML helpers (C++17, host + 3DS compatible).
#include <cctype>
#include <string>

namespace strutil {

inline std::string toLowerAscii(std::string s) {
    for (char& c : s) c = (char)std::tolower((unsigned char)c);
    return s;
}

inline std::string trimAscii(const std::string& s) {
    size_t a = 0;
    while (a < s.size() && (s[a] == ' ' || s[a] == '\t' || s[a] == '\r' || s[a] == '\n')) a++;
    size_t b = s.size();
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t' || s[b - 1] == '\r' || s[b - 1] == '\n')) b--;
    return s.substr(a, b - a);
}

inline std::string xmlEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (char c : s) {
        if (c == '&') out += "&amp;";
        else if (c == '<') out += "&lt;";
        else if (c == '>') out += "&gt;";
        else out += c;
    }
    return out;
}

inline std::string xmlUnescape(const std::string& s, bool collapseNewlines = false,
                               bool unknownEntityToSpace = false) {
    std::string out;
    out.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '&') {
            size_t semi = s.find(';', i + 1);
            if (semi != std::string::npos && semi - i <= 8) {
                std::string ent = s.substr(i + 1, semi - i - 1);
                if (ent == "amp") { out += '&'; i = semi; continue; }
                if (ent == "lt") { out += '<'; i = semi; continue; }
                if (ent == "gt") { out += '>'; i = semi; continue; }
                if (ent == "quot") { out += '"'; i = semi; continue; }
                if (ent == "apos") { out += '\''; i = semi; continue; }
                if (unknownEntityToSpace) { out += ' '; i = semi; continue; }
            }
        }
        char c = s[i];
        out += (collapseNewlines && (c == '\r' || c == '\n')) ? ' ' : c;
    }
    return out;
}

inline std::string extractXmlTag(const std::string& xml, const char* tag,
                                 bool collapseNewlines = false,
                                 bool unknownEntityToSpace = false,
                                 bool trimResult = false) {
    if (!tag || !tag[0]) return "";
    std::string open = std::string("<") + tag + ">";
    std::string close = std::string("</") + tag + ">";
    size_t a = xml.find(open);
    if (a == std::string::npos) return "";
    a += open.size();
    size_t b = xml.find(close, a);
    if (b == std::string::npos || b <= a) return "";
    std::string val = xmlUnescape(xml.substr(a, b - a), collapseNewlines, unknownEntityToSpace);
    return trimResult ? trimAscii(val) : val;
}

}  // namespace strutil
