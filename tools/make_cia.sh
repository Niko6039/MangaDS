#!/bin/bash
# Packs the finished build into an installable release/MangaDS.cia. Runs inside the build container.
set -e
mkdir -p release
bannertool makebanner -i assets/banner.png -a assets/banner.wav -o build/banner.bnr
makerom -f cia -o release/MangaDS.cia -elf release/MangaDS.elf -rsf tools/app.rsf -icon release/MangaDS.smdh \
    -banner build/banner.bnr -target t -exefslogo
