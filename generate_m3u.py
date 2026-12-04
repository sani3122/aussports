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
from PIL import Image

# ==================== CONFIGURATION ====================
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")

GITHUB_RAW_BASE = "https://raw.githubusercontent.com/sani3122/aussports/main"

FOOTBALL_JSON_LOCAL = "liveonsat_schedule_bd.json"
CRICKET_JSON_LOCAL = "cricket_schedule_bd.json"
CHANNELS_TXT_LOCAL = "channels.txt"

FOOTBALL_JSON_URL = f"{GITHUB_RAW_BASE}/liveonsat_schedule_bd.json"
CRICKET_JSON_URL = f"{GITHUB_RAW_BASE}/cricket_schedule_bd.json"
CHANNELS_TXT_URL = f"{GITHUB_RAW_BASE}/channels.txt"

# Stadium VS background image (used as the poster background canvas)
BG_IMAGE_LOCAL_CANDIDATES = [
    Path("icons/file_0000000042cc8211bc7bbe8af441fc53.png"),
    Path("icons/file_0000000042cc8211bc7bbe8af441fc53.png"),
]
BG_IMAGE_URL = "https://raw.githubusercontent.com/sani3122/aussports/refs/heads/main/icons/file_0000000042cc8211bc7bbe8af441fc53.png"

ICON_FOLDERS = [
    "LaLiga",
    "Serie-A",
    "UEFA-Champions-League",
    "PremierLeague",
    "UEFA-Nation-League",
    "FIFA-WC",
    "Cricket",
]

# Group titles
GROUP_LIVE_FOOTBALL = "FOOTBALL||🔴LIVE NOW"
GROUP_LIVE_CRICKET = "CRICKET||🔴LIVE NOW"
GROUP_UPCOMING_FOOTBALL = "FOOTBALL||🔜UPCOMING EVENT"
GROUP_UPCOMING_CRICKET = "CRICKET||🔜UPCOMING EVENT"

# Upcoming window (in hours) & loop video placeholder
UPCOMING_WINDOW_HOURS = 5
UPCOMING_SOON_STREAM_URL = "https://raw.githubusercontent.com/sani3122/aussports/refs/heads/main/icons/lv_0_20261204064310%20(1)%20(1)%20(1).mp4"
UPCOMING_LOOP_STREAM = True

M3U_OUTPUT_FILE = "live_matches.m3u"
GENERATED_LOGOS_DIR = "generated_logos"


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


def load_background_image() -> Image.Image | None:
    for local_bg in BG_IMAGE_LOCAL_CANDIDATES:
        if local_bg.exists():
            try:
                return Image.open(local_bg).convert("RGBA")
            except Exception:
                pass
    try:
        bg_res = requests.get(BG_IMAGE_URL, timeout=15)
        if bg_res.status_code == 200:
            return Image.open(BytesIO(bg_res.content)).convert("RGBA")
    except Exception as e:
        print(f"❌ Background image loading failed: {e}")
    return None


# ==================== POSTERS ====================
def get_team_logo(team_name: str) -> Image.Image | None:
    if not team_name:
        return None
    norm_search = clean_team_name(team_name)
    slug_dash = re.sub(r"[^a-z0-9]+", "-", team_name.lower()).strip("-")
    slug_under = re.sub(r"[^a-z0-9]+", "_", team_name.lower()).strip("_")

    filenames = list(dict.fromkeys([
        f"{norm_search}.png",
        f"{slug_dash}.png",
        f"{slug_under}.png",
    ]))

    for folder in ICON_FOLDERS:
        for fname in filenames:
            local_icon = Path("icons") / folder / fname
            if local_icon.exists():
                try:
                    return Image.open(local_icon).convert("RGBA")
                except Exception:
                    pass

            url = f"{GITHUB_RAW_BASE}/icons/{folder}/{fname}"
            try:
                res = requests.get(url, timeout=5)
                if res.status_code == 200:
                    return Image.open(BytesIO(res.content)).convert("RGBA")
            except Exception:
                continue
    return None


