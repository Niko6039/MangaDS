#include "cbz.h"
#include "../i18n.h"
#include "natsort.h"
#include "limits.h"
#include <algorithm>
#include <fcntl.h>
#include <unistd.h>
#include <zlib.h>

static bool isComicInfoName(const std::string& path) {
    size_t slash = path.find_last_of('/');
    std::string base = slash == std::string::npos ? path : path.substr(slash + 1);
    if (base.size() != 13) return false;
    const char* ref = "comicinfo.xml";
    for (size_t i = 0; i < 13; i++) {
        char c = base[i];
        if (c >= 'A' && c <= 'Z') c += 32;
        if (c != ref[i]) return false;
    }
    return true;
}

static const uint32_t kMaxPageBytes = 32u << 20;
static const uint32_t kMaxDirectoryBytes = 8u << 20;

static uint16_t u16(const uint8_t* p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t u32le(const uint8_t* p) { return u16(p) | (uint32_t)u16(p + 2) << 16; }

static bool readAt(int f, uint32_t pos, void* out, size_t n) {
    if (lseek(f, (off_t)pos, SEEK_SET) < 0) return false;
    for (uint8_t* p = (uint8_t*)out; n;) {
        ssize_t got = read(f, p, n);
        if (got <= 0) return false;
        p += got;
        n -= got;
    }
    return true;
}

void Cbz::close() {
    if (f_ >= 0) ::close(f_);
    f_ = -1;
    pages_.clear();
    info_.clear();
    comment_.clear();
}

bool Cbz::open(const std::string& path, std::string& err) {
    close();
    auto fail = [&](const char* m) { err = m; close(); return false; };

    f_ = ::open(path.c_str(), O_RDONLY);
    if (f_ < 0) return fail(i18n::kErrCbzOpen);
    int64_t size = lseek(f_, 0, SEEK_END);
    if (size < 0) return fail(i18n::kErrCbzSize);
    if (size > 0x7fffffff) return fail(i18n::kErrCbzTooBig2G);
    if (size < 22) return fail(i18n::kErrCbzTooSmall);
    fileSize_ = (uint32_t)size;

    // The end record is last, followed only by an optional comment of up to 64 KB.
    uint32_t tailLen = std::min<uint32_t>(fileSize_, 22 + 65535);
    std::vector<uint8_t> tail(tailLen);
    if (!readAt(f_, fileSize_ - tailLen, tail.data(), tailLen)) return fail(i18n::kErrCbzRead);
    const uint8_t* end = nullptr;
    for (int64_t i = (int64_t)tailLen - 22; i >= 0; i--)
        if (u32le(&tail[i]) == 0x06054b50) { end = &tail[i]; break; }
    if (!end) return fail(i18n::kErrCbzDamagedOrCbr);

    size_t commentMax = tail.data() + tail.size() - (end + 22);
    comment_.assign((const char*)end + 22, std::min<size_t>(u16(end + 20), commentMax));
    uint32_t count = u16(end + 10), dirSize = u32le(end + 12), dirPos = u32le(end + 16);
    if (count == 0xffff || dirPos == 0xffffffffu) return fail(i18n::kErrCbzZip64);
    if (dirSize > kMaxDirectoryBytes || (uint64_t)dirPos + dirSize > fileSize_)
        return fail(i18n::kErrCbzBadIndex);

    std::vector<uint8_t> dir(dirSize);
    if (dirSize && !readAt(f_, dirPos, dir.data(), dirSize)) return fail(i18n::kErrCbzReadIndex);
    size_t p = 0;
    for (uint32_t n = 0; n < count; n++) {
        if (p + 46 > dir.size() || u32le(&dir[p]) != 0x02014b50)
            return fail(i18n::kErrCbzBadIndex);
        const uint8_t* e = &dir[p];
        size_t nameLen = u16(e + 28), skip = 46 + nameLen + u16(e + 30) + u16(e + 32);
        if (p + skip > dir.size()) return fail(i18n::kErrCbzBadIndex);
        Entry en;
        en.name.assign((const char*)e + 46, nameLen);
        std::replace(en.name.begin(), en.name.end(), '\\', '/');
        en.flags = u16(e + 8);
        en.method = u16(e + 10);
        en.crc = u32le(e + 16);
        en.packed = u32le(e + 20);
        en.size = u32le(e + 24);
        en.offset = u32le(e + 42);
        if (isPageName(en.name)) pages_.push_back(std::move(en));
        else if (isComicInfoName(en.name)) info_.push_back(std::move(en));
        p += skip;
    }
    if (pages_.empty()) return fail(i18n::kErrCbzNoPages);
    std::sort(pages_.begin(), pages_.end(),
              [](const Entry& a, const Entry& b) { return naturalLess(a.name, b.name); });
    return true;
}

bool Cbz::readPage(size_t i, std::vector<uint8_t>& out, std::string& err, bool checkCrc) {
    if (i >= pages_.size()) {
        err = i18n::kErrCbzNoSuchPage;
        return false;
    }
    return read(pages_[i], out, err, checkCrc);
}

bool Cbz::peekPage(size_t i, size_t bytes, std::vector<uint8_t>& out) {
    out.clear();
    if (i >= pages_.size() || f_ < 0) return false;
    const Entry& e = pages_[i];
    if (e.flags & 1 || e.offset >= fileSize_) return false;
    // The header in front is short, so one read normally covers both.
    std::vector<uint8_t> raw(std::min<size_t>(bytes + 512, fileSize_ - e.offset));
    if (raw.size() < 30 || !readAt(f_, e.offset, raw.data(), raw.size()) || u32le(raw.data()) != 0x04034b50)
        return false;
    size_t skip = 30 + u16(&raw[26]) + u16(&raw[28]);
    if (skip >= raw.size()) return false;
    raw.erase(raw.begin(), raw.begin() + skip);
    if (raw.size() > e.packed) raw.resize(e.packed);
    if (raw.empty()) return false;
    if (e.method == 0) {
        out.swap(raw);
        return true;
    }
    out.resize(bytes);
    z_stream z = {};
    z.next_in = raw.data();
    z.avail_in = raw.size();
    z.next_out = out.data();
    z.avail_out = out.size();
    if (e.method != 8 || inflateInit2(&z, -MAX_WBITS) != Z_OK) return false;
    inflate(&z, Z_SYNC_FLUSH);
    out.resize(z.total_out);
    inflateEnd(&z);
    return !out.empty();
}

bool Cbz::readInfo(std::vector<uint8_t>& out) {
    std::string err;
    return !info_.empty() && read(info_[0], out, err, true);
}

bool Cbz::read(const Entry& e, std::vector<uint8_t>& out, std::string& err, bool checkCrc) {
    out.clear();
    auto fail = [&](const char* m) { err = m; out.clear(); return false; };
    if (f_ < 0) return fail(i18n::kErrCbzClosed);
    if (e.flags & 1) return fail(i18n::kErrCbzPassword);
    if (e.method != 0 && e.method != 8) return fail(i18n::kErrCbzCompression);
    if (e.size == 0 || e.size > kMaxPageBytes || e.packed > kMaxPageBytes)
        return fail(i18n::kErrCbzPage32M);
    if ((uint64_t)e.size + (e.method ? e.packed : 0) > memoryLimits.file)
        return fail(i18n::kErrPageTooBigConsole);
    if (!roomFor((uint64_t)e.size + (e.method ? e.packed : 0))) return fail(i18n::kErrNotEnoughMem);

    uint8_t h[30];
    if ((uint64_t)e.offset + 30 > fileSize_ || !readAt(f_, e.offset, h, 30) ||
        u32le(h) != 0x04034b50)
        return fail(i18n::kErrCbzBadHeader);
    uint64_t data = (uint64_t)e.offset + 30 + u16(h + 26) + u16(h + 28);
    if (data + e.packed > fileSize_) return fail(i18n::kErrCbzTruncated);

    if (e.method == 0) {
        if (e.packed != e.size) return fail(i18n::kErrCbzDamagedPage);
        out.resize(e.size);
        if (!readAt(f_, (uint32_t)data, out.data(), e.size)) return fail(i18n::kErrCbzReadPage);
    } else {
        std::vector<uint8_t> packed(e.packed);
        if (e.packed == 0 || !readAt(f_, (uint32_t)data, packed.data(), e.packed))
            return fail(i18n::kErrCbzReadPage);
        out.resize(e.size);
        z_stream z = {};
        z.next_in = packed.data();
        z.avail_in = e.packed;
        z.next_out = out.data();
        z.avail_out = e.size;
        if (inflateInit2(&z, -MAX_WBITS) != Z_OK) return fail(i18n::kErrOutOfMemory);
        int r = inflate(&z, Z_FINISH);
        uint32_t got = z.total_out;
        inflateEnd(&z);
        if (r != Z_STREAM_END || got != e.size) return fail(i18n::kErrCbzDamagedPage);
    }
    if (checkCrc && crc32(0, out.data(), out.size()) != e.crc) return fail(i18n::kErrCbzCorrupted);
    return true;
}

ZipWriter::ZipWriter(const std::string& path) : f_(fopen(path.c_str(), "wb")), ok_(f_ != nullptr) {
    if (f_) setvbuf(f_, nullptr, _IOFBF, 64 * 1024);
}

ZipWriter::~ZipWriter() {
    if (f_) fclose(f_);
}

void ZipWriter::put(std::vector<uint8_t>& v, uint32_t x, int bytes) {
    for (int i = 0; i < bytes; i++) v.push_back(i < 4 ? (uint8_t)(x >> (i * 8)) : 0);
}

void ZipWriter::write(const void* p, size_t n) {
    if (ok_ && n && fwrite(p, 1, n, f_) != n) ok_ = false;
    pos_ += (uint32_t)n;
}

bool ZipWriter::add(const std::string& name, const uint8_t* data, size_t len) {
    if (!ok_ || !f_) return false;
    if (name.size() > 0xFFFF || count_ >= 0xFFFF ||
        (uint64_t)pos_ + 30 + name.size() + len > 0xFFFFFFFFull) {
        ok_ = false;
        return false;
    }
    uint32_t crc = len ? (uint32_t)crc32(0, data, (uInt)len) : 0;
    uint32_t at = pos_;
    std::vector<uint8_t> common;  // fields shared by both kinds of header
    put(common, 20, 2);           // version needed
    put(common, 0x800, 2);        // UTF-8 names
    put(common, 0, 2);            // stored
    put(common, 0x00210000, 4);   // 1980-01-01
    put(common, crc, 4);
    put(common, (uint32_t)len, 4);
    put(common, (uint32_t)len, 4);
    put(common, (uint32_t)name.size(), 2);
    put(common, 0, 2);

    std::vector<uint8_t> local;
    put(local, 0x04034b50, 4);
    local.insert(local.end(), common.begin(), common.end());
    write(local.data(), local.size());
    write(name.data(), name.size());
    if (len) write(data, len);

    put(dir_, 0x02014b50, 4);
    put(dir_, 20, 2);
    dir_.insert(dir_.end(), common.begin(), common.end());
    put(dir_, 0, 10);  // comment length, disk, attributes
    put(dir_, at, 4);
    dir_.insert(dir_.end(), name.begin(), name.end());
    count_++;
    return ok_;
}

bool ZipWriter::add(const std::string& name, const std::vector<uint8_t>& data) {
    return add(name, data.data(), data.size());
}

bool ZipWriter::finish(const std::string& comment) {
    if (!f_) {
        ok_ = false;
        return false;
    }
    uint32_t at = pos_;
    uint16_t commentLen = (uint16_t)std::min<size_t>(comment.size(), 0xFFFF);
    write(dir_.data(), dir_.size());
    std::vector<uint8_t> e;
    put(e, 0x06054b50, 4);
    put(e, 0, 4);
    put(e, count_, 2);
    put(e, count_, 2);
    put(e, (uint32_t)dir_.size(), 4);
    put(e, at, 4);
    put(e, commentLen, 2);
    e.insert(e.end(), comment.begin(), comment.begin() + commentLen);
    write(e.data(), e.size());
    if (fclose(f_) != 0) {
        if (ok_) closeFailed_ = true;
        ok_ = false;
    }
    f_ = nullptr;
    return ok_;
}
