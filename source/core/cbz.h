#pragma once
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

// Reads pages from a CBZ (ZIP) file. Pages are in natural reading order.
class Cbz {
public:
    Cbz() = default;
    ~Cbz() { close(); }
    Cbz(const Cbz&) = delete;
    Cbz& operator=(const Cbz&) = delete;

    bool open(const std::string& path, std::string& err);
    void close();
    size_t pageCount() const { return pages_.size(); }
    const std::string& pageName(size_t i) const { return pages_[i].name; }
    bool readPage(size_t i, std::vector<uint8_t>& out, std::string& err, bool checkCrc = false);
    // The first bytes of a page, enough to read its dimensions.
    bool peekPage(size_t i, size_t bytes, std::vector<uint8_t>& out);
    const std::string& comment() const { return comment_; }
    bool readInfo(std::vector<uint8_t>& out);  // ComicInfo.xml, if the file has one

private:
    struct Entry {
        std::string name;
        uint32_t packed, size, offset, crc;
        uint16_t method, flags;
    };
    bool read(const Entry& e, std::vector<uint8_t>& out, std::string& err, bool checkCrc);

    int f_ = -1;  // plain file handle: stdio would fetch pages 1 KB at a time
    uint32_t fileSize_ = 0;
    std::vector<Entry> pages_, info_;
    std::string comment_;
};

// Writes an uncompressed (STORE) ZIP/CBZ archive with UTF-8 entry names and 64 KB stdio buffering.
class ZipWriter {
public:
    explicit ZipWriter(const std::string& path);
    ~ZipWriter();
    ZipWriter(const ZipWriter&) = delete;
    ZipWriter& operator=(const ZipWriter&) = delete;

    bool ok() const { return ok_; }
    bool closeFailed() const { return closeFailed_; }
    bool add(const std::string& name, const uint8_t* data, size_t len);
    bool add(const std::string& name, const std::vector<uint8_t>& data);
    bool finish(const std::string& comment = "");

private:
    static void put(std::vector<uint8_t>& v, uint32_t x, int bytes);
    void write(const void* p, size_t n);

    FILE* f_ = nullptr;
    bool ok_ = false;
    bool closeFailed_ = false;
    uint32_t pos_ = 0;
    uint32_t count_ = 0;
    std::vector<uint8_t> dir_;
};