def create_match_poster(home_team: str, away_team: str, poster_key: str, bg_image: Image.Image) -> str:
    poster = bg_image.copy()
    w, h = poster.size

    home_logo = get_team_logo(home_team)
    away_logo = get_team_logo(away_team)

    logo_size = (int(h * 0.65), int(h * 0.65))

    if home_logo:
        home_logo.thumbnail(logo_size, Image.Resampling.LANCZOS)
        pos_x = int(w * 0.14)
        pos_y = int((h - home_logo.height) / 2)
        poster.paste(home_logo, (pos_x, pos_y), home_logo)

    if away_logo:
        away_logo.thumbnail(logo_size, Image.Resampling.LANCZOS)
        pos_x = int(w * 0.86 - away_logo.width)
        pos_y = int((h - away_logo.height) / 2)
        poster.paste(away_logo, (pos_x, pos_y), away_logo)

    os.makedirs(GENERATED_LOGOS_DIR, exist_ok=True)
    out_filename = f"{poster_key}.png"
    out_path = os.path.join(GENERATED_LOGOS_DIR, out_filename)
    poster.save(out_path, format="PNG")

    return f"{GITHUB_RAW_BASE}/{GENERATED_LOGOS_DIR}/{out_filename}"


# ==================== SCHEDULE & M3U ====================
def parse_window_bd(date_str: str, start_time_str: str, end_time_str: str):
    try:
        start_dt = BANGLADESH_TZ.localize(datetime.strptime(f"{date_str} {start_time_str}", "%Y-%m-%d %H:%M"))
        if end_time_str:
            end_dt = BANGLADESH_TZ.localize(datetime.strptime(f"{date_str} {end_time_str}", "%Y-%m-%d %H:%M"))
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
    bg_image: Image.Image,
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

        # Both Live and Upcoming require at least one service in channels.txt
        if not available_streams:
            continue

        home_team, away_team = split_teams(matchup)
        base_slug = re.sub(r"[^a-z0-9]+", "_", f"{sport}_{matchup}".lower()).strip("_")

        # 1. LIVE NOW
        if start_dt <= now_bd <= end_dt:
            matched_count += 1
            poster_key = f"{base_slug}_live"
            active_poster_files.add(f"{poster_key}.png")
            logo_url = create_match_poster(home_team, away_team, poster_key, bg_image)
            group_title = GROUP_LIVE_CRICKET if sport == "cricket" else GROUP_LIVE_FOOTBALL

            total_streams = len(available_streams)
            for idx, (stream_name, stream_url) in enumerate(available_streams, 1):
                display_name = f"{matchup} - Stream {idx}" if total_streams > 1 else matchup
                entries.append(
                    f'#EXTINF:-1 tvg-name="{display_name}" tvg-logo="{logo_url}" '
                    f'group-title="{group_title}", {display_name}\n{stream_url}'
                )

        # 2. UPCOMING EVENT (within 5 hours; no channel name shown; uses loop video placeholder)
        elif now_bd < start_dt <= upcoming_cutoff:
            matched_count += 1
            poster_key = f"{base_slug}_upcoming"
            active_poster_files.add(f"{poster_key}.png")
            logo_url = create_match_poster(home_team, away_team, poster_key, bg_image)
            group_title = GROUP_UPCOMING_CRICKET if sport == "cricket" else GROUP_UPCOMING_FOOTBALL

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
    print("🚀 Starting M3U Playlist & Auto-Cleanup Poster Generator...")
    now_bd = datetime.now(BANGLADESH_TZ)

    bg_image = load_background_image()
    if bg_image is None:
        print("❌ Background image loading failed! Exiting.")
        return

    channel_links = fetch_channel_links()
    football_schedule = load_json(FOOTBALL_JSON_LOCAL, FOOTBALL_JSON_URL)
    cricket_schedule = load_json(CRICKET_JSON_LOCAL, CRICKET_JSON_URL)

    m3u_entries = ["#EXTM3U"]
    active_poster_files = set()
    total_matches = 0

    fb_entries, fb_count = process_sport_schedule(
        football_schedule, "football", channel_links, bg_image, now_bd, active_poster_files
    )
    cr_entries, cr_count = process_sport_schedule(
        cricket_schedule, "cricket", channel_links, bg_image, now_bd, active_poster_files
    )

    m3u_entries.extend(fb_entries)
    m3u_entries.extend(cr_entries)
    total_matches = fb_count + cr_count

    # Auto-cleanup expired posters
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
