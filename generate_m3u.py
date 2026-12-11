#!/usr/bin/env python3
"""
Live Match M3U Playlist Generator (Football + Cricket, Live + Upcoming)
Timezone: Bangladesh Standard Time (Asia/Dhaka, GMT+6)
Output: live_matches.m3u & cleaned generated_logos/ folder
"""

import json
import math
import os
import random
import re
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import pytz
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ==================== CONFIGURATION ====================
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")

GITHUB_RAW_BASE = "https://raw.githubusercontent.com/sani3122/sanify/main"
BRANDING_TEXT = "SANIFY TV"

FOOTBALL_JSON_LOCAL = "liveonsat_schedule_bd.json"
CRICKET_JSON_LOCAL = "cricket_schedule_bd.json"
CHANNELS_TXT_LOCAL = "channels.txt"

FOOTBALL_JSON_URL = f"{GITHUB_RAW_BASE}/liveonsat_schedule_bd.json"
CRICKET_JSON_URL = f"{GITHUB_RAW_BASE}/cricket_schedule_bd.json"
CHANNELS_TXT_URL = "https://raw.githubusercontent.com/sani3122/Why/refs/heads/main/channels.txt"

FOOTBALL_ICON_FOLDERS = [
    "LaLiga",
    "Serie-A",
    "UEFA-Champions-League",
    "PremierLeague",
    "UEFA-Nation-League",
    "FIFA-WC",
    "Ligue 1",
    "Brazilian Série A",
    "Bundesliga",
    "AFC Champions League Elite",
    "English Championship",
    "football"
]
CRICKET_ICON_FOLDER = "Cricket"

LEAGUE_ICON_FOLDERS = [
    "Leagues",
    "leagues",
    "competitions",
    "icons",
]

# Map league names (lowercase) -> list of icon filenames (with or without .png)
LEAGUE_DEFAULT_LOGOS: dict[str, list[str]] = {
    # Example entries — add your leagues here:
    # "fifa intercontinental cup": ["fifa-intercontinental-cup.png", "FIFA Intercontinental Cup.png"],
    # "fa cup": ["fa-cup.png"],
    # "fifa world cup": ["fifa-world-cup.png"],
    "fifa intercontinental cup": ["fifa-intercontinental-cup.png"]
}

# Card canvas & logo styling
CARD_W, CARD_H = 1280, 720
LOGO_MAX_SIZE = (210, 210)
LOGO_STROKE_WIDTH = 6
LOGO_STROKE_COLOR = (255, 255, 255, 240)
LOGO_SHADOW_COLOR = (0, 0, 0, 155)

# Tilted split background & brightness tuning
SPLIT_ANGLE_DEG = -14.0      # Angled transition across the middle
SPLIT_BLEND_WIDTH = 0.28     # Width of smooth blend band across center
BG_BRIGHTNESS_FACTOR = 0.72  # Brighter & richer than 0.44 while keeping contrast
BG_SATURATION_BOOST = 1.35

# Group titles
GROUP_LIVE_FOOTBALL = "FOOTBALL||🔴LIVE NOW"
GROUP_LIVE_CRICKET = "CRICKET||🔴LIVE NOW"
GROUP_UPCOMING_FOOTBALL = "FOOTBALL||🔜UPCOMING EVENT"
GROUP_UPCOMING_CRICKET = "CRICKET||🔜UPCOMING EVENT"

# Upcoming window (in hours) & loop video placeholder
UPCOMING_WINDOW_HOURS = 0.5
UPCOMING_SOON_STREAM_URL = (
    "https://raw.githubusercontent.com/sani3122/zyphovy/refs/heads/main/stream-here/master.m3u8"
)
UPCOMING_LOOP_STREAM = True

M3U_OUTPUT_FILE = "live_matches.m3u"
GENERATED_LOGOS_DIR = "generated_logos"

IMAGE_CACHE: dict[str, Image.Image | None] = {}


# ==================== FONTS ====================
def load_font(size: int, bold: bool = False):
    font_candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in font_candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


FONT_BADGE = load_font(24, bold=True)
FONT_TIME = load_font(22, bold=True)
FONT_SPORT = load_font(22, bold=True)
FONT_VS = load_font(62, bold=True)
FONT_TEAM = load_font(34, bold=True)
FONT_LEAGUE = load_font(40, bold=True)
FONT_BRAND = load_font(18, bold=True)


