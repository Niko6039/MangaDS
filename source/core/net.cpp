#include "net.h"
#include "strutil.h"
#include "../i18n.h"
#include "../platform.h"
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#ifdef __3DS__
#include <3ds.h>
#include <arpa/inet.h>
#include <cerrno>
#include <curl/curl.h>
#include <fcntl.h>
#include <malloc.h>
#include <mbedtls/ssl.h>
#include <mbedtls/ssl_ciphersuites.h>
#include <netdb.h>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

namespace net {

std::string urlEncode(const std::string& s) {
    static const char kHex[] = "0123456789ABCDEF";
    std::string out;
    out.reserve(s.size() * 2);
    for (unsigned char c : s) {
        if (isalnum(c) || c == '-' || c == '_' || c == '.' || c == '~') {
            out += (char)c;
        } else {
            out += '%';
            out += kHex[c >> 4];
            out += kHex[c & 15];
        }
    }
    return out;
}

static std::string stripScheme(const std::string& host, bool* outWasHttps = nullptr, bool* outWasHttp = nullptr) {
    if (outWasHttps) *outWasHttps = false;
    if (outWasHttp) *outWasHttp = false;
    std::string low = strutil::toLowerAscii(host);
    if (low.rfind("https://", 0) == 0) {
        if (outWasHttps) *outWasHttps = true;
        return host.substr(8);
    }
    if (low.rfind("http://", 0) == 0) {
        if (outWasHttp) *outWasHttp = true;
        return host.substr(7);
    }
    return host;
}

std::string extractHost(const std::string& url) {
    std::string h = stripScheme(strutil::trimAscii(url));
    size_t stop = h.find_first_of("/?#");
    if (stop != std::string::npos) h = h.substr(0, stop);
    size_t col = h.rfind(':');
    if (col != std::string::npos) h = h.substr(0, col);
    return strutil::trimAscii(h);
}

bool isHttpsHost(const std::string& host, int port) {
    std::string low = strutil::toLowerAscii(strutil::trimAscii(host));
    return low.rfind("https://", 0) == 0 || port == 443;
}

bool isRemoteHost(const std::string& host, int port) {
    std::string h = strutil::trimAscii(host);
    if (h.empty()) return false;
    if (isHttpsHost(h, port)) return true;
    std::string bare = strutil::toLowerAscii(stripScheme(h));
    size_t slash = bare.find('/');
    if (slash != std::string::npos) bare = bare.substr(0, slash);
    size_t col = bare.rfind(':');
    if (col != std::string::npos) bare = bare.substr(0, col);
    if (bare.empty() || bare == "localhost" || bare.rfind("127.", 0) == 0 ||
        bare.rfind("192.168.", 0) == 0 || bare.rfind("10.", 0) == 0) {
        return false;
    }
    if (bare.rfind("172.", 0) == 0) {
        int sec = atoi(bare.c_str() + 4);
        if (sec >= 16 && sec <= 31) return false;
    }
    if (bare.size() >= 6 && bare.compare(bare.size() - 6, 6, ".local") == 0) return false;
    if (bare.size() >= 4 && bare.compare(bare.size() - 4, 4, ".lan") == 0) return false;
    if (bare.size() >= 5 && bare.compare(bare.size() - 5, 5, ".home") == 0) return false;
    return bare.find('.') != std::string::npos;
}

std::string buildBaseUrl(const std::string& host, int port) {
    bool https = isHttpsHost(host, port);
    std::string bare = stripScheme(strutil::trimAscii(host));
    size_t slash = bare.find('/');
    if (slash != std::string::npos) bare = bare.substr(0, slash);
    std::string url = std::string(https ? "https://" : "http://") + bare;
    if (port > 0 && ((https && port != 443) || (!https && port != 80))) {
        url += ":" + std::to_string(port);
    }
    return url;
}

bool parseEndpoint(const std::string& raw, std::string& outHost, int& outPort, int defaultPort) {
    std::string s = strutil::trimAscii(raw);
    if (s.empty()) return false;
    bool wasHttps = false, wasHttp = false;
    std::string auth = stripScheme(s, &wasHttps, &wasHttp);
    size_t slash = auth.find('/');
    if (slash != std::string::npos) auth = auth.substr(0, slash);
    auth = strutil::trimAscii(auth);
    if (auth.empty()) return false;

    int parsedPort = -1;
    size_t col = auth.rfind(':');
    if (col != std::string::npos) {
        int p = atoi(auth.substr(col + 1).c_str());
        if (p > 0 && p < 65536) {
            parsedPort = p;
            auth = strutil::trimAscii(auth.substr(0, col));
        }
    }
    if (auth.empty()) return false;

    std::string lowAuth = strutil::toLowerAscii(auth);
    if (parsedPort <= 0) {
        if (wasHttps) parsedPort = 443;
        else if (wasHttp) parsedPort = 80;
        else if (lowAuth.size() >= 13 && lowAuth.compare(lowAuth.size() - 13, 13, ".onrender.com") == 0)
            parsedPort = 443;
        else
            parsedPort = defaultPort;
    }

    bool https = wasHttps || parsedPort == 443;
    outHost = https ? ("https://" + auth) : auth;
    outPort = parsedPort;
    return true;
}

#ifndef __3DS__
bool ensureInit(std::string& err) {
    err = i18n::kErrNetPcBuild;
    return false;
}
void shutdown() {}
void applyStandardTlsOpts(void*) {}
bool resolveDohIpv4(const std::string&, std::string& outIp, std::string& outErr) {
    outIp.clear();
    outErr = i18n::kErrNetUnavail;
    return false;
}
bool discover(int, std::string&, int&, int) { return false; }
bool httpGet(const std::string&, int, const std::string&, std::vector<uint8_t>&,
             std::map<std::string, std::string>&, int&, std::string& err, int, size_t) {
    err = i18n::kErrNetUnavail;
    return false;
}
bool httpDownloadFile(const std::string&, int, const std::string&, const std::string&,
                      std::atomic<uint64_t>&, std::atomic<uint64_t>&, std::atomic<bool>&,
                      std::map<std::string, std::string>&, std::string& err, int) {
    err = i18n::kErrNetUnavail;
    return false;
}
#else

struct DnsCacheEntry {
    std::string ip;
    double cachedMs = 0.0;
};

static u32* g_socBuf = nullptr;
static bool g_socReady = false;
static bool g_curlReady = false;
static CURLSH* g_curlShare = nullptr;
static LightLock g_shareLocks[CURL_LOCK_DATA_LAST + 1];
static std::vector<CURL*> g_curlPool;
static std::map<std::string, DnsCacheEntry> g_dnsCache;
static LightLock g_netLock;
static bool g_netLockInit = false;
static const u32 kSocBufSize = 0x40000;  // 256 KB page-aligned (proven stable on Old 3DS soc:u)

static void curlShareLockCb(CURL*, curl_lock_data data, curl_lock_access, void*) {
    int idx = (int)data;
    if (idx >= 0 && idx <= CURL_LOCK_DATA_LAST) LightLock_Lock(&g_shareLocks[idx]);
}

static void curlShareUnlockCb(CURL*, curl_lock_data data, void*) {
    int idx = (int)data;
    if (idx >= 0 && idx <= CURL_LOCK_DATA_LAST) LightLock_Unlock(&g_shareLocks[idx]);
}

bool ensureInit(std::string& err) {
    if (!g_netLockInit) {
        LightLock_Init(&g_netLock);
        for (int i = 0; i <= CURL_LOCK_DATA_LAST; i++) LightLock_Init(&g_shareLocks[i]);
        g_netLockInit = true;
    }
    LightLock_Lock(&g_netLock);
    if (!g_socReady) {
        u32* buf = (u32*)memalign(0x1000, kSocBufSize);
        if (!buf) {
            LightLock_Unlock(&g_netLock);
            err = i18n::kErrNetMem;
            return false;
        }
        Result r = socInit(buf, kSocBufSize);
        if (R_FAILED(r)) {
            free(buf);
            LightLock_Unlock(&g_netLock);
            err = i18n::kErrNetWifiSoc;
            return false;
        }
        g_socBuf = buf;
        g_socReady = true;
    }
    if (!g_curlReady) {
        if (curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK) {
            g_curlReady = true;
        }
    }
    if (g_curlReady && !g_curlShare) {
        g_curlShare = curl_share_init();
        if (g_curlShare) {
            curl_share_setopt(g_curlShare, CURLSHOPT_LOCKFUNC, curlShareLockCb);
            curl_share_setopt(g_curlShare, CURLSHOPT_UNLOCKFUNC, curlShareUnlockCb);
            curl_share_setopt(g_curlShare, CURLSHOPT_SHARE, CURL_LOCK_DATA_SSL_SESSION);
            curl_share_setopt(g_curlShare, CURLSHOPT_SHARE, CURL_LOCK_DATA_DNS);
        }
    }
    LightLock_Unlock(&g_netLock);
    return true;
}

void shutdown() {
    if (g_netLockInit) LightLock_Lock(&g_netLock);
    for (CURL* c : g_curlPool) {
        if (c) curl_easy_cleanup(c);
    }
    g_curlPool.clear();
    g_dnsCache.clear();
    if (g_curlShare) {
        curl_share_cleanup(g_curlShare);
        g_curlShare = nullptr;
    }
    if (g_curlReady) {
        curl_global_cleanup();
        g_curlReady = false;
    }
    if (g_socReady) {
        socExit();
        free(g_socBuf);
        g_socBuf = nullptr;
        g_socReady = false;
    }
    if (g_netLockInit) LightLock_Unlock(&g_netLock);
}

static bool setNonBlock(int fd, bool on) {
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0) return false;
    return fcntl(fd, F_SETFL, on ? (flags | O_NONBLOCK) : (flags & ~O_NONBLOCK)) == 0;
}

