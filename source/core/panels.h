#pragma once
// Finds the panels of a manga page, so each one can fill the top screen.
#include "scaler.h"

struct Box {
    int x, y, w, h;
};

struct PanelOptions {
    int sens = 1;       // 0: strict (1 px), 1: balanced (0.8%), 2: tolerant (2.2%)
    int paper = 0;      // 0: auto (white + black pass), 1: white, 2: black
    int gap = 1;        // 0: narrow (2 px), 1: normal (3 px), 2: wide (5 px)
    int maxZoom = 1;    // 0: 1.8x, 1: 2.2x, 2: 3.0x, 3: 4.0x, 4: 5.0x
    int bleed = 2;      // 0: off, 1: light (65%), 2: medium (50%), 3: strong (38%)
    bool zoomStops = true;  // true: recompute X/A sub-stops when zoomed in
    int detectKey() const {
        return (sens & 3) | ((paper & 3) << 2) | ((gap & 3) << 4) | ((bleed & 3) << 6);
    }
    int fullKey() const {
        return detectKey() | ((maxZoom & 7) << 8) | ((zoomStops ? 1 : 0) << 11);
    }
};

// Panels in reading order, in pixels of an Upright page. Returns the whole page when unsure.
std::vector<Box> findPanels(const Bitmap& page, bool leftToRight, const PanelOptions& opt = PanelOptions());

// Camera stops: one per panel, or several for panels too large to read at once.
struct Stop {
    Box area;     // page area that the screen shows
    float scale;  // screen pixels per page pixel
};
std::vector<Stop> makeStops(const std::vector<Box>& panels, int pageW, int pageH, bool leftToRight,
                            const PanelOptions& opt = PanelOptions(), float zoom = 1.f);
