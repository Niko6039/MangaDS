# -*- coding: utf-8 -*-
"""Elaborazione immagini 3DS (JPEG baseline, taglio strisce webtoon) e metadati ComicInfo.xml v2.0."""

from __future__ import annotations

import html as html_lib
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from store_common import MangaEntry, VolumeEntry, natural_key

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

COVER_W, COVER_H = 168, 240
THUMB_W, THUMB_H = 56, 80
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
COVER_NAMES = ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp", "folder.jpg", "folder.png")
_MAX_3DS_SIDE = 16383
_SAFE_STRIP_HARD_MAX_H = 12000
_SAFE_STRIP_TARGET_MAX_H = 6400


def resize_cover_jpeg(
    raw: bytes,
    w: int = COVER_W,
    h: int = COVER_H,
    fast_mode: bool = False,
) -> Optional[bytes]:
    if not raw:
        return None
    if not HAS_PIL:
        return raw if raw.startswith(b"\xff\xd8") else None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            sw, sh = im.size
            if sw <= 0 or sh <= 0:
                return None
            scale = max(w / sw, h / sh)
            nw, nh = max(w, int(round(sw * scale))), max(h, int(round(sh * scale)))
            resample = Image.Resampling.BILINEAR if fast_mode else Image.Resampling.LANCZOS
            im = im.resize((nw, nh), resample)
            left = max(0, (nw - w) // 2)
            im = im.crop((left, 0, left + w, h))
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=60, optimize=(not fast_mode), progressive=False)
            return out.getvalue()
    except Exception:
        return None


def _sniff_img_ext(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG"):
        return ".png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


def _flatten_image_for_jpeg(im: "Image.Image") -> "Image.Image":
    """Converte trasparenze/palette su fondo bianco e normalizza modi 16-bit."""
    if im.mode == "P":
        im = im.convert("RGBA" if "transparency" in im.info else "RGB")
    elif im.mode == "RGB" and "transparency" in im.info:
        im = im.convert("RGBA")
    if im.mode in ("RGBA", "LA", "PA"):
        rgba = im.convert("RGBA")
        alpha = rgba.getchannel("A")
        lo, _hi = alpha.getextrema()
        if lo == 255:
            return rgba.convert("RGB")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=alpha)
        return bg
    if im.mode.startswith("I") or im.mode == "F":
        return im.convert("L")
    if im.mode not in ("RGB", "L"):
        return im.convert("RGB")
    return im


def _find_gutter_cut_y(gray: "Image.Image", target_y: int, min_y: int, max_y: int) -> int:
    """Cerca una riga uniforme vicino a target_y per non tagliare vignette o balloon."""
    lo = max(min_y, target_y - 140)
    hi = min(max_y, target_y + 140)
    if lo >= hi:
        return max(min_y, min(max_y, target_y))
    band = gray.crop((0, lo, gray.width, hi + 1))
    sw = min(160, band.width)
    if sw < band.width:
        band = band.resize((sw, band.height), Image.Resampling.BILINEAR)
    px = band.tobytes()
    best_y = target_y
    best_score = float("inf")
    for idx in range(band.height):
        row = px[idx * sw : (idx + 1) * sw]
        if not row:
            continue
        mean = sum(row) / sw
        var = sum(abs(v - mean) for v in row) / sw
        dist_pen = abs((lo + idx) - target_y) * 0.015
        score = var + dist_pen
        if score < best_score:
            best_score = score
            best_y = lo + idx
    return best_y