static int connectHost(const std::string& host, int port, int timeoutMs, std::string& err) {
    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host.c_str(), &addr.sin_addr) != 1) {
        struct hostent* he = gethostbyname(host.c_str());
        if (!he || !he->h_addr_list[0]) {
            err = i18n::kErrNetBadHost;
            return -1;
        }
        memcpy(&addr.sin_addr, he->h_addr_list[0], sizeof(addr.sin_addr));
    }

    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        err = i18n::kErrNetSocket;
        return -1;
    }
    setNonBlock(fd, true);
    int rc = connect(fd, (struct sockaddr*)&addr, sizeof(addr));
    if (rc < 0 && errno != EINPROGRESS && errno != EALREADY && errno != EAGAIN &&
        errno != EWOULDBLOCK && errno != -26) {
        int e = errno;
        close(fd);
        err = std::string(i18n::kErrNetConnRefusedPrefix) + std::to_string(e) + ")";
        return -1;
    }
    if (rc != 0) {
        double endMs = plat::nowMs() + timeoutMs;
        bool connected = false;
        while (!connected) {
            double rem = endMs - plat::nowMs();
            if (rem <= 0) {
                close(fd);
                err = i18n::kErrNetConnTimeout;
                return -1;
            }
            fd_set wfds, efds;
            FD_ZERO(&wfds);
            FD_ZERO(&efds);
            FD_SET(fd, &wfds);
            FD_SET(fd, &efds);
            struct timeval tv;
            int waitMs = std::min((int)rem, 200);
            tv.tv_sec = waitMs / 1000;
            tv.tv_usec = (waitMs % 1000) * 1000;
            int sr = select(fd + 1, nullptr, &wfds, &efds, &tv);
            if (sr > 0) {
                // libctru's SO_ERROR can return raw negative codes (e.g. -26 = EINPROGRESS)
                // even after the TCP handshake succeeded. Confirm with getpeername() first.
                struct sockaddr_in peer = {};
                socklen_t plen = sizeof(peer);
                if (getpeername(fd, (struct sockaddr*)&peer, &plen) == 0) {
                    connected = true;
                    break;
                }
                int soErr = 0;
                socklen_t len = sizeof(soErr);
                if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &soErr, &len) == 0 && soErr != 0 &&
                    soErr != EINPROGRESS && soErr != EALREADY && soErr != EAGAIN &&
                    soErr != EWOULDBLOCK && soErr != -26) {
                    if (FD_ISSET(fd, &efds)) {
                        close(fd);
                        err = std::string(i18n::kErrNetUnreachablePrefix) + std::to_string(soErr) + ")";
                        return -1;
                    }
                    // Give getpeername() one more short wait unless clearly refused.
                    if (soErr == ECONNREFUSED || soErr == EHOSTUNREACH || soErr == ENETUNREACH) {
                        close(fd);
                        err = std::string(i18n::kErrNetUnreachablePrefix) + std::to_string(soErr) + ")";
                        return -1;
                    }
                }
            } else if (sr < 0 && errno != EINTR) {
                int e = errno;
                close(fd);
                err = std::string(i18n::kErrNetConnPrefix) + std::to_string(e) + ")";
                return -1;
            }
        }
    }
    setNonBlock(fd, false);
    return fd;
}

