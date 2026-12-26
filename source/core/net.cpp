#include "net.h"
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
#include <fcntl.h>
#include <malloc.h>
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

static int hexVal(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

std::string urlDecode(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '%' && i + 2 < s.size()) {
            int hi = hexVal(s[i + 1]), lo = hexVal(s[i + 2]);
            if (hi >= 0 && lo >= 0) {
                out += (char)((hi << 4) | lo);
                i += 2;
                continue;
            }
        }
        out += s[i] == '+' ? ' ' : s[i];
    }
    return out;
}

#ifndef __3DS__
bool ensureInit(std::string& err) {
    err = "Rete non disponibile nella build PC";
    return false;
}
void shutdown() {}
bool discover(int, std::string&, int&, int) { return false; }
bool httpGet(const std::string&, int, const std::string&, std::vector<uint8_t>&,
             std::map<std::string, std::string>&, int&, std::string& err, int, size_t) {
    err = "Rete non disponibile";
    return false;
}
bool httpDownloadFile(const std::string&, int, const std::string&, const std::string&,
                      std::atomic<uint64_t>&, std::atomic<uint64_t>&, std::atomic<bool>&,
                      std::map<std::string, std::string>&, std::string& err, int) {
    err = "Rete non disponibile";
    return false;
}
#else

static u32* g_socBuf = nullptr;
static bool g_socReady = false;
static const u32 kSocBufSize = 0x40000;  // 256 KB page-aligned, light enough for Old 3DS XL

bool ensureInit(std::string& err) {
    if (g_socReady) return true;
    g_socBuf = (u32*)memalign(0x1000, kSocBufSize);
    if (!g_socBuf) {
        err = "Memoria rete insufficiente";
        return false;
    }
    Result r = socInit(g_socBuf, kSocBufSize);
    if (R_FAILED(r)) {
        free(g_socBuf);
        g_socBuf = nullptr;
        err = "Wi-Fi non attivo o errore SOC";
        return false;
    }
    g_socReady = true;
    return true;
}

void shutdown() {
    if (!g_socReady) return;
    socExit();
    free(g_socBuf);
    g_socBuf = nullptr;
    g_socReady = false;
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
            err = "Indirizzo server non valido";
            return -1;
        }
        memcpy(&addr.sin_addr, he->h_addr_list[0], sizeof(addr.sin_addr));
    }

    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        err = "Errore apertura socket";
        return -1;
    }
    setNonBlock(fd, true);
    int rc = connect(fd, (struct sockaddr*)&addr, sizeof(addr));
    if (rc < 0 && errno != EINPROGRESS && errno != EALREADY && errno != EAGAIN &&
        errno != EWOULDBLOCK && errno != -26) {
        int e = errno;
        close(fd);
        err = "Connessione rifiutata (" + std::to_string(e) + ")";
        return -1;
    }
    if (rc != 0) {
        double endMs = plat::nowMs() + timeoutMs;
        bool connected = false;
        while (!connected) {
            double rem = endMs - plat::nowMs();
            if (rem <= 0) {
                close(fd);
                err = "Timeout connessione server";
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
                        err = "Server irraggiungibile (" + std::to_string(soErr) + ")";
                        return -1;
                    }
                    // Give getpeername() one more short wait unless clearly refused.
                    if (soErr == ECONNREFUSED || soErr == EHOSTUNREACH || soErr == ENETUNREACH) {
                        close(fd);
                        err = "Server irraggiungibile (" + std::to_string(soErr) + ")";
                        return -1;
                    }
                }
            } else if (sr < 0 && errno != EINTR) {
                int e = errno;
                close(fd);
                err = "Errore connessione (" + std::to_string(e) + ")";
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

static std::string toLower(std::string s) {
    for (char& c : s) c = (char)tolower((unsigned char)c);
    return s;
}

static std::string trim(std::string s) {
    while (!s.empty() && (s.front() == ' ' || s.front() == '\t' || s.front() == '\r' || s.front() == '\n'))
        s.erase(s.begin());
    while (!s.empty() && (s.back() == ' ' || s.back() == '\t' || s.back() == '\r' || s.back() == '\n'))
        s.pop_back();
    return s;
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
            headers[toLower(trim(line.substr(0, col)))] = trim(line.substr(col + 1));
        }
    }
    return status > 0;
}