def prepare_page_images(
    raw: bytes,
    max_width: int = 1200,
    quality: int = 85,
    max_strip_height: int = _SAFE_STRIP_TARGET_MAX_H,
    fast_mode: bool = False,
) -> List[Tuple[str, bytes, int, int]]:
    """Ottimizza una pagina per 3DS (JPEG baseline, alfa su bianco, taglio strisce webtoon ultra-lunghe)."""
    if not HAS_PIL:
        return [(_sniff_img_ext(raw), raw, 0, 0)]
    try:
        with Image.open(io.BytesIO(raw)) as im:
            exif_ori = 1
            try:
                exif_ori = int(im.getexif().get(274, 1) or 1)
            except Exception:
                exif_ori = 1
            w, h = im.size
            limit = max_width * 2 if w > h else max_width
            min_tall_slice = max(3200, int(w * 2.7))
            need_slice = h > _SAFE_STRIP_HARD_MAX_H or (
                max_strip_height > 0 and h > max(max_strip_height, min_tall_slice * 2)
            )
            if (
                im.format == "JPEG"
                and not im.info.get("progressive")
                and im.mode in ("RGB", "L")
                and exif_ori == 1
                and (max_width <= 0 or w <= limit)
                and not need_slice
            ):
                return [(".jpg", raw, w, h)]

            if exif_ori != 1:
                im = ImageOps.exif_transpose(im)
            elif im.format == "JPEG" and max_width > 0 and w > limit * 2:
                try:
                    im.draft("RGB", (limit, max(1, int(round(h * limit / w)))))
                except Exception:
                    pass
            w, h = im.size
            limit = max_width * 2 if w > h else max_width
            if im.mode in ("P", "PA") or im.mode.startswith("I") or im.mode == "F":
                im = _flatten_image_for_jpeg(im)
            if w > limit and max_width > 0:
                nh = max(1, int(round(h * limit / w)))
                resample = Image.Resampling.BILINEAR if fast_mode else Image.Resampling.LANCZOS
                im = im.resize((limit, nh), resample)
                w, h = im.size
            im = _flatten_image_for_jpeg(im)

            min_tall_slice = max(3200, int(w * 2.7))
            need_slice = h > _SAFE_STRIP_HARD_MAX_H or (
                max_strip_height > 0 and h > max(max_strip_height, min_tall_slice * 2)
            )
            opt_flag = not fast_mode
            if not need_slice:
                out = io.BytesIO()
                im.save(out, format="JPEG", quality=quality, optimize=opt_flag, progressive=False)
                return [(".jpg", out.getvalue(), w, h)]

            target_slice = min(_SAFE_STRIP_HARD_MAX_H, max(min_tall_slice, min(max_strip_height, 5600)))
            n_slices = max(2, (h + target_slice - 1) // target_slice)
            gray = im.convert("L")
            cuts = [0]
            for s in range(1, n_slices):
                ideal = int(round(h * s / n_slices))
                min_y = cuts[-1] + max(400, min_tall_slice // 2)
                max_y = h - max(400, (n_slices - s) * (min_tall_slice // 2))
                if min_y >= max_y:
                    cuts.append(ideal)
                else:
                    cuts.append(_find_gutter_cut_y(gray, ideal, min_y, max_y))
            cuts.append(h)

            slices: List[Tuple[str, bytes, int, int]] = []
            for y0, y1 in zip(cuts[:-1], cuts[1:]):
                if y1 <= y0:
                    continue
                tile = im.crop((0, y0, w, y1))
                out = io.BytesIO()
                tile.save(out, format="JPEG", quality=quality, optimize=opt_flag, progressive=False)
                slices.append((".jpg", out.getvalue(), w, y1 - y0))
            if slices:
                return slices
    except Exception:
        pass
    return [(_sniff_img_ext(raw), raw, 0, 0)]


def optimize_page_jpeg(raw: bytes, max_width: int = 1200, quality: int = 85) -> Tuple[str, bytes]:
    ext, data, _, _ = prepare_page_images(raw, max_width=max_width, quality=quality, max_strip_height=0)[0]
    return ext, data


def detect_reading_profile(
    meta: Optional[MangaEntry],
    page_dims: List[Tuple[int, int]],
) -> Dict[str, Any]:
    """Determina direzione di lettura e profilo Webtoon/Manga secondo ComicInfo.xml v2.0 + MangaDS."""
    valid_dims = [(w, h) for (w, h) in page_dims if w > 0 and h > 0]
    tall_pages = sum(1 for (w, h) in valid_dims if h * 2 > w * 5)
    geometry_webtoon = bool(valid_dims) and (
        tall_pages >= max(1, int(len(valid_dims) * 0.4 + 0.5))
    )

    tokens: List[str] = []
    orig_lang = ""
    explicit_dir = ""
    if meta:
        orig_lang = (meta.original_lang or "").strip().lower()
        explicit_dir = (meta.reading_direction or "").strip()
        tokens.extend(meta.format_tags or [])
        tokens.extend(meta.tags or [])
        if meta.genres:
            tokens.extend(p.strip() for p in meta.genres.split(",") if p.strip())
    joined = " | ".join(t.lower() for t in tokens)

    meta_webtoon = any(k in joined for k in ("long strip", "webtoon", "web comic", "vertical scroll"))
    is_manhwa = orig_lang == "ko" or "manhwa" in joined
    is_manhua = orig_lang in ("zh", "zh-hk", "zh-ro") or "manhua" in joined
    is_western = (
        any(k in joined for k in ("western", "bande dessinee", "comics", "fumetto"))
        or (orig_lang in ("en", "fr", "it", "es", "de", "pt") and "manga" not in joined and not meta_webtoon)
    )
    is_webtoon = geometry_webtoon or meta_webtoon

    if explicit_dir in ("YesAndRightToLeft", "Yes", "No", "Unknown"):
        manga_tag = explicit_dir
    elif is_western and not is_webtoon:
        manga_tag = "No"
    elif is_webtoon or is_manhwa or is_manhua:
        manga_tag = "Yes"
    else:
        manga_tag = "YesAndRightToLeft"

    if is_webtoon:
        fmt_tag = "Webtoon"
    elif "oneshot" in joined or "one-shot" in joined:
        fmt_tag = "Oneshot"
    elif "doujinshi" in joined:
        fmt_tag = "Doujinshi"
    elif "4-koma" in joined:
        fmt_tag = "4-Koma"
    elif is_manhwa:
        fmt_tag = "Manhwa"
    elif is_manhua:
        fmt_tag = "Manhua"
    elif manga_tag == "YesAndRightToLeft":
        fmt_tag = "Manga"
    else:
        fmt_tag = ""

    is_color = is_webtoon or any(
        k in joined for k in ("full color", "full-color", "fullcolour", "colored", "artistcg")
    )
    bw_tag = "No" if is_color else ""

    return {
        "is_webtoon": is_webtoon,
        "manga": manga_tag,
        "format": fmt_tag,
        "black_and_white": bw_tag,
        "tall_pages": tall_pages,
        "total_measured": len(valid_dims),
    }


def build_comic_info_xml(
    meta: Optional[MangaEntry],
    vol: VolumeEntry,
    page_records: List[Dict[str, Any]],
    has_cover: bool = False,
) -> bytes:
    """Genera ComicInfo.xml v2.0 completo compatibile con MangaDS, Komga, Kavita e Mihon."""
    def xe(s: str) -> str:
        return html_lib.escape(str(s or ""), quote=False)

    def xa(s: Any) -> str:
        return html_lib.escape(str(s or ""), quote=True)

    content_dims = [
        (int(p.get("w") or 0), int(p.get("h") or 0))
        for p in page_records
        if not p.get("is_cover")
    ]
    profile = detect_reading_profile(meta, content_dims)

    series = meta.title if meta else vol.folder
    genres_list: List[str] = []
    if meta and meta.genres:
        genres_list = [g.strip() for g in meta.genres.split(",") if g.strip()]
    tags_list: List[str] = []
    seen_tags = set()
    for t in ((meta.format_tags if meta else []) + (meta.tags if meta else [])):
        ts = str(t or "").strip()
        if ts and ts.lower() not in seen_tags:
            seen_tags.add(ts.lower())
            tags_list.append(ts)
    if profile["is_webtoon"] and "webtoon" not in seen_tags:
        tags_list.insert(0, "Webtoon")
        seen_tags.add("webtoon")

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
        f"  <Title>{xe(vol.label)}</Title>",
        f"  <Series>{xe(series)}</Series>",
    ]
    if vol.chapter_num:
        lines.append(f"  <Number>{xe(vol.chapter_num)}</Number>")
    if vol.volume_num:
        lines.append(f"  <Volume>{xe(vol.volume_num)}</Volume>")
    if meta and meta.desc:
        lines.append(f"  <Summary>{xe(meta.desc)}</Summary>")
    notes_parts = [f"Prepared by MangaDS Store ({meta.source if meta else vol.source})"]
    if profile["is_webtoon"]:
        notes_parts.append("Layout: Webtoon/Scroll")
    lines.append(f"  <Notes>{xe(' | '.join(notes_parts))}</Notes>")
    if meta and meta.year and re.match(r"^\d{4}$", str(meta.year).strip()):
        lines.append(f"  <Year>{xe(str(meta.year).strip())}</Year>")
    if meta and meta.writer:
        lines.append(f"  <Writer>{xe(meta.writer)}</Writer>")
    if meta and meta.artist:
        lines.append(f"  <Penciller>{xe(meta.artist)}</Penciller>")
    if meta and meta.publisher:
        lines.append(f"  <Publisher>{xe(meta.publisher)}</Publisher>")
    if genres_list:
        lines.append(f"  <Genre>{xe(', '.join(genres_list))}</Genre>")
    if tags_list:
        lines.append(f"  <Tags>{xe(', '.join(tags_list))}</Tags>")
    if meta and meta.remote_url:
        lines.append(f"  <Web>{xe(meta.remote_url)}</Web>")
    lines.append(f"  <PageCount>{len(page_records)}</PageCount>")
    lang_iso = (meta.lang if meta and meta.lang else "").strip().lower()
    if lang_iso:
        lines.append(f"  <LanguageISO>{xe(lang_iso)}</LanguageISO>")
    if profile["format"]:
        lines.append(f"  <Format>{xe(profile['format'])}</Format>")
    if profile["black_and_white"]:
        lines.append(f"  <BlackAndWhite>{xe(profile['black_and_white'])}</BlackAndWhite>")
    lines.append(f"  <Manga>{xe(profile['manga'])}</Manga>")
    if meta and meta.age_rating:
        lines.append(f"  <AgeRating>{xe(meta.age_rating)}</AgeRating>")
    if meta and meta.status:
        lines.append(f"  <Status>{xe(meta.status)}</Status>")
    if meta and meta.rating:
        try:
            rval = float(str(meta.rating).strip())
            if rval > 0:
                lines.append(f"  <CommunityRating>{rval:.2f}</CommunityRating>")
        except ValueError:
            pass
    if page_records:
        lines.append("  <Pages>")
        for idx, rec in enumerate(page_records):
            attrs = [f'Image="{idx}"']
            if rec.get("is_cover") or (idx == 0 and has_cover):
                attrs.append('Type="FrontCover"')
            pw = int(rec.get("w") or 0)
            ph = int(rec.get("h") or 0)
            psz = int(rec.get("size") or 0)
            if psz > 0:
                attrs.append(f'ImageSize="{xa(psz)}"')
            if pw > 0 and ph > 0:
                attrs.append(f'ImageWidth="{xa(pw)}"')
                attrs.append(f'ImageHeight="{xa(ph)}"')
                if not rec.get("is_cover") and pw > ph:
                    attrs.append('DoublePage="true"')
            lines.append(f"    <Page {' '.join(attrs)} />")
        lines.append("  </Pages>")
    lines.append("</ComicInfo>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_comic_info(cbz_path: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {"pages": 0}
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            names = zf.namelist()
            imgs = [n for n in names if not n.endswith("/") and n.lower().endswith(IMG_EXTS)]
            out["pages"] = len(imgs)
            ci_name = next((n for n in names if os.path.basename(n).lower() == "comicinfo.xml"), None)
            if ci_name:
                root = ET.fromstring(zf.read(ci_name))

                def tag(name: str) -> str:
                    el = root.find(name)
                    return el.text.strip() if el is not None and el.text else ""

                out["series"] = tag("Series")
                out["title"] = tag("Title")
                out["genres"] = tag("Genre")
                out["tags"] = tag("Tags")
                out["desc"] = tag("Summary")
                out["lang"] = tag("LanguageISO").upper()
                out["status"] = tag("Status")
                out["writer"] = tag("Writer")
                out["artist"] = tag("Penciller")
                out["publisher"] = tag("Publisher")
                out["year"] = tag("Year")
                out["web"] = tag("Web")
                out["manga"] = tag("Manga")
                out["format"] = tag("Format")
                out["age_rating"] = tag("AgeRating")
                out["rating"] = tag("CommunityRating") or tag("Rating")
    except Exception:
        pass
    return out


def extract_first_image(cbz_path: Path) -> Optional[bytes]:
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            imgs = sorted(
                (n for n in zf.namelist() if not n.endswith("/") and n.lower().endswith(IMG_EXTS)),
                key=natural_key,
            )
            if imgs:
                return zf.read(imgs[0])
    except Exception:
        pass
    return None
