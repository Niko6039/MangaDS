#pragma once
// Settings and reading progress, kept as small text files in /3ds/MangaDS.
#include <cstdint>
#include <map>
#include <set>

struct Settings {
    bool light = false, animate = true, leftToRight = false, wide = false, panelFrame = true,
         panelOverlay = false, panelZoomStops = true;
    int view = 0, zoom = 0;     // view: big page, book, panels, scroll; zoom: big page only
    int music = 2, sounds = 3;  // 0-5
    int hinted = 0;             // how many of the reader's tips have been shown
    int mode = 0;               // 0 picks by console, 1 standard, 2 performance
    int panelSens = 1, panelPaper = 0, panelGap = 1, panelZoom = 1, panelBleed = 2,
        panelRes = 1;  // 0: 640/800, 1: 960/1200, 2: 1200/1600
    int storeSeason = 0;  // 0=Auto (da data 3DS), 1=Inverno, 2=Primavera, 3=Estate, 4=Autunno
    void load();
    void save() const;
};

class Progress {
public:
    struct Mark {
        int page = 0, pages = 0;
        std::set<int> shifted;  // book view: where page pairs were moved by one
    };
    void load();
    void save();
    const Mark* find(uint64_t key) const;
    void set(uint64_t key, int page, int pages);
    void setShifted(uint64_t key, const std::set<int>& shifted);
    void rekey(uint64_t from, uint64_t to);  // after a rename or shrink

private:
    std::map<uint64_t, Mark> marks_;
    bool changed_ = false;
};
