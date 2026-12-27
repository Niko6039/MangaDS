#pragma once
// Standalone direct nHentai API v2 client for Nintendo 3DS (no PC server required).
// Uses libcurl + mbedTLS with DoH (1.1.1.1 / 8.8.8.8) and writes uncompressed ZIP_STORED CBZs.
#include <atomic>
#include <cstdint>
#include <string>
#include <vector>

namespace nh {

struct Item {
    std::string code;
    std::string title;
    std::string genres;
    std::string desc;
    std::string lang;
    std::string info;
    std::string coverUrl;
    int pages = 0;
    int favorites = 0;
};

struct Detail {
    Item item;
    std::string fullCoverUrl;
    std::vector<std::string> pageUrls;
};

void cleanup();
void logLine(const std::string& line);

bool search(const std::string& query, int page, std::vector<Item>& outItems, bool& outHasNext,
            std::string& err, const std::string& langFilter = "",
            const std::vector<std::string>& tagsFilter = {}, int minFavorites = 0,
            int maxFavorites = 0, const std::string& sortMode = "");
bool detail(const std::string& code, Detail& outDetail, std::string& err);
bool fetchCover(const std::string& url, std::vector<uint8_t>& outBytes, std::string& err);
bool downloadCbz(const std::string& code, const std::string& tmpPath, std::string& outFilename,
                 std::atomic<int>& donePages, std::atomic<int>& totalPages,
                 std::atomic<bool>& cancel, std::string& err);

}  // namespace nh