static bool sendAll(int fd, const char* data, size_t len) {
    size_t sent = 0;
    double endMs = plat::nowMs() + 5000.0;
    while (sent < len) {
        ssize_t n = send(fd, data + sent, len - sent, 0);
        if (n > 0) {
            sent += (size_t)n;
            continue;
        }
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR || errno == EINPROGRESS)) {
            if (plat::nowMs() >= endMs) return false;
            fd_set wfds;
            FD_ZERO(&wfds);
            FD_SET(fd, &wfds);
            struct timeval tv = {0, 100000};
            select(fd + 1, nullptr, &wfds, nullptr, &tv);
            continue;
        }
        return false;
    }
    return true;
}

static ssize_t recvTimeout(int fd, void* buf, size_t len, int timeoutMs, std::atomic<bool>* cancel) {
    double endMs = plat::nowMs() + timeoutMs;
    while (true) {
        if (cancel && cancel->load()) return -2;
        double rem = endMs - plat::nowMs();
        if (rem <= 0) return -3;
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(fd, &rfds);
        struct timeval tv;
        int waitMs = std::min((int)rem, 150);
        tv.tv_sec = waitMs / 1000;
        tv.tv_usec = (waitMs % 1000) * 1000;
        int sr = select(fd + 1, &rfds, nullptr, nullptr, &tv);
        if (sr > 0) {
            ssize_t n = recv(fd, buf, len, 0);
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) continue;
            return n;
        }
        if (sr < 0 && errno != EINTR) return -1;
    }
}

static bool parseHeaders(const std::string& head, int& status,
                         std::map<std::string, std::string>& headers) {
    status = 0;
    headers.clear();
    size_t pos = 0;
    bool first = true;
    while (pos < head.size()) {
        size_t end = head.find("\r\n", pos);
        if (end == std::string::npos) end = head.size();
        std::string line = head.substr(pos, end - pos);
        pos = end + 2;
        if (first) {
            first = false;
            size_t sp = line.find(' ');
            if (sp == std::string::npos) return false;
            status = atoi(line.c_str() + sp + 1);
        } else {
            size_t col = line.find(':');
            if (col == std::string::npos) continue;
            headers[strutil::toLowerAscii(strutil::trimAscii(line.substr(0, col)))] =
                strutil::trimAscii(line.substr(col + 1));
        }
    }
    return status > 0;
}

struct CurlBufCtx {
    std::vector<uint8_t>* body;
    size_t maxBytes;
    bool overflow = false;
};

struct CurlHdrCtx {
    std::map<std::string, std::string>* headers;
    int status = 0;
};

struct CurlFileCtx {
    FILE* f = nullptr;
    std::atomic<uint64_t>* doneBytes = nullptr;
    std::atomic<uint64_t>* totalBytes = nullptr;
    std::atomic<bool>* cancel = nullptr;
    CurlHdrCtx* hdrCtx = nullptr;
    uint64_t written = 0;
    bool sdErr = false;
    bool sdFull = false;
};

static size_t curlHeaderCb(char* buffer, size_t size, size_t nitems, void* userdata) {
    size_t total = size * nitems;
    CurlHdrCtx* ctx = (CurlHdrCtx*)userdata;
    std::string line(buffer, total);
    while (!line.empty() && (line.back() == '\r' || line.back() == '\n')) line.pop_back();
    if (line.rfind("HTTP/", 0) == 0) {
        if (ctx->headers) ctx->headers->clear();
        size_t sp = line.find(' ');
        ctx->status = (sp != std::string::npos) ? atoi(line.c_str() + sp + 1) : 0;
        return total;
    }
    size_t col = line.find(':');
    if (col != std::string::npos && ctx->headers) {
        std::string k = strutil::toLowerAscii(strutil::trimAscii(line.substr(0, col)));
        std::string v = strutil::trimAscii(line.substr(col + 1));
        (*ctx->headers)[k] = v;
        if (ctx->status == 200 && k == "content-length") {
            // Leave final handling to download context if needed.
        }
    }
    return total;
}

static size_t curlWriteBufCb(char* ptr, size_t size, size_t nmemb, void* userdata) {
    size_t total = size * nmemb;
    CurlBufCtx* ctx = (CurlBufCtx*)userdata;
    if (ctx->body->size() + total > ctx->maxBytes) {
        ctx->overflow = true;
        return 0;
    }
    ctx->body->insert(ctx->body->end(), (uint8_t*)ptr, (uint8_t*)ptr + total);
    return total;
}

static size_t curlWriteFileCb(char* ptr, size_t size, size_t nmemb, void* userdata) {
    size_t total = size * nmemb;
    CurlFileCtx* ctx = (CurlFileCtx*)userdata;
    if (ctx->cancel && ctx->cancel->load()) return 0;
    if (ctx->hdrCtx && ctx->hdrCtx->status >= 300) {
        // Consume non-200 / redirect bodies without polluting the .cbz file on SD.
        return total;
    }
    if (fwrite(ptr, 1, total, ctx->f) != total) {
        ctx->sdErr = true;
        ctx->sdFull = true;
        return 0;
    }
    ctx->written += total;
    if (ctx->doneBytes) *ctx->doneBytes = ctx->written;
    return total;
}

static int curlXferCb(void* userdata, curl_off_t dltotal, curl_off_t, curl_off_t, curl_off_t) {
    CurlFileCtx* ctx = (CurlFileCtx*)userdata;
    if (ctx->cancel && ctx->cancel->load()) return 1;
    if (dltotal > 0 && ctx->totalBytes && ctx->totalBytes->load() == 0 && ctx->hdrCtx && ctx->hdrCtx->status == 200) {
        *ctx->totalBytes = (uint64_t)dltotal;
    }
    return 0;
}

static CURL* acquireCurl() {
    CURL* c = nullptr;
    LightLock_Lock(&g_netLock);
    if (!g_curlPool.empty()) {
        c = g_curlPool.back();
        g_curlPool.pop_back();
    }
    LightLock_Unlock(&g_netLock);
    if (c) {
        curl_easy_reset(c);
        return c;
    }
    return curl_easy_init();
}

static void releaseCurl(CURL* c, bool keepAlive) {
    if (!c) return;
    LightLock_Lock(&g_netLock);
    bool keep = keepAlive && g_curlReady && g_curlPool.size() < 4;
    if (keep) g_curlPool.push_back(c);
    LightLock_Unlock(&g_netLock);
    if (!keep) curl_easy_cleanup(c);
}

static bool isValidIpv4Literal(const std::string& ip) {
    struct in_addr a = {};
    return inet_pton(AF_INET, ip.c_str(), &a) == 1;
}