# ==================== LOADERS ====================
def clean_team_name(name: str) -> str:
    name = (name or "").lower()
    name = re.sub(r"\b(fc|cf|cd|rcd|us|ud|sc|as|vfb|tsv)\b", "", name)
    name = re.sub(r"[^a-z0-9]", "", name)
    return name.strip()


def normalize_channel_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "")).strip().lower()


def generate_9digit_code() -> str:
    return str(random.randint(100_000_000, 999_999_999))


def load_text(local_path: str, url: str) -> str:
    p = Path(local_path)
    if p.exists() and p.stat().st_size > 0:
        return p.read_text(encoding="utf-8")
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()
    return resp.text


def load_json(local_path: str, url: str) -> list:
    p = Path(local_path)
    if p.exists() and p.stat().st_size > 0:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                return data
    except Exception as e:
        print(f"❌ Error fetching JSON schedule ({url}): {e}")
    return []


def parse_stream_spec(raw_spec: str) -> dict:
    """
    Parses a stream target string into {'url': ..., 'key': ...}.
    Supports:
      - https://.../stream.m3u8
      - https://.../manifest.mpd
      - https://.../manifest.mpd|kid_hex:key_hex
    """
    spec = (raw_spec or "").strip()
    license_key = None
    if "|" in spec:
        spec, license_key = spec.split("|", 1)
        spec = spec.strip()
        license_key = license_key.strip() or None
    return {"url": spec, "key": license_key}


def format_stream_lines(stream_spec: dict | str) -> list[str]:
    """Returns Kodi #KODIPROP lines (for MPD/ClearKey) followed by the stream URL."""
    if isinstance(stream_spec, str):
        parsed = parse_stream_spec(stream_spec)
    else:
        parsed = stream_spec

    url = (parsed.get("url") or "").strip()
    key = parsed.get("key")
    clean_path = url.split("?")[0].lower()
    is_mpd = bool(key) or clean_path.endswith(".mpd")

    lines = []
    if is_mpd:
        lines.append("#KODIPROP:inputstream.adaptive.manifest_type=mpd")
    if key:
        lines.append("#KODIPROP:inputstream.adaptive.license_type=clearkey")
        lines.append(f"#KODIPROP:inputstream.adaptive.license_key={key}")
    lines.append(url)
    return lines


def fetch_channel_links() -> dict[str, list[dict]]:
    """Returns {exact_normalized_channel_name: [{'url': ..., 'key': ...}, ...]} preserving order."""
    channel_map: dict[str, list[dict]] = {}
    try:
        text = load_text(CHANNELS_TXT_LOCAL, CHANNELS_TXT_URL)
        for line in text.strip().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "," not in line:
                continue
            ch_name, ch_link = line.split(",", 1)
            ch_key = normalize_channel_key(ch_name)
            parsed = parse_stream_spec(ch_link)
            if ch_key and parsed["url"]:
                bucket = channel_map.setdefault(ch_key, [])
                sig = (parsed["url"], parsed.get("key"))
                if not any((item["url"], item.get("key")) == sig for item in bucket):
                    bucket.append(parsed)
    except Exception as e:
        print(f"❌ Error fetching channels TXT: {e}")
    return channel_map


def match_services_to_streams(services: list, channel_links: dict[str, list[dict]]) -> list[tuple[str, dict]]:
    """Matches scraped service names ONLY when the normalized name matches A-to-Z."""
    matched: list[tuple[str, dict]] = []
    seen_sigs: set[tuple[str, str | None]] = set()

    for service in services or []:
        svc_label = re.sub(r"\s+", " ", str(service or "")).strip()
        svc_key = normalize_channel_key(svc_label)
        if not svc_key:
            continue

        stream_specs = channel_links.get(svc_key)
        if not stream_specs:
            continue

        for spec in stream_specs:
            sig = (spec["url"], spec.get("key"))
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                matched.append((svc_label, spec))

    return matched


