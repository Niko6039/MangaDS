#pragma once
// HTTP / HTTPS + UDP LAN discovery client for the MangaDS Wi-Fi & Cloud Store.
// Keeps LAN plain-HTTP on fast TCP sockets and routes HTTPS/TLS requests through libcurl.
#include <atomic>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace net {

bool ensureInit(std::string& err);
void shutdown();

std::string urlEncode(const std::string& s);
std::string urlDecode(const std::string& s);

// Endpoint parsing & classification helpers shared with store config / UI.
bool parseEndpoint(const std::string& raw, std::string& outHost, int& outPort, int defaultPort = 8787);
bool isHttpsHost(const std::string& host, int port);
bool isRemoteHost(const std::string& host, int port);
std::string buildBaseUrl(const std::string& host, int port);

// Broadcasts MANGADS_DISCOVER over the local Wi-Fi subnet and returns the server IP/port.
bool discover(int discPort, std::string& outHost, int& outPort, int timeoutMs = 1500);

bool httpGet(const std::string& host, int port, const std::string& path,
             std::vector<uint8_t>& outBody, std::map<std::string, std::string>& outHeaders,
             int& outStatus, std::string& err, int timeoutMs = 10000,
             size_t maxBytes = 2u << 20);

bool httpDownloadFile(const std::string& host, int port, const std::string& path,
                      const std::string& tmpPath, std::atomic<uint64_t>& doneBytes,
                      std::atomic<uint64_t>& totalBytes, std::atomic<bool>& cancel,
                      std::map<std::string, std::string>& outHeaders, std::string& err,
                      int timeoutMs = 15000);

}  // namespace net