static bool readHttpHead(int fd, std::string& outHead, std::string& outLeftover, int timeoutMs,
                         std::atomic<bool>* cancel, std::string& err) {
    std::string buf;
    char tmp[1024];
    while (buf.size() < 16384) {
        ssize_t n = recvTimeout(fd, tmp, sizeof(tmp), timeoutMs, cancel);
        if (n == -2) { err = "Annullato"; return false; }
        if (n == -3) { err = "Timeout risposta server"; return false; }
        if (n <= 0) { err = "Connessione interrotta"; return false; }
        buf.append(tmp, (size_t)n);
        size_t sep = buf.find("\r\n\r\n");
        if (sep != std::string::npos) {
            outHead = buf.substr(0, sep);
            outLeftover = buf.substr(sep + 4);
            return true;
        }
    }
    err = "Header HTTP troppo lungo";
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

    int fd = connectHost(host, port, std::min(timeoutMs, 3500), err);
    if (fd < 0) return false;

    std::string req = "GET " + path + " HTTP/1.0\r\nHost: " + host + ":" + std::to_string(port) +
                      "\r\nConnection: close\r\n\r\n";
    if (!sendAll(fd, req.data(), req.size())) {
        close(fd);
        err = "Errore invio richiesta";
        return false;
    }

    std::string head, left;
    if (!readHttpHead(fd, head, left, timeoutMs, nullptr, err)) {
        close(fd);
        return false;
    }
    if (!parseHeaders(head, outStatus, outHeaders)) {
        close(fd);
        err = "Risposta HTTP non valida";
        return false;
    }

    if (!left.empty()) {
        if (left.size() > maxBytes) {
            close(fd);
            err = "Risposta troppo grande";
            return false;
        }
        outBody.insert(outBody.end(), left.begin(), left.end());
    }
    auto it = outHeaders.find("content-length");
    if (it != outHeaders.end()) {
        size_t cl = (size_t)strtoul(it->second.c_str(), nullptr, 10);
        if (cl > maxBytes) {
            close(fd);
            err = "Risposta troppo grande";
            return false;
        }
        outBody.reserve(cl);
    }

    uint8_t buf[8192];
    while (true) {
        ssize_t n = recvTimeout(fd, buf, sizeof(buf), timeoutMs, nullptr);
        if (n == 0) break;
        if (n < 0) {
            close(fd);
            err = n == -3 ? "Timeout scaricamento" : "Errore lettura risposta";
            return false;
        }
        if (outBody.size() + (size_t)n > maxBytes) {
            close(fd);
            err = "Risposta troppo grande";
            return false;
        }
        outBody.insert(outBody.end(), buf, buf + n);
    }
    close(fd);
    return true;
}

bool httpDownloadFile(const std::string& host, int port, const std::string& path,
                      const std::string& tmpPath, std::atomic<uint64_t>& doneBytes,
                      std::atomic<uint64_t>& totalBytes, std::atomic<bool>& cancel,
                      std::map<std::string, std::string>& outHeaders, std::string& err,
                      int timeoutMs) {
    doneBytes = 0;
    totalBytes = 0;
    outHeaders.clear();
    if (!ensureInit(err)) return false;

    int fd = connectHost(host, port, 4000, err);
    if (fd < 0) return false;

    std::string req = "GET " + path + " HTTP/1.0\r\nHost: " + host + ":" + std::to_string(port) +
                      "\r\nConnection: close\r\n\r\n";
    if (!sendAll(fd, req.data(), req.size())) {
        close(fd);
        err = "Errore invio richiesta";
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
        err = status ? ("Errore server HTTP " + std::to_string(status)) : "Risposta HTTP non valida";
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
        err = "Impossibile scrivere sulla SD";
        return false;
    }
    setvbuf(f, nullptr, _IOFBF, 65536);

    bool ok = true;
    uint64_t written = 0;
    if (!left.empty()) {
        if (fwrite(left.data(), 1, left.size(), f) != left.size()) {
            ok = false;
            err = "Errore scrittura SD";
        } else {
            written += left.size();
            doneBytes = written;
        }
    }

    std::vector<uint8_t> buf(16384);
    while (ok) {
        if (cancel.load()) {
            ok = false;
            err = "Download annullato";
            break;
        }
        ssize_t n = recvTimeout(fd, buf.data(), buf.size(), timeoutMs, &cancel);
        if (n == 0) break;
        if (n == -2) {
            ok = false;
            err = "Download annullato";
            break;
        }
        if (n < 0) {
            ok = false;
            err = n == -3 ? "Timeout download" : "Connessione interrotta";
            break;
        }
        if (fwrite(buf.data(), 1, (size_t)n, f) != (size_t)n) {
            ok = false;
            err = "Spazio SD insufficiente";
            break;
        }
        written += (size_t)n;
        doneBytes = written;
    }

    if (fclose(f) != 0 && ok) {
        ok = false;
        err = "Errore chiusura file SD";
    }
    close(fd);
    if (ok && expected > 0 && written != expected) {
        ok = false;
        err = "Download incompleto";
    }
    if (!ok) remove(tmpPath.c_str());
    return ok;
}
#endif

}  // namespace net