static bool resolveUdpDns(const std::string& bareHost, const char* dnsIp, int timeoutMs,
                          std::string& outIp) {
    outIp.clear();
    if (bareHost.empty() || bareHost.size() > 240) return false;

    uint8_t pkt[300];
    size_t pos = 0;
    uint16_t txId = (uint16_t)(((uint32_t)plat::nowMs()) ^ 0x4D44u);
    pkt[pos++] = (uint8_t)(txId >> 8);
    pkt[pos++] = (uint8_t)(txId & 0xFF);
    pkt[pos++] = 0x01;  // RD = 1
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x01;  // QDCOUNT = 1
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x00;  // ANCOUNT = 0
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x00;  // NSCOUNT = 0
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x00;  // ARCOUNT = 0

    size_t i = 0;
    while (i < bareHost.size()) {
        size_t dot = bareHost.find('.', i);
        size_t len = (dot == std::string::npos) ? (bareHost.size() - i) : (dot - i);
        if (len == 0 || len > 63 || pos + 1 + len + 5 >= sizeof(pkt)) return false;
        pkt[pos++] = (uint8_t)len;
        memcpy(pkt + pos, bareHost.data() + i, len);
        pos += len;
        if (dot == std::string::npos) break;
        i = dot + 1;
    }
    pkt[pos++] = 0x00;  // root label
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x01;  // QTYPE = A
    pkt[pos++] = 0x00;
    pkt[pos++] = 0x01;  // QCLASS = IN

    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return false;

    struct sockaddr_in dst = {};
    dst.sin_family = AF_INET;
    dst.sin_port = htons(53);
    if (inet_pton(AF_INET, dnsIp, &dst.sin_addr) != 1) {
        close(fd);
        return false;
    }
    if (sendto(fd, pkt, pos, 0, (struct sockaddr*)&dst, sizeof(dst)) <= 0) {
        close(fd);
        return false;
    }

    uint8_t resp[512];
    ssize_t n = 0;
    fd_set rfds;
    FD_ZERO(&rfds);
    FD_SET(fd, &rfds);
    struct timeval tv;
    tv.tv_sec = timeoutMs / 1000;
    tv.tv_usec = (timeoutMs % 1000) * 1000;
    if (select(fd + 1, &rfds, nullptr, nullptr, &tv) > 0) {
        struct sockaddr_in from = {};
        socklen_t flen = sizeof(from);
        n = recvfrom(fd, resp, sizeof(resp), 0, (struct sockaddr*)&from, &flen);
    }
    close(fd);

    if (n < 12) return false;
    if (resp[0] != pkt[0] || resp[1] != pkt[1]) return false;
    if ((resp[3] & 0x0F) != 0) return false;
    uint16_t qd = (uint16_t)((resp[4] << 8) | resp[5]);
    uint16_t an = (uint16_t)((resp[6] << 8) | resp[7]);
    if (an == 0) return false;

    auto skipDnsName = [&](size_t& off) -> bool {
        int hops = 0;
        while (off < (size_t)n && hops++ < 64) {
            uint8_t len = resp[off];
            if (len == 0) {
                off++;
                return true;
            }
            if ((len & 0xC0) == 0xC0) {
                if (off + 1 >= (size_t)n) return false;
                off += 2;
                return true;
            }
            if (len > 63 || off + 1 + len >= (size_t)n) return false;
            off += 1 + len;
        }
        return false;
    };

    size_t rpos = 12;
    for (uint16_t q = 0; q < qd; q++) {
        if (!skipDnsName(rpos) || rpos + 4 > (size_t)n) return false;
        rpos += 4;
    }
    for (uint16_t a = 0; a < an; a++) {
        if (!skipDnsName(rpos) || rpos + 10 > (size_t)n) return false;
        uint16_t rtype = (uint16_t)((resp[rpos] << 8) | resp[rpos + 1]);
        uint16_t rclass = (uint16_t)((resp[rpos + 2] << 8) | resp[rpos + 3]);
        uint16_t rdlen = (uint16_t)((resp[rpos + 8] << 8) | resp[rpos + 9]);
        rpos += 10;
        if (rpos + rdlen > (size_t)n) return false;
        if (rtype == 1 && rclass == 1 && rdlen == 4) {
            char buf[32];
            snprintf(buf, sizeof(buf), "%u.%u.%u.%u", resp[rpos], resp[rpos + 1], resp[rpos + 2], resp[rpos + 3]);
            outIp = buf;
            return true;
        }
        rpos += rdlen;
    }
    return false;
}

enum DohParseResult { DohOk, DohBadJson, DohNoA };

static DohParseResult parseDohJsonIpv4(const std::string& json, std::string& outIp) {
    outIp.clear();
    std::string trimmed = strutil::trimAscii(json);
    if (trimmed.size() < 2 || trimmed.front() != '{' || trimmed.back() != '}') return DohBadJson;
    size_t ans = trimmed.find("\"Answer\"");
    if (ans == std::string::npos) return DohNoA;
    size_t arrStart = trimmed.find('[', ans + 8);
    if (arrStart == std::string::npos) return DohBadJson;
    size_t arrEnd = trimmed.find(']', arrStart + 1);
    if (arrEnd == std::string::npos) return DohBadJson;

    size_t pos = arrStart + 1;
    while (pos < arrEnd) {
        size_t objStart = trimmed.find('{', pos);
        if (objStart == std::string::npos || objStart >= arrEnd) break;
        size_t objEnd = trimmed.find('}', objStart + 1);
        if (objEnd == std::string::npos || objEnd > arrEnd) return DohBadJson;

        std::string entry = trimmed.substr(objStart, objEnd - objStart + 1);
        pos = objEnd + 1;

        size_t typeKey = entry.find("\"type\"");
        if (typeKey != std::string::npos) {
            size_t tcol = entry.find(':', typeKey + 6);
            if (tcol != std::string::npos && atoi(entry.c_str() + tcol + 1) != 1) continue;
        }
        size_t dataKey = entry.find("\"data\"");
        if (dataKey == std::string::npos) continue;
        size_t col = entry.find(':', dataKey + 6);
        if (col == std::string::npos) continue;
        size_t q1 = entry.find('"', col + 1);
        if (q1 == std::string::npos) continue;
        size_t q2 = entry.find('"', q1 + 1);
        if (q2 == std::string::npos) continue;
        std::string cand = entry.substr(q1 + 1, q2 - q1 - 1);
        if (isValidIpv4Literal(cand)) {
            outIp = cand;
            return DohOk;
        }
    }
    return DohNoA;
}