# ==================== LOGO & COLOR EXTRACTION ====================
def build_candidate_filenames(team_name: str) -> list[str]:
    raw = re.sub(r"\s+", " ", (team_name or "").strip())
    if not raw:
        return []

    variants = [
        raw,
        raw.title(),
        raw.lower(),
        clean_team_name(raw),
        re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-"),
        re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_"),
        re.sub(r"[^A-Za-z0-9]+", "-", raw).strip("-"),
        re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_"),
    ]

    files = []
    seen = set()
    for v in variants:
        if v and v not in seen:
            seen.add(v)
            files.append(f"{v}.png")
    return files


def fetch_raw_logo_from_folders(team_name: str, folders: list[str]) -> Image.Image | None:
    if not team_name or not folders:
        return None

    folders_tag = "|".join(folders)
    cache_key = f"raw_logo:{folders_tag}:{team_name.strip().lower()}"
    if cache_key in IMAGE_CACHE:
        cached = IMAGE_CACHE[cache_key]
        return cached.copy() if cached else None

    filenames = build_candidate_filenames(team_name)

    for folder in folders:
        for fname in filenames:
            local_icon = Path("icons") / folder / fname
            if local_icon.exists():
                try:
                    img = Image.open(local_icon).convert("RGBA")
                    IMAGE_CACHE[cache_key] = img
                    return img.copy()
                except Exception:
                    pass

            url = f"{GITHUB_RAW_BASE}/icons/{folder}/{fname}"
            try:
                res = requests.get(url, timeout=6)
                if res.status_code == 200:
                    img = Image.open(BytesIO(res.content)).convert("RGBA")
                    IMAGE_CACHE[cache_key] = img
                    return img.copy()
            except Exception:
                continue

    IMAGE_CACHE[cache_key] = None
    return None


def extract_vibrant_bg_rgb(
    logo: Image.Image | None,
    fallback_rgb: tuple[int, int, int],
    brightness: float = BG_BRIGHTNESS_FACTOR,
    sat_boost: float = BG_SATURATION_BOOST,
) -> tuple[int, int, int]:
    """Extracts a vivid color from a logo and tunes brightness/saturation for pop."""
    if logo is None:
        r, g, b = fallback_rgb
    else:
        small = logo.copy().resize((64, 64), Image.Resampling.BILINEAR)
        px = small.getdata()

        best_score = -1.0
        best_rgb = None
        fallback_pool = []

        for r, g, b, a in px:
            if a < 140:
                continue
            fallback_pool.append((r, g, b))
            mx = max(r, g, b)
            mn = min(r, g, b)
            sat = (mx - mn) / max(1, mx)
            if mx < 40 or (sat < 0.25 and mx > 205):
                continue
            score = sat * 1.6 + (mx / 255.0) * 0.5
            if score > best_score:
                best_score = score
                best_rgb = (r, g, b)

        if best_rgb is not None:
            r, g, b = best_rgb
        elif fallback_pool:
            r = sum(c[0] for c in fallback_pool) / len(fallback_pool)
            g = sum(c[1] for c in fallback_pool) / len(fallback_pool)
            b = sum(c[2] for c in fallback_pool) / len(fallback_pool)
        else:
            r, g, b = fallback_rgb

    avg = (r + g + b) / 3.0
    r = max(0.0, min(255.0, avg + (r - avg) * sat_boost))
    g = max(0.0, min(255.0, avg + (g - avg) * sat_boost))
    b = max(0.0, min(255.0, avg + (b - avg) * sat_boost))

    # Ensure vibrant channel stays lively even when darkened slightly
    peak = max(r, g, b)
    if peak < 150 and peak > 0:
        scale = 150.0 / peak
        r = min(255.0, r * scale)
        g = min(255.0, g * scale)
        b = min(255.0, b * scale)

    return (
        max(14, min(255, int(r * brightness))),
        max(14, min(255, int(g * brightness))),
        max(14, min(255, int(b * brightness))),
    )


