#!/usr/bin/env python3
"""
Live Match M3U Playlist Generator (Football + Cricket, Live + Upcoming)
Timezone: Bangladesh Standard Time (Asia/Dhaka, GMT+6)
Output: live_matches.m3u & cleaned generated_logos/ folder
"""

import json
import os
import re
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import pytz
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ==================== CONFIGURATION ====================
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")

GITHUB_RAW_BASE = "https://raw.githubusercontent.com/sani3122/aussports/main"

FOOTBALL_JSON_LOCAL = "liveonsat_schedule_bd.json"
CRICKET_JSON_LOCAL = "cricket_schedule_bd.json"
CHANNELS_TXT_LOCAL = "channels.txt"

FOOTBALL_JSON_URL = f"{GITHUB_RAW_BASE}/liveonsat_schedule_bd.json"
CRICKET_JSON_URL = f"{GITHUB_RAW_BASE}/cricket_schedule_bd.json"
CHANNELS_TXT_URL = f"{GITHUB_RAW_BASE}/channels.txt"

BG_IMAGE_LOCAL_CANDIDATES = [
    Path("icons/file_0000000042cc6211bc7bbe8af441fc53.png"),
]
BG_IMAGE_URL = (
    f"{GITHUB_RAW_BASE}/icons/file_0000000042cc6211bc7bbe8af441fc53.png"
)

FOOTBALL_ICON_FOLDERS = [
    "LaLiga",
    "Serie-A",
    "UEFA-Champions-League",
    "PremierLeague",
    "UEFA-Nation-League",
    "FIFA-WC",
]
CRICKET_ICON_FOLDER = "Cricket"

# Card canvas & logo styling
CARD_W, CARD_H = 1280, 720
LOGO_MAX_SIZE = (205, 205)
LOGO_STROKE_WIDTH = 6
LOGO_STROKE_COLOR = (255, 255, 255, 235)
LOGO_SHADOW_COLOR = (0, 0, 0, 150)

# Group titles
GROUP_LIVE_FOOTBALL = "FOOTBALL||🔴LIVE NOW"
GROUP_LIVE_CRICKET = "CRICKET||🔴LIVE NOW"
GROUP_UPCOMING_FOOTBALL = "FOOTBALL||🔜UPCOMING EVENT"
GROUP_UPCOMING_CRICKET = "CRICKET||🔜UPCOMING EVENT"

# Upcoming window (in hours) & loop video placeholder
UPCOMING_WINDOW_HOURS = 5
UPCOMING_SOON_STREAM_URL = (
    "https://raw.githubusercontent.com/sani3122/aussports/refs/heads/main/icons/"
    "lv_0_20261204064310%20(1)%20(1)%20(1).mp4"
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
FONT_VS = load_font(42, bold=True)
FONT_TEAM = load_font(34, bold=True)
FONT_LEAGUE = load_font(40, bold=True)


# ==================== LOADERS ====================
def clean_team_name(name: str) -> str:
    name = (name or "").lower()
    name = re.sub(r"\b(fc|cf|cd|rcd|us|ud|sc|as|vfb|tsv)\b", "", name)
    name = re.sub(r"[^a-z0-9]", "", name)
    return name.strip()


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


def fetch_channel_links() -> dict:
    channel_map = {}
    try:
        text = load_text(CHANNELS_TXT_LOCAL, CHANNELS_TXT_URL)
        for line in text.strip().splitlines():
            if "," in line:
                ch_name, ch_link = line.split(",", 1)
                ch_name = ch_name.strip().lower()
                ch_link = ch_link.strip()
                if ch_name and ch_link:
                    channel_map[ch_name] = ch_link
    except Exception as e:
        print(f"❌ Error fetching channels TXT: {e}")
    return channel_map


# ==================== IMAGE & LOGO PROCESSING ====================
def get_background_image() -> Image.Image:
    cache_key = "bg:poster"
    if cache_key in IMAGE_CACHE and IMAGE_CACHE[cache_key] is not None:
        return IMAGE_CACHE[cache_key].copy()

    bg = None
    for candidate in BG_IMAGE_LOCAL_CANDIDATES:
        if candidate.exists():
            try:
                bg = Image.open(candidate).convert("RGBA")
                break
            except Exception:
                pass

    if bg is None:
        try:
            resp = requests.get(BG_IMAGE_URL, timeout=10)
            if resp.status_code == 200:
                bg = Image.open(BytesIO(resp.content)).convert("RGBA")
        except Exception:
            pass

    if bg is None:
        bg = Image.new("RGBA", (CARD_W, CARD_H), (18, 22, 36, 255))
    else:
        bg = bg.resize((CARD_W, CARD_H), Image.Resampling.LANCZOS)

    IMAGE_CACHE[cache_key] = bg
    return bg.copy()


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

    # Soft drop shadow
    shadow_mask = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", img.size, shadow_color)
    shadow_mask.paste(shadow_layer, (pad, pad + 5), alpha)
    shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(radius=5))
    result.alpha_composite(shadow_mask)

    # Outer stroke ring using dilated alpha mask
    stroke_mask = Image.new("L", (canvas_w, canvas_h), 0)
    stroke_mask.paste(alpha, (pad, pad))
    if stroke_width > 0:
        stroke_mask = stroke_mask.filter(ImageFilter.MaxFilter(stroke_width * 2 + 1))

    stroke_layer = Image.new("RGBA", (canvas_w, canvas_h), stroke_color)
    result.paste(stroke_layer, (0, 0), stroke_mask)

    # Foreground logo
    result.paste(img, (pad, pad), img)
    return result