void applyStandardTlsOpts(void* curlHandle) {
    CURL* c = static_cast<CURL*>(curlHandle);
    if (!c) return;
    // mbedTLS 2.28.8 on 3DS can fail rc=60 on both drifted RTC clocks and IP literals
    // (1.1.1.1 / 8.8.8.8) when VERIFYHOST=2L. Keep TLS 1.2 encryption without peer/host checks
    // (standard 3DS homebrew libcurl configuration).
    curl_easy_setopt(c, CURLOPT_SSL_VERIFYPEER, 0L);
    curl_easy_setopt(c, CURLOPT_SSL_VERIFYHOST, 0L);
    curl_easy_setopt(c, CURLOPT_SSLVERSION, CURL_SSLVERSION_TLSv1_2);
}

bool resolveDohIpv4(const std::string& host, std::string& outIp, std::string& outErr) {
    outIp.clear();
    outErr.clear();
    if (!g_netLockInit && !ensureInit(outErr)) return false;
    std::string bareHost = extractHost(host);
    if (bareHost.empty()) {
        outErr = i18n::kErrBadUrl;
        return false;
    }
    if (isValidIpv4Literal(bareHost)) {
        outIp = bareHost;
        return true;
    }

    double now = plat::nowMs();
    LightLock_Lock(&g_netLock);
    auto it = g_dnsCache.find(bareHost);
    if (it != g_dnsCache.end() && (now - it->second.cachedMs) < 600000.0) {
        outIp = it->second.ip;
        LightLock_Unlock(&g_netLock);
        return true;
    }
    LightLock_Unlock(&g_netLock);

    static const char* const kResolvers[2] = {"1.1.1.1", "8.8.8.8"};
    std::string lastDetail;
    for (int i = 0; i < 2; i++) {
        CURL* c = curl_easy_init();
        if (!c) continue;
        std::vector<uint8_t> body;
        CurlBufCtx bctx{&body, 32768, false};
        std::string url = std::string("https://") + kResolvers[i] + "/dns-query?name=" +
                          urlEncode(bareHost) + "&type=A";
        struct curl_slist* hdrs = curl_slist_append(nullptr, "Accept: application/dns-json");
        curl_easy_setopt(c, CURLOPT_URL, url.c_str());
        curl_easy_setopt(c, CURLOPT_HTTPHEADER, hdrs);
        curl_easy_setopt(c, CURLOPT_USERAGENT, "MangaDS-3DS/1.0");
        curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, curlWriteBufCb);
        curl_easy_setopt(c, CURLOPT_WRITEDATA, &bctx);
        curl_easy_setopt(c, CURLOPT_IPRESOLVE, CURL_IPRESOLVE_V4);
        curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT_MS, 5000L);
        curl_easy_setopt(c, CURLOPT_TIMEOUT_MS, 8000L);
        curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L);
        applyStandardTlsOpts(c);
        CURLcode rc = curl_easy_perform(c);
        long code = 0;
        curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &code);
        curl_slist_free_all(hdrs);
        curl_easy_cleanup(c);
        if (rc != CURLE_OK || code != 200 || body.empty()) {
            lastDetail = std::string(kResolvers[i]) + " rc=" + std::to_string((int)rc) +
                         " (" + curl_easy_strerror(rc) + ") http=" + std::to_string((int)code);
            continue;
        }
        std::string json(body.begin(), body.end());
        DohParseResult pr = parseDohJsonIpv4(json, outIp);
        if (pr == DohOk) {
            LightLock_Lock(&g_netLock);
            g_dnsCache[bareHost] = {outIp, plat::nowMs()};
            LightLock_Unlock(&g_netLock);
            return true;
        }
        lastDetail = std::string(kResolvers[i]) +
                     (pr == DohBadJson ? i18n::kErrDohBadJsonSuffix : i18n::kErrDohNoASuffix);
    }
    outErr = lastDetail.empty()
                 ? (std::string(i18n::kErrDohPrefix) + bareHost)
                 : ("DoH: " + lastDetail);
    return false;
}

static std::string resolveRemoteHostIp(const std::string& host, int port) {
    if (!isRemoteHost(host, port)) return "";
    std::string bare = extractHost(host);
    if (bare.empty() || isValidIpv4Literal(bare)) return "";

    double now = plat::nowMs();
    LightLock_Lock(&g_netLock);
    auto it = g_dnsCache.find(bare);
    if (it != g_dnsCache.end() && (now - it->second.cachedMs) < 600000.0) {
        std::string cached = it->second.ip;
        LightLock_Unlock(&g_netLock);
        return cached;
    }
    LightLock_Unlock(&g_netLock);

    std::string ip;
    if (resolveUdpDns(bare, "1.1.1.1", 700, ip) ||
        resolveUdpDns(bare, "8.8.8.8", 700, ip)) {
        LightLock_Lock(&g_netLock);
        g_dnsCache[bare] = {ip, plat::nowMs()};
        LightLock_Unlock(&g_netLock);
        return ip;
    }
    std::string dohErr;
    resolveDohIpv4(bare, ip, dohErr);
    return ip;
}

static void invalidateDnsCache(const std::string& host) {
    std::string bare = extractHost(host);
    if (bare.empty()) return;
    LightLock_Lock(&g_netLock);
    g_dnsCache.erase(bare);
    LightLock_Unlock(&g_netLock);
}

static struct curl_slist* buildResolveSlist(const std::string& host, int port) {
    std::string ip = resolveRemoteHostIp(host, port);
    if (ip.empty()) return nullptr;
    std::string bare = extractHost(host);
    int effPort = port > 0 ? port : (isHttpsHost(host, port) ? 443 : 80);
    std::string entry = bare + ":" + std::to_string(effPort) + ":" + ip;
    return curl_slist_append(nullptr, entry.c_str());
}

static void applyTlsOpts(CURL* c, struct curl_slist* resolveList) {
    // 3DS homebrew mbedTLS 2.28.8 defaults + session/DNS share. Avoid custom cipher lists or
    // SO_RCVBUF overrides that can trigger TCP window stalls on Nintendo soc:u.
    if (g_curlShare) curl_easy_setopt(c, CURLOPT_SHARE, g_curlShare);
    if (resolveList) curl_easy_setopt(c, CURLOPT_RESOLVE, resolveList);
    curl_easy_setopt(c, CURLOPT_IPRESOLVE, CURL_IPRESOLVE_V4);
    curl_easy_setopt(c, CURLOPT_TCP_NODELAY, 1L);
    curl_easy_setopt(c, CURLOPT_MAXAGE_CONN, 45L);
    applyStandardTlsOpts(c);
}