def build_angled_split_background(
    left_rgb: tuple[int, int, int],
    right_rgb: tuple[int, int, int],
    angle_deg: float = SPLIT_ANGLE_DEG,
    blend_width: float = SPLIT_BLEND_WIDTH,
) -> Image.Image:
    """Creates a tilted/angled dual-color gradient with soft center & edge shading."""
    canvas = Image.new("RGBA", (CARD_W, CARD_H), (16, 18, 28, 255))
    grad = Image.new("RGBA", (CARD_W, CARD_H))
    px = grad.load()

    r1, g1, b1 = left_rgb
    r2, g2, b2 = right_rgb

    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    cx = CARD_W * 0.5
    cy = CARD_H * 0.5
    half_band = (CARD_W * blend_width) * 0.5

    for y in range(CARD_H):
        dy = y - cy
        ny = abs((y / max(1, CARD_H - 1)) - 0.5) * 2.0
        for x in range(CARD_W):
            dx = x - cx
            # Rotated horizontal offset from center
            rot_x = dx * cos_a - dy * sin_a

            if rot_x <= -half_band:
                t = 0.0
            elif rot_x >= half_band:
                t = 1.0
            else:
                u = (rot_x + half_band) / max(1.0, half_band * 2.0)
                t = u * u * (3.0 - 2.0 * u)

            base_r = r1 + (r2 - r1) * t
            base_g = g1 + (g2 - g1) * t
            base_b = b1 + (b2 - b1) * t

            # Gentle top/bottom vignette so text & logos stay crisp without crushing color
            nx = abs((x / max(1, CARD_W - 1)) - 0.5) * 2.0
            shade = 1.0 - 0.18 * ((nx * 0.35 + ny * 0.75) ** 1.6)

            px[x, y] = (
                max(0, min(255, int(base_r * shade))),
                max(0, min(255, int(base_g * shade))),
                max(0, min(255, int(base_b * shade))),
                255,
            )

    canvas.alpha_composite(grad)
    return canvas


def apply_logo_stroke(
    logo: Image.Image,
    max_size: tuple[int, int] = LOGO_MAX_SIZE,
    stroke_width: int = LOGO_STROKE_WIDTH,
    stroke_color: tuple[int, int, int, int] = LOGO_STROKE_COLOR,
    shadow_color: tuple[int, int, int, int] = LOGO_SHADOW_COLOR,
) -> Image.Image:
    """Resizes logo cleanly and adds an outer stroke + soft drop shadow."""
    img = logo.copy()
    img.thumbnail(max_size, Image.Resampling.LANCZOS)

    pad = stroke_width + 10
    canvas_w = img.width + pad * 2
    canvas_h = img.height + pad * 2
    result = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

    alpha = img.split()[3]

    shadow_mask = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", img.size, shadow_color)
    shadow_mask.paste(shadow_layer, (pad, pad + 5), alpha)
    shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(radius=5))
    result.alpha_composite(shadow_mask)

    stroke_mask = Image.new("L", (canvas_w, canvas_h), 0)
    stroke_mask.paste(alpha, (pad, pad))
    if stroke_width > 0:
        stroke_mask = stroke_mask.filter(ImageFilter.MaxFilter(stroke_width * 2 + 1))

    stroke_layer = Image.new("RGBA", (canvas_w, canvas_h), stroke_color)
    result.paste(stroke_layer, (0, 0), stroke_mask)

    result.paste(img, (pad, pad), img)
    return result


def get_raw_and_styled_logo(team_name: str, sport: str) -> tuple[Image.Image | None, Image.Image | None]:
    if not team_name:
        return None, None
    folders = [CRICKET_ICON_FOLDER] if sport == "cricket" else FOOTBALL_ICON_FOLDERS
    raw = fetch_raw_logo_from_folders(team_name, folders)
    if raw is None:
        return None, None
    return raw, apply_logo_stroke(raw)