def get_styled_team_logo(team_name: str, sport: str) -> Image.Image | None:
    if sport == "cricket":
        # Strictly only icons/Cricket for cricket matches
        folders = [CRICKET_ICON_FOLDER]
    else:
        # Football uses football folders only; never touches icons/Cricket
        folders = FOOTBALL_ICON_FOLDERS

    raw = fetch_raw_logo_from_folders(team_name, folders)
    if raw is None:
        return None
    return apply_logo_stroke(raw)


# ==================== POSTER RENDERER ====================
def draw_centered_text(draw: ImageDraw.ImageDraw, text: str, cx: int, y: int, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text((cx - tw // 2, y), text, font=font, fill=fill)


def create_match_poster(
    home_team: str,
    away_team: str,
    league: str,
    sport: str,
    status: str,
    start_dt: datetime,
    poster_key: str,
) -> str:
    card = get_background_image()
    draw = ImageDraw.Draw(card)

    is_live = status == "LIVE"
    badge_text = "● LIVE" if is_live else "● UPCOMING"
    badge_bg = (145, 22, 34, 235) if is_live else (130, 96, 16, 235)
    badge_fg = (255, 110, 125, 255) if is_live else (255, 220, 85, 255)

    # Top-left status pill
    draw.rounded_rectangle([40, 32, 225, 78], radius=22, fill=badge_bg)
    draw.text((60, 41), badge_text, font=FONT_BADGE, fill=badge_fg)

    # Top-right timestamp (BD Time)
    time_label = start_dt.strftime("%b %d, %Y %I:%M %p BST").upper()
    t_bbox = draw.textbbox((0, 0), time_label, font=FONT_TIME)
    t_w = t_bbox[2] - t_bbox[0]
    draw.text((CARD_W - 40 - t_w, 42), time_label, font=FONT_TIME, fill=(240, 244, 252, 240))

    # Sport label
    draw_centered_text(draw, sport.upper(), CARD_W // 2, 122, FONT_SPORT, (235, 240, 250, 225))

    home_logo = get_styled_team_logo(home_team, sport)
    away_logo = get_styled_team_logo(away_team, sport) if away_team else None

    if away_team:
        left_cx = int(CARD_W * 0.24)
        right_cx = int(CARD_W * 0.76)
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
                fill=(255, 255, 255, 35),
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
                fill=(255, 255, 255, 35),
                outline=LOGO_STROKE_COLOR,
                width=4,
            )
            abbr = "".join(w[0] for w in away_team.split()[:2]).upper() or "A"
            draw_centered_text(draw, abbr, right_cx, slot_top + 94, FONT_LEAGUE, (255, 255, 255, 255))

        draw_centered_text(draw, "VS", CARD_W // 2, slot_top + 95, FONT_VS, (255, 255, 255, 255))
        draw_centered_text(draw, home_team.upper()[:22], left_cx, 495, FONT_TEAM, (255, 255, 255, 255))
        draw_centered_text(draw, away_team.upper()[:22], right_cx, 495, FONT_TEAM, (255, 255, 255, 255))
    else:
        center_logo = home_logo or get_styled_team_logo(league, sport)
        if center_logo:
            card.paste(
                center_logo,
                (CARD_W // 2 - center_logo.width // 2, 200),
                center_logo,
            )
        title_text = (home_team or league).upper()[:30]
        draw_centered_text(draw, title_text, CARD_W // 2, 485, FONT_LEAGUE, (255, 255, 255, 255))

    os.makedirs(GENERATED_LOGOS_DIR, exist_ok=True)
    out_filename = f"{poster_key}.png"
    out_path = os.path.join(GENERATED_LOGOS_DIR, out_filename)
    card.convert("RGB").save(out_path, format="PNG", optimize=True)

    return f"{GITHUB_RAW_BASE}/{GENERATED_LOGOS_DIR}/{out_filename}"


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
    channel_links: dict,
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

        available_streams = []
        for service in services:
            svc_clean = (service or "").strip().lower()
            if svc_clean in channel_links:
                available_streams.append((service.strip(), channel_links[svc_clean]))

        if not available_streams:
            continue

        home_team, away_team = split_teams(matchup)
        base_slug = re.sub(r"[^a-z0-9]+", "_", f"{sport}_{matchup}".lower()).strip("_")

        if start_dt <= now_bd <= end_dt:
            matched_count += 1
            poster_key = f"{base_slug}_live"
            active_poster_files.add(f"{poster_key}.png")
            logo_url = create_match_poster(
                home_team, away_team, league, sport, "LIVE", start_dt, poster_key
            )
            group_title = GROUP_LIVE_CRICKET if sport == "cricket" else GROUP_LIVE_FOOTBALL

            total_streams = len(available_streams)
            for idx, (stream_name, stream_url) in enumerate(available_streams, 1):
                display_name = f"{matchup} - Stream {idx}" if total_streams > 1 else matchup
                entries.append(
                    f'#EXTINF:-1 tvg-name="{display_name}" tvg-logo="{logo_url}" '
                    f'group-title="{group_title}", {display_name}\n{stream_url}'
                )

        elif now_bd < start_dt <= upcoming_cutoff:
            matched_count += 1
            poster_key = f"{base_slug}_upcoming"
            active_poster_files.add(f"{poster_key}.png")
            logo_url = create_match_poster(
                home_team, away_team, league, sport, "UPCOMING", start_dt, poster_key
            )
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
            lines.append(UPCOMING_SOON_STREAM_URL)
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