static std::string classifyCurlTimeout(CURL* c, const std::string& host) {
    curl_off_t connUs = 0;
    curl_off_t appUs = 0;
    curl_easy_getinfo(c, CURLINFO_CONNECT_TIME_T, &connUs);
    curl_easy_getinfo(c, CURLINFO_APPCONNECT_TIME_T, &appUs);
    if (connUs <= 0) {
        invalidateDnsCache(host);
        return i18n::kErrNetConnTimeout;
    }
    if (appUs <= 0) return i18n::kErrNetTlsTimeout;
    return i18n::kErrNetRespTimeout;
}

static bool curlHttpGet(const std::string& host, int port, const std::string& path,
                        std::vector<uint8_t>& outBody, std::map<std::string, std::string>& outHeaders,
                        int& outStatus, std::string& err, int timeoutMs, size_t maxBytes) {
    if (!g_curlReady) {
        err = i18n::kErrCurlInit;
        return false;
    }
    CURL* c = acquireCurl();
    if (!c) {
        err = i18n::kErrCurlInitShort;
        return false;
    }
    std::string url = buildBaseUrl(host, port) + path;
    struct curl_slist* resolveList = buildResolveSlist(host, port);
    CurlBufCtx bctx{&outBody, maxBytes, false};
    CurlHdrCtx hctx{&outHeaders, 0};
    char errbuf[CURL_ERROR_SIZE] = {0};

    curl_easy_setopt(c, CURLOPT_ERRORBUFFER, errbuf);
    curl_easy_setopt(c, CURLOPT_URL, url.c_str());
    curl_easy_setopt(c, CURLOPT_USERAGENT, "MangaDS-3DS/1.0");
    curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 1L);
    curl_easy_setopt(c, CURLOPT_MAXREDIRS, 4L);
    curl_easy_setopt(c, CURLOPT_HEADERFUNCTION, curlHeaderCb);
    curl_easy_setopt(c, CURLOPT_HEADERDATA, &hctx);
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, curlWriteBufCb);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, &bctx);
    curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT_MS, (long)std::min(timeoutMs, 15000));
    curl_easy_setopt(c, CURLOPT_TIMEOUT_MS, (long)timeoutMs);
    curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L);
    applyTlsOpts(c, resolveList);

    CURLcode rc = curl_easy_perform(c);
    long code = 0;
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &code);
    std::string timeoutErr;
    if (rc == CURLE_OPERATION_TIMEDOUT) {
        timeoutErr = classifyCurlTimeout(c, host);
    } else if (rc == CURLE_COULDNT_CONNECT) {
        invalidateDnsCache(host);
    }
    if (resolveList) curl_slist_free_all(resolveList);
    releaseCurl(c, rc == CURLE_OK && !bctx.overflow);

    if (bctx.overflow) {
        outBody.clear();
        err = i18n::kErrNetRespTooBig;
        return false;
    }
    if (rc != CURLE_OK) {
        outBody.clear();
        if (rc == CURLE_OPERATION_TIMEDOUT) {
            err = timeoutErr;
        } else {
            std::string det = errbuf[0] ? std::string(errbuf) : std::string(curl_easy_strerror(rc));
            err = std::string(i18n::kErrNetShortPrefix) + std::to_string((int)rc) + "): " + det;
        }
        return false;
    }
    outStatus = (int)(code ? code : hctx.status);
    if (outStatus <= 0) {
        err = i18n::kErrNetBadHttp;
        return false;
    }
    return true;
}

static const int kArm11ChachaCiphers[] = {
    MBEDTLS_TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256,
    MBEDTLS_TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256,
    MBEDTLS_TLS_DHE_RSA_WITH_CHACHA20_POLY1305_SHA256,
    0,
};

static CURLcode curlDlSslCtxCb(CURL*, void* sslCtx, void*) {
    // Prefer ChaCha20-Poly1305 on Old 3DS ARM11 (268 MHz, no AES hardware acceleration);
    // paired with CURLOPT_FORBID_REUSE=1L on an isolated download handle + safe fallback.
    if (sslCtx) {
        mbedtls_ssl_conf_ciphersuites(static_cast<mbedtls_ssl_config*>(sslCtx), kArm11ChachaCiphers);
    }
    return CURLE_OK;
}

static int curlDlSockOptCb(void*, curl_socket_t curlfd, curlsocktype purpose) {
    if (purpose == CURLSOCKTYPE_IPCXN) {
        // 32 KB fits safely inside 3DS soc:u 16-bit TCP window (unlike >64 KB which can wrap).
        int rcv = 32768;
        setsockopt((int)curlfd, SOL_SOCKET, SO_RCVBUF, &rcv, sizeof(rcv));
    }
    return CURL_SOCKOPT_OK;
}

