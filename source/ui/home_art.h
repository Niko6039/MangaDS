#pragma once
// Embedded compressed 168x240 center-cropped JPEGs (42 KB total) with seasonal selection & decor.
#include "canvas.h"
#include <cstdint>
#include <vector>

// season: 0 = Inverno, 1 = Primavera, 2 = Estate, 3 = Autunno
// setting: 0 = Auto (from 3DS RTC), 1..4 = manual override
int activeSeason(int setting);
const char* seasonName(int season);
Color seasonAccent(int season);
const std::vector<uint16_t>& seasonArt565(int season);
void drawSeasonDecor(Canvas& top, int season, int x0, int x1);

// idx: 0 = Inverno (Christmas), 1 = Estate (Beach), 2 = Autunno (Maple), 3 = Primavera (AW), 4 = nHentai, 5 = Libreria
const std::vector<uint16_t>& homeArt565(int idx);
const std::vector<uint16_t>& nhentaiArt565();
const std::vector<uint16_t>& libraryArt565();