def fetch_league_default_logo(league_name: str, sport: str) -> tuple[Image.Image | None, Image.Image | None]:
    """
    If league_name has a configured default logo, returns (raw_logo, styled_logo)
    to be used for BOTH sides of the match card without searching team logos.
    """
    league_key = re.sub(r"\s+", " ", (league_name or "").strip()).lower()
    if not league_key or league_key not in LEAGUE_DEFAULT_LOGOS:
        return None, None

    cache_key = f"league_default:{sport}:{league_key}"
    if cache_key in IMAGE_CACHE:
        cached = IMAGE_CACHE[cache_key]
        if cached is None:
            return None, None
        return cached.copy(), apply_logo_stroke(cached)

    configured_names = LEAGUE_DEFAULT_LOGOS[league_key]
    candidate_files: list[str] = []
    seen = set()
    for entry in configured_names:
        entry_clean = (entry or "").strip()
        if not entry_clean:
            continue
        variants = [
            entry_clean,
            entry_clean if entry_clean.lower().endswith(".png") else f"{entry_clean}.png",
            f"{re.sub(r'[^a-z0-9]+', '-', entry_clean.lower()).strip('-')}.png",
            f"{re.sub(r'[^a-z0-9]+', '_', entry_clean.lower()).strip('_')}.png",
        ]
        for v in variants:
            if v and v not in seen:
                seen.add(v)
                candidate_files.append(v)

    search_folders = LEAGUE_ICON_FOLDERS + (
        [CRICKET_ICON_FOLDER] if sport == "cricket" else FOOTBALL_ICON_FOLDERS
    )

    for folder in search_folders:
        for fname in candidate_files:
            local_icon = Path("icons") / folder / fname
            if local_icon.exists():
                try:
                    img = Image.open(local_icon).convert("RGBA")
                    IMAGE_CACHE[cache_key] = img
                    return img.copy(), apply_logo_stroke(img)
                except Exception:
                    pass

            url = f"{GITHUB_RAW_BASE}/icons/{folder}/{fname}"
            try:
                res = requests.get(url, timeout=6)
                if res.status_code == 200:
                    img = Image.open(BytesIO(res.content)).convert("RGBA")
                    IMAGE_CACHE[cache_key] = img
                    return img.copy(), apply_logo_stroke(img)
            except Exception:
                continue

    IMAGE_CACHE[cache_key] = None
    return None, None


# ==================== POSTER RENDERER ====================
def draw_centered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    cx: int,
    y: int,
    font,
    fill,
    shadow_fill=(0, 0, 0, 140),
    shadow_offset=(0, 3),
):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    x = cx - tw // 2
    if shadow_fill:
        draw.text((x + shadow_offset[0], y + shadow_offset[1]), text, font=font, fill=shadow_fill)
    draw.text((x, y), text, font=font, fill=fill)