static bool curlDownloadFileAttempt(const std::string& url, const std::string& host,
                                    struct curl_slist* resolveList, const std::string& tmpPath,
                                    std::atomic<uint64_t>& doneBytes, std::atomic<uint64_t>& totalBytes,
                                    std::atomic<bool>& cancel, std::map<std::string, std::string>& outHeaders,
                                    std::string& err, int timeoutMs, bool fastMode, bool& outCanFallback) {
    outCanFallback = false;
    doneBytes = 0;
    outHeaders.clear();

    FILE* f = fopen(tmpPath.c_str(), "wb");
    if (!f) {
        err = i18n::kErrSdWrite;
        return false;
    }
    setvbuf(f, nullptr, _IOFBF, 262144);

    CURL* c = fastMode ? curl_easy_init() : acquireCurl();
    if (!c) {
        fclose(f);
        remove(tmpPath.c_str());
        err = i18n::kErrCurlInitShort;
        return false;
    }

    CurlHdrCtx hctx{&outHeaders, 0};
    CurlFileCtx fctx{f, &doneBytes, &totalBytes, &cancel, &hctx, 0, false, false};
    char errbuf[CURL_ERROR_SIZE] = {0};

    curl_easy_setopt(c, CURLOPT_ERRORBUFFER, errbuf);
    curl_easy_setopt(c, CURLOPT_URL, url.c_str());
    curl_easy_setopt(c, CURLOPT_USERAGENT, "MangaDS-3DS/1.0");
    curl_easy_setopt(c, CURLOPT_BUFFERSIZE, 131072L);
    curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 1L);
    curl_easy_setopt(c, CURLOPT_MAXREDIRS, 4L);
    curl_easy_setopt(c, CURLOPT_HEADERFUNCTION, curlHeaderCb);
    curl_easy_setopt(c, CURLOPT_HEADERDATA, &hctx);
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, curlWriteFileCb);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, &fctx);
    curl_easy_setopt(c, CURLOPT_NOPROGRESS, 0L);
    curl_easy_setopt(c, CURLOPT_XFERINFOFUNCTION, curlXferCb);
    curl_easy_setopt(c, CURLOPT_XFERINFODATA, &fctx);
    curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT_MS, 15000L);
    curl_easy_setopt(c, CURLOPT_LOW_SPEED_LIMIT, 1024L);
    curl_easy_setopt(c, CURLOPT_LOW_SPEED_TIME, (long)std::max(25, timeoutMs / 1000));
    curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L);
    applyTlsOpts(c, resolveList);
    if (fastMode) {
        curl_easy_setopt(c, CURLOPT_FORBID_REUSE, 1L);
        curl_easy_setopt(c, CURLOPT_SOCKOPTFUNCTION, curlDlSockOptCb);
        curl_easy_setopt(c, CURLOPT_SSL_CTX_FUNCTION, curlDlSslCtxCb);
    }

    CURLcode rc = curl_easy_perform(c);
    long code = 0;
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &code);
    if (rc == CURLE_OPERATION_TIMEDOUT || rc == CURLE_COULDNT_CONNECT) {
        invalidateDnsCache(host);
    }
    if (fastMode) {
        curl_easy_cleanup(c);
    } else {
        releaseCurl(c, rc == CURLE_OK && !fctx.sdErr && !cancel.load());
    }

    bool closeOk = (fclose(f) == 0);
    int status = (int)(code ? code : hctx.status);
    auto clIt = outHeaders.find("content-length");
    uint64_t expected = (clIt != outHeaders.end()) ? strtoull(clIt->second.c_str(), nullptr, 10) : 0;
    if (expected > 0 && totalBytes.load() == 0 && status == 200) totalBytes = expected;

    bool ok = true;
    if (cancel.load()) {
        ok = false;
        err = i18n::kStoreDlCancelled;
    } else if (fctx.sdErr) {
        ok = false;
        err = fctx.sdFull ? i18n::kErrNetSdFull : i18n::kErrNetSdWriteErr;
    } else if (rc != CURLE_OK) {
        ok = false;
        if (fastMode && fctx.written == 0 &&
            (rc == CURLE_OPERATION_TIMEDOUT || rc == CURLE_SSL_CONNECT_ERROR ||
             rc == CURLE_RECV_ERROR || rc == CURLE_SEND_ERROR)) {
            outCanFallback = true;
        }
        if (rc == CURLE_OPERATION_TIMEDOUT) {
            err = i18n::kErrNetDlTimeout;
        } else {
            std::string det = errbuf[0] ? std::string(errbuf) : std::string(curl_easy_strerror(rc));
            err = std::string(i18n::kErrNetShortPrefix) + std::to_string((int)rc) + "): " + det;
        }
    } else if (status != 200) {
        ok = false;
        err = status ? i18n::storeServerHttpErr(status) : std::string(i18n::kErrNetBadHttp);
    } else if (!closeOk) {
        ok = false;
        err = i18n::kErrNetSdClose;
    } else if (expected > 0 && fctx.written != expected) {
        ok = false;
        err = i18n::kErrNetDlIncomplete;
    }
    if (!ok) remove(tmpPath.c_str());
    return ok;
}

static bool curlDownloadFile(const std::string& host, int port, const std::string& path,
                             const std::string& tmpPath, std::atomic<uint64_t>& doneBytes,
                             std::atomic<uint64_t>& totalBytes, std::atomic<bool>& cancel,
                             std::map<std::string, std::string>& outHeaders, std::string& err,
                             int timeoutMs) {
    if (!g_curlReady) {
        err = i18n::kErrCurlInit;
        return false;
    }
    uint64_t knownTotal = totalBytes.load();
    std::string url = buildBaseUrl(host, port) + path;
    struct curl_slist* resolveList = buildResolveSlist(host, port);
    bool canFallback = false;
    bool ok = curlDownloadFileAttempt(url, host, resolveList, tmpPath, doneBytes, totalBytes, cancel,
                                      outHeaders, err, timeoutMs, true, canFallback);
    if (!ok && canFallback && !cancel.load()) {
        if (!resolveList) resolveList = buildResolveSlist(host, port);
        totalBytes = knownTotal;
        ok = curlDownloadFileAttempt(url, host, resolveList, tmpPath, doneBytes, totalBytes, cancel,
                                     outHeaders, err, timeoutMs, false, canFallback);
    }
    if (resolveList) curl_slist_free_all(resolveList);
    return ok;
}

static bool readHttpHead(int fd, std::string& outHead, std::string& outLeftover, int timeoutMs,
                         std::atomic<bool>* cancel, std::string& err) {
    std::string buf;
    char tmp[1024];
    while (buf.size() < 16384) {
        ssize_t n = recvTimeout(fd, tmp, sizeof(tmp), timeoutMs, cancel);
        if (n == -2) { err = i18n::kCancelled; return false; }
        if (n == -3) { err = i18n::kErrNetRespTimeout; return false; }
        if (n <= 0) { err = i18n::kErrNetConnLost; return false; }
        buf.append(tmp, (size_t)n);
        size_t sep = buf.find("\r\n\r\n");
        if (sep != std::string::npos) {
            outHead = buf.substr(0, sep);
            outLeftover = buf.substr(sep + 4);
            return true;
        }
    }
    err = i18n::kErrNetHeaderLong;
    return false;
}

bool discover(int discPort, std::string& outHost, int& outPort, int timeoutMs) {
    std::string err;
    if (!ensureInit(err)) return false;

    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return false;
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &yes, sizeof(yes));

    struct sockaddr_in bcast = {};
    bcast.sin_family = AF_INET;
    bcast.sin_port = htons((uint16_t)discPort);
    bcast.sin_addr.s_addr = htonl(INADDR_BROADCAST);

    const char msg[] = "MANGADS_DISCOVER";
    sendto(fd, msg, sizeof(msg) - 1, 0, (struct sockaddr*)&bcast, sizeof(bcast));

    double startMs = plat::nowMs();
    double endMs = startMs + timeoutMs;
    bool resent = false;
    char buf[128];
    bool found = false;
    while (plat::nowMs() < endMs) {
        if (!resent && plat::nowMs() - startMs > 300) {
            resent = true;
            sendto(fd, msg, sizeof(msg) - 1, 0, (struct sockaddr*)&bcast, sizeof(bcast));
        }
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(fd, &rfds);
        struct timeval tv = {0, 150000};
        if (select(fd + 1, &rfds, nullptr, nullptr, &tv) > 0) {
            struct sockaddr_in from = {};
            socklen_t flen = sizeof(from);
            ssize_t n = recvfrom(fd, buf, sizeof(buf) - 1, 0, (struct sockaddr*)&from, &flen);
            if (n > 0) {
                buf[n] = 0;
                int p = 0;
                if (sscanf(buf, "MANGADS_STORE %d", &p) == 1 && p > 0 && p < 65536) {
                    outHost = inet_ntoa(from.sin_addr);
                    outPort = p;
                    found = true;
                    break;
                }
            }
        }
    }
    close(fd);
    return found;
}

