#include "shrink.h"
#include "../i18n.h"
#include "cbz.h"
#include "image.h"
#include "library.h"
#include "natsort.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

static const char* const kTag = "MangaDS width ";
static const char* const kQualityTag = " quality ";
static const char* const kLosslessTag = "MangaDS lossless";
static const char* const kPart = ".mds-part";  // unfinished new file
static const char* const kOld = ".mds-old";    // the original, until the new file is in place

int shrunkWidth(const std::string& c) {
    std::string tag = kTag;
    return c.compare(0, tag.size(), tag) == 0 ? atoi(c.c_str() + tag.size()) : 0;
}

const ShrinkLevel kLevels[kShrinkLevels] = {
    {i18n::kShrinkLvlLossless, 0, 0, 0},   {i18n::kShrinkLvlSharp, 800, 82, 195},   {i18n::kShrinkLvlGood, 640, 78, 140},
    {i18n::kShrinkLvlBalanced, 640, 55, 101}, {i18n::kShrinkLvlSmall, 480, 65, 73}, {i18n::kShrinkLvlTiny, 400, 50, 45},
};

// True when making this book smaller again would only cost quality.
static bool alreadyDone(const std::string& c, const ShrinkOptions& o) {
    const int width = shrunkWidth(c);
    if (c.compare(0, strlen(kTag), kTag) != 0) return o.quality == 0 && c == kLosslessTag;
    if (o.quality == 0) return true;
    size_t q = c.find(kQualityTag);
    const int quality = q == std::string::npos ? 78 : atoi(c.c_str() + q + strlen(kQualityTag));
    const bool sameSize = o.width == 0 || (width && o.width >= width);
    return sameSize && o.quality >= quality && !o.gray;
}

// "Book (640px 78)" for "Book", and also for "Book (800px 82)".
static std::string copyName(const std::string& path, const ShrinkOptions& o) {
    std::string n = path.substr(0, path.size() - 4);
    size_t at = n.rfind(" (");
    if (at != std::string::npos && n.back() == ')') {
        std::string in = n.substr(at + 2, n.size() - at - 3);
        if (in == "small" || in == "lossless" || in.find("px ") != std::string::npos) n.resize(at);
    }
    if (o.quality == 0) return n + " (lossless).cbz";
    std::string size = o.width ? std::to_string(o.width) : "full ";
    return n + " (" + size + "px " + std::to_string(o.quality) + (o.gray ? " bw" : "") + ").cbz";
}

bool recoverShrink(const std::string& path) {
    if (hasExtension(path, kPart)) return remove(path.c_str()) == 0;
    if (!hasExtension(path, kOld)) return false;
    std::string book = path.substr(0, path.size() - std::string(kOld).size());
    if (exists(book)) return remove(path.c_str()) == 0;  // the checked copy made it into place
    return rename(path.c_str(), book.c_str()) == 0;
}

namespace {
bool writeSmaller(Cbz& in, const std::string& part, const ShrinkOptions& opt, ShrinkProgress& pr,
                  std::string& err) {
    const char* const writeError = i18n::kErrSdWrite;
    ZipWriter out(part);
    std::vector<uint8_t> data, small;
    if (in.readInfo(data)) out.add("ComicInfo.xml", data);
    for (size_t i = 0; i < in.pageCount(); i++) {
        if (pr.cancel) {
            err = i18n::kErrStopped;
            return false;
        }
        if (!in.readPage(i, data, err)) {
            err = i18n::errPageDamagedAt(i + 1);
            return false;
        }
        Bitmap bmp;
        ImageInfo info;
        std::string ignored, name = in.pageName(i);
        bool better;
        if (opt.quality == 0)
            better = repackJpeg(data, small) && small.size() < data.size();
        else  // a tiny gain is not worth a second round of JPEG
            better = decodeImage(data, {Target::MaxWidth, opt.width ? opt.width : 16383, 0}, bmp, info, ignored) &&
                     encodeJpeg(bmp, opt.quality, opt.gray, small) && small.size() < data.size() / 20 * 19;
        // Pages that can't be decoded, or that wouldn't get smaller, are copied unchanged.
        if (better) {
            data.swap(small);
            if (!hasExtension(name, ".jpg") && !hasExtension(name, ".jpeg")) name += ".jpg";
        }
        if (!out.add(name, data)) {
            err = writeError;
            return false;
        }
        pr.page = (int)i + 1;
    }
    std::string tag = kLosslessTag;
    if (opt.quality) tag = kTag + std::to_string(opt.width) + kQualityTag + std::to_string(opt.quality);
    if (!out.finish(tag)) {
        err = writeError;
        return false;
    }
    return true;
}

bool checkCopy(const std::string& part, size_t pages) {
    Cbz z;
    std::string err;
    std::vector<uint8_t> data;
    if (!z.open(part, err) || z.pageCount() != pages) return false;
    for (size_t i = 0; i < pages; i++)
        if (!z.readPage(i, data, err, true)) return false;
    return true;
}
}  // namespace

ShrinkResult shrinkCbz(const std::string& path, const ShrinkOptions& opt, uint64_t freeBytes,
                       ShrinkProgress& pr) {
    ShrinkResult r;
    r.path = path;
    r.before = r.after = fileSize(path);
    pr.page = 0;
    pr.pages = 0;
    auto skip = [&](const char* why) {
        r.note = why;
        return r;
    };

    Cbz in;
    if (!in.open(path, r.note)) return r;
    if (alreadyDone(in.comment(), opt)) return skip(i18n::kErrAlreadyShrunk);
    if (freeBytes < r.before + (4u << 20)) return skip(i18n::kErrNoFreeSpace);
    std::string target = opt.replace ? path : copyName(path, opt);
    if (!opt.replace && exists(target)) return skip(i18n::kErrCopyExists);

    std::string part = path + kPart, old = path + kOld;
    size_t pages = in.pageCount();
    pr.pages = (int)pages;
    auto giveUp = [&](const char* why) {
        remove(part.c_str());
        return skip(why);
    };
    std::string err;
    if (!writeSmaller(in, part, opt, pr, err)) return giveUp(err.c_str());
    in.close();
    uint64_t after = fileSize(part);
    if (after >= r.before / 100 * (opt.quality ? 97 : 99)) return giveUp(i18n::kErrNoSpaceSaved);
    if (!checkCopy(part, pages)) return giveUp(i18n::kErrCheckNewFile);

    if (opt.replace) {
        if (rename(path.c_str(), old.c_str()) != 0) return giveUp(i18n::kErrReplaceOrig);
        if (rename(part.c_str(), path.c_str()) != 0) {
            rename(old.c_str(), path.c_str());
            return giveUp(i18n::kErrReplaceOrig);
        }
        remove(old.c_str());
    } else if (rename(part.c_str(), target.c_str()) != 0) {
        return giveUp(i18n::kErrSaveCopy);
    }
    r.after = after;
    r.newPath = target;
    return r;
}