def create_match_poster(
    home_team: str,
    away_team: str,
    league: str,
    sport: str,
    status: str,
    start_dt: datetime,
    poster_key: str,
) -> tuple[str, str]:
    league_raw, league_styled = fetch_league_default_logo(league, sport)
    if league_raw is not None and league_styled is not None:
        raw_home = raw_away = league_raw
        home_logo = away_logo = league_styled
    else:
        raw_home, home_logo = get_raw_and_styled_logo(home_team, sport)
        raw_away, away_logo = get_raw_and_styled_logo(away_team, sport) if away_team else (None, None)

    if sport == "cricket":
        left_fallback = (26, 155, 78)
        right_fallback = (210, 34, 52)
    else:
        left_fallback = (34, 98, 205)
        right_fallback = (210, 38, 56)

    left_rgb = extract_vibrant_bg_rgb(raw_home, left_fallback)
    if away_team:
        right_rgb = extract_vibrant_bg_rgb(raw_away, right_fallback)
    else:
        right_rgb = extract_vibrant_bg_rgb(raw_home, right_fallback)

    card = build_angled_split_background(left_rgb, right_rgb)
    draw = ImageDraw.Draw(card)

    is_live = status == "LIVE"
    badge_text = "● LIVE" if is_live else "● UPCOMING"
    badge_bg = (165, 24, 38, 240) if is_live else (155, 115, 18, 240)
    badge_fg = (255, 120, 135, 255) if is_live else (255, 228, 95, 255)

    draw.rounded_rectangle([40, 32, 225, 78], radius=22, fill=badge_bg)
    draw.text((60, 41), badge_text, font=FONT_BADGE, fill=badge_fg)

    time_label = start_dt.strftime("%b %d, %Y %I:%M %p BST").upper()
    t_bbox = draw.textbbox((0, 0), time_label, font=FONT_TIME)
    t_w = t_bbox[2] - t_bbox[0]
    draw.text((CARD_W - 40 - t_w + 1, 43), time_label, font=FONT_TIME, fill=(0, 0, 0, 140))
    draw.text((CARD_W - 40 - t_w, 42), time_label, font=FONT_TIME, fill=(248, 250, 255, 245))

    draw_centered_text(draw, sport.upper(), CARD_W // 2, 120, FONT_SPORT, (245, 248, 255, 235))

    if away_team:
        left_cx = int(CARD_W * 0.23)
        right_cx = int(CARD_W * 0.77)
        slot_top = 205
        slot_h = 235

        if home_logo:
            card.paste(
                home_logo,
                (left_cx - home_logo.width // 2, slot_top + (slot_h - home_logo.height) // 2),
                home_logo,
            )
        else:
            draw.ellipse(
                [left_cx - 80, slot_top + 35, left_cx + 80, slot_top + 195],
                fill=(255, 255, 255, 40),
                outline=LOGO_STROKE_COLOR,
                width=4,
            )
            abbr = "".join(w[0] for w in home_team.split()[:2]).upper() or "H"
            draw_centered_text(draw, abbr, left_cx, slot_top + 94, FONT_LEAGUE, (255, 255, 255, 255))

        if away_logo:
            card.paste(
                away_logo,
                (right_cx - away_logo.width // 2, slot_top + (slot_h - away_logo.height) // 2),
                away_logo,
            )
        else:
            draw.ellipse(
                [right_cx - 80, slot_top + 35, right_cx + 80, slot_top + 195],
                fill=(255, 255, 255, 40),
                outline=LOGO_STROKE_COLOR,
                width=4,
            )
            abbr = "".join(w[0] for w in away_team.split()[:2]).upper() or "A"
            draw_centered_text(draw, abbr, right_cx, slot_top + 94, FONT_LEAGUE, (255, 255, 255, 255))

        draw_centered_text(draw, "VS", CARD_W // 2, slot_top + 82, FONT_VS, (255, 255, 255, 255))

        draw_centered_text(draw, home_team.upper()[:22], left_cx, 495, FONT_TEAM, (255, 255, 255, 255))
        draw_centered_text(draw, away_team.upper()[:22], right_cx, 495, FONT_TEAM, (255, 255, 255, 255))
    else:
        center_logo = home_logo
        if center_logo:
            card.paste(
                center_logo,
                (CARD_W // 2 - center_logo.width // 2, 200),
                center_logo,
            )
        title_text = (home_team or league).upper()[:30]
        draw_centered_text(draw, title_text, CARD_W // 2, 485, FONT_LEAGUE, (255, 255, 255, 255))

    draw_centered_text(draw, BRANDING_TEXT.upper(), CARD_W // 2, CARD_H - 42, FONT_BRAND, (240, 245, 255, 200))

    os.makedirs(GENERATED_LOGOS_DIR, exist_ok=True)
    rand_code = generate_9digit_code()
    out_filename = f"{poster_key}_{rand_code}.png"
    out_path = os.path.join(GENERATED_LOGOS_DIR, out_filename)
    card.convert("RGB").save(out_path, format="PNG", optimize=True)

    return out_filename, f"{GITHUB_RAW_BASE}/{GENERATED_LOGOS_DIR}/{out_filename}"


# ==================== SCHEDULE & M3U ====================
def parse_window_bd(date_str: str, start_time_str: str, end_time_str: str):
    try:
        start_dt = BANGLADESH_TZ.localize(
            datetime.strptime(f"{date_str} {start_time_str}", "%Y-%m-%d %H:%M")
        )
        if end_time_str:
            end_dt = BANGLADESH_TZ.localize(
                datetime.strptime(f"{date_str} {end_time_str}", "%Y-%m-%d %H:%M")
            )
            if end_dt <= start_dt:
                end_dt += timedelta(days=1)
        else:
            end_dt = start_dt + timedelta(hours=3)
        return start_dt, end_dt
    except Exception:
        return None, None


def split_teams(matchup: str):
    if re.search(r"\s+vs\s+", matchup or "", flags=re.IGNORECASE):
        parts = re.split(r"\s+vs\s+", matchup, maxsplit=1, flags=re.IGNORECASE)
        return parts[0].strip(), parts[1].strip()
    return (matchup or "Match").strip(), ""


def process_sport_schedule(
    schedule: list,
    sport: str,
    channel_links: dict[str, list[dict]],
    now_bd: datetime,
    active_poster_files: set,
) -> tuple[list[str], int]:
    entries = []
    matched_count = 0
    upcoming_cutoff = now_bd + timedelta(hours=UPCOMING_WINDOW_HOURS)

    for item in schedule:
        start_dt, end_dt = parse_window_bd(
            item.get("Date", ""),
            item.get("Start_Time", ""),
            item.get("End_Time", ""),
        )
        if not start_dt or not end_dt:
            continue

        matchup = (item.get("Matchup") or "Live Match").strip()
        league = (item.get("League") or sport.title()).strip()
        services = item.get("Services") or []
        start_hm = start_dt.strftime("%H:%M")

        available_streams = match_services_to_streams(services, channel_links)
        if not available_streams:
            continue

        home_team, away_team = split_teams(matchup)
        base_slug = re.sub(r"[^a-z0-9]+", "_", f"{sport}_{matchup}".lower()).strip("_")

        if start_dt <= now_bd <= end_dt:
            matched_count += 1
            poster_key = f"{base_slug}_live"
            out_filename, logo_url = create_match_poster(
                home_team, away_team, league, sport, "LIVE", start_dt, poster_key
            )
            active_poster_files.add(out_filename)
            group_title = GROUP_LIVE_CRICKET if sport == "cricket" else GROUP_LIVE_FOOTBALL

            total_streams = len(available_streams)
            for idx, (_stream_name, stream_spec) in enumerate(available_streams, 1):
                display_name = f"{matchup} - Stream {idx}" if total_streams > 1 else matchup
                lines = [
                    f'#EXTINF:-1 tvg-name="{display_name}" tvg-logo="{logo_url}" '
                    f'group-title="{group_title}", {display_name}'
                ]
                lines.extend(format_stream_lines(stream_spec))
                entries.append("\n".join(lines))

        elif now_bd < start_dt <= upcoming_cutoff:
            matched_count += 1
            poster_key = f"{base_slug}_upcoming"
            out_filename, logo_url = create_match_poster(
                home_team, away_team, league, sport, "UPCOMING", start_dt, poster_key
            )
            active_poster_files.add(out_filename)
            group_title = (
                GROUP_UPCOMING_CRICKET if sport == "cricket" else GROUP_UPCOMING_FOOTBALL
            )

            display_name = f"{matchup} ({league}) - Starts {start_hm} BST"
            lines = [
                f'#EXTINF:-1 tvg-name="{display_name}" tvg-logo="{logo_url}" '
                f'group-title="{group_title}", {display_name}'
            ]
            if UPCOMING_LOOP_STREAM:
                lines.append("#EXTVLCOPT:input-repeat=-1")
            lines.extend(format_stream_lines(UPCOMING_SOON_STREAM_URL))
            entries.append("\n".join(lines))

    return entries, matched_count


def generate_m3u():
    print("🚀 Starting M3U Playlist & Broadcast Card Poster Generator...")
    now_bd = datetime.now(BANGLADESH_TZ)

    channel_links = fetch_channel_links()
    football_schedule = load_json(FOOTBALL_JSON_LOCAL, FOOTBALL_JSON_URL)
    cricket_schedule = load_json(CRICKET_JSON_LOCAL, CRICKET_JSON_URL)

    m3u_entries = ["#EXTM3U"]
    active_poster_files = set()

    fb_entries, fb_count = process_sport_schedule(
        football_schedule, "football", channel_links, now_bd, active_poster_files
    )
    cr_entries, cr_count = process_sport_schedule(
        cricket_schedule, "cricket", channel_links, now_bd, active_poster_files
    )

    m3u_entries.extend(fb_entries)
    m3u_entries.extend(cr_entries)
    total_matches = fb_count + cr_count

    if os.path.exists(GENERATED_LOGOS_DIR):
        for file in os.listdir(GENERATED_LOGOS_DIR):
            if file.endswith(".png") and file not in active_poster_files:
                file_path = os.path.join(GENERATED_LOGOS_DIR, file)
                try:
                    os.remove(file_path)
                    print(f"🗑️ Deleted expired poster: {file}")
                except Exception as e:
                    print(f"⚠️ Failed to delete {file}: {e}")

    with open(M3U_OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_entries) + "\n")

    print(
        f"✅ M3U Playlist generated with {total_matches} active/upcoming matches "
        f"(Football: {fb_count}, Cricket: {cr_count})!"
    )


if __name__ == "__main__":
    generate_m3u()