bool httpGet(const std::string& host, int port, const std::string& path,
             std::vector<uint8_t>& outBody, std::map<std::string, std::string>& outHeaders,
             int& outStatus, std::string& err, int timeoutMs, size_t maxBytes) {
    outBody.clear();
    outHeaders.clear();
    outStatus = 0;
    if (!ensureInit(err)) return false;
    if (isHttpsHost(host, port)) {
        return curlHttpGet(host, port, path, outBody, outHeaders, outStatus, err, timeoutMs, maxBytes);
    }

    int fd = connectHost(host, port, std::min(timeoutMs, 3500), err);
    if (fd < 0) return false;

    std::string req = "GET " + path + " HTTP/1.0\r\nHost: " + host + ":" + std::to_string(port) +
                      "\r\nConnection: close\r\n\r\n";
    if (!sendAll(fd, req.data(), req.size())) {
        close(fd);
        err = i18n::kErrNetSendReq;
        return false;
    }

    std::string head, left;
    if (!readHttpHead(fd, head, left, timeoutMs, nullptr, err)) {
        close(fd);
        return false;
    }
    if (!parseHeaders(head, outStatus, outHeaders)) {
        close(fd);
        err = i18n::kErrNetBadHttp;
        return false;
    }

    if (!left.empty()) {
        if (left.size() > maxBytes) {
            close(fd);
            err = i18n::kErrNetRespTooBig;
            return false;
        }
        outBody.insert(outBody.end(), left.begin(), left.end());
    }
    auto it = outHeaders.find("content-length");
    if (it != outHeaders.end()) {
        size_t cl = (size_t)strtoul(it->second.c_str(), nullptr, 10);
        if (cl > maxBytes) {
            close(fd);
            err = i18n::kErrNetRespTooBig;
            return false;
        }
        outBody.reserve(cl);
    }

    std::vector<uint8_t> buf(32768);
    while (true) {
        ssize_t n = recvTimeout(fd, buf.data(), buf.size(), timeoutMs, nullptr);
        if (n == 0) break;
        if (n < 0) {
            close(fd);
            err = n == -3 ? i18n::kErrNetRecvTimeout : i18n::kErrNetReadResp;
            return false;
        }
        if (outBody.size() + (size_t)n > maxBytes) {
            close(fd);
            err = i18n::kErrNetRespTooBig;
            return false;
        }
        outBody.insert(outBody.end(), buf.data(), buf.data() + n);
    }
    close(fd);
    return true;
}

bool httpDownloadFile(const std::string& host, int port, const std::string& path,
                      const std::string& tmpPath, std::atomic<uint64_t>& doneBytes,
                      std::atomic<uint64_t>& totalBytes, std::atomic<bool>& cancel,
                      std::map<std::string, std::string>& outHeaders, std::string& err,
                      int timeoutMs) {
    uint64_t knownTotal = totalBytes.load();
    doneBytes = 0;
    totalBytes = isHttpsHost(host, port) ? knownTotal : 0;
    outHeaders.clear();
    if (!ensureInit(err)) return false;
    if (isHttpsHost(host, port)) {
        return curlDownloadFile(host, port, path, tmpPath, doneBytes, totalBytes, cancel,
                                outHeaders, err, timeoutMs);
    }

    int fd = connectHost(host, port, 4000, err);
    if (fd < 0) return false;

    std::string req = "GET " + path + " HTTP/1.0\r\nHost: " + host + ":" + std::to_string(port) +
                      "\r\nConnection: close\r\n\r\n";
    if (!sendAll(fd, req.data(), req.size())) {
        close(fd);
        err = i18n::kErrNetSendReq;
        return false;
    }

    std::string head, left;
    if (!readHttpHead(fd, head, left, timeoutMs, &cancel, err)) {
        close(fd);
        return false;
    }
    int status = 0;
    if (!parseHeaders(head, status, outHeaders) || status != 200) {
        close(fd);
        err = status ? i18n::storeServerHttpErr(status) : std::string(i18n::kErrNetBadHttp);
        return false;
    }

    uint64_t expected = 0;
    auto it = outHeaders.find("content-length");
    if (it != outHeaders.end()) {
        expected = strtoull(it->second.c_str(), nullptr, 10);
        totalBytes = expected;
    }

    FILE* f = fopen(tmpPath.c_str(), "wb");
    if (!f) {
        close(fd);
        err = i18n::kErrSdWrite;
        return false;
    }
    setvbuf(f, nullptr, _IOFBF, 131072);

    bool ok = true;
    uint64_t written = 0;
    if (!left.empty()) {
        if (fwrite(left.data(), 1, left.size(), f) != left.size()) {
            ok = false;
            err = i18n::kErrNetSdWriteErr;
        } else {
            written += left.size();
            doneBytes = written;
        }
    }

    std::vector<uint8_t> buf(65536);
    while (ok) {
        if (cancel.load()) {
            ok = false;
            err = i18n::kStoreDlCancelled;
            break;
        }
        ssize_t n = recvTimeout(fd, buf.data(), buf.size(), timeoutMs, &cancel);
        if (n == 0) break;
        if (n == -2) {
            ok = false;
            err = i18n::kStoreDlCancelled;
            break;
        }
        if (n < 0) {
            ok = false;
            err = n == -3 ? i18n::kErrNetDlTimeout : i18n::kErrNetConnLost;
            break;
        }
        if (fwrite(buf.data(), 1, (size_t)n, f) != (size_t)n) {
            ok = false;
            err = i18n::kErrNetSdFull;
            break;
        }
        written += (size_t)n;
        doneBytes = written;
    }

    if (fclose(f) != 0 && ok) {
        ok = false;
        err = i18n::kErrNetSdClose;
    }
    close(fd);
    if (ok && expected > 0 && written != expected) {
        ok = false;
        err = i18n::kErrNetDlIncomplete;
    }
    if (!ok) remove(tmpPath.c_str());
    return ok;
}
#endif

}  // namespace net
