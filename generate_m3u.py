#!/usr/bin/env python3
"""
Dynamic M3U Playlist & 256x256 Match Poster Generator (Football + Cricket)
Timezone: Bangladesh Standard Time (Asia/Dhaka, GMT+6)
Groups:
  - FOOTBALL||🔴LIVE NOW
  - CRICKET||🔴LIVE NOW
  - FOOTBALL||🔜UPCOMING EVENT
  - CRICKET||🔜UPCOMING EVENT
"""

import asyncio
import hashlib
import importlib.util
import json
import os
import re
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
import pytz
import requests
from PIL import Image, ImageDraw, ImageFont

# ==================== CONFIGURATION ====================
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")

# Local paths in repo (with raw GitHub fallback if run standalone)
FOOTBALL_JSON_LOCAL = "liveonsat_schedule_bd.json"
CRICKET_JSON_LOCAL = "cricket_schedule_bd.json"
CHANNELS_TXT_LOCAL = "channels.txt"

FOOTBALL_JSON_URL = "https://raw.githubusercontent.com/sani3122/aussports/main/liveonsat_schedule_bd.json"
CRICKET_JSON_URL = "https://raw.githubusercontent.com/sani3122/aussports/main/cricket_schedule_bd.json"
CHANNELS_TXT_URL = "https://raw.githubusercontent.com/sani3122/aussports/main/channels.txt"

# Optional direct scraping from livesports1.py & cricket_scraper.py if JSONs are missing or enabled
ENABLE_DIRECT_SCRAPE = False

# Upcoming window: events starting within the next 5 hours (in BST)
UPCOMING_WINDOW_HOURS = 5

# Blank placeholder for your looping "stream starting soon" video (add URL later)
UPCOMING_SOON_STREAM_URL = "https://raw.githubusercontent.com/sani3122/aussports/refs/heads/main/icons/lv_0_20261204064310%20(1)%20(1)%20(1).mp4"
UPCOMING_LOOP_STREAM = True

# Group titles
GROUP_LIVE_FOOTBALL = "FOOTBALL||🔴LIVE NOW"
GROUP_LIVE_CRICKET = "CRICKET||🔴LIVE NOW"
GROUP_UPCOMING_FOOTBALL = "FOOTBALL||🔜UPCOMING EVENT"
GROUP_UPCOMING_CRICKET = "CRICKET||🔜UPCOMING EVENT"

# Output & poster settings
OUTPUT_M3U = "live_matches.m3u"
LOGOS_DIR = Path("generated_logos")
ICONS_DIR = Path("icons")
POSTER_SIZE = (256, 256)
POSTER_BASE_URL = "https://raw.githubusercontent.com/sani3122/aussports/main/generated_logos"

ICON_FOLDERS = [
    "LaLiga",
    "Serie-A",
    "UEFA-Champions-League",
    "PremierLeague",
    "Cricket",
]


# ==================== DATA LOADERS ====================
def load_text_source(local_path: str, raw_url: str) -> str:
    p = Path(local_path)
    if p.exists() and p.stat().st_size > 0:
        return p.read_text(encoding="utf-8")
    resp = requests.get(raw_url, timeout=30)
    resp.raise_for_status()
    return resp.text


def load_json_source(local_path: str, raw_url: str) -> list:
    p = Path(local_path)
    if p.exists() and p.stat().st_size > 0:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    try:
        resp = requests.get(raw_url, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def load_channels_map() -> dict:
    """Returns {lowercase_channel_name: stream_url} from channels.txt."""
    channel_map = {}
    try:
        content = load_text_source(CHANNELS_TXT_LOCAL, CHANNELS_TXT_URL)
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "," not in line:
                continue
            ch_name, stream_url = line.split(",", 1)
            ch_name = ch_name.strip().lower()
            stream_url = stream_url.strip()
            if ch_name and stream_url:
                channel_map[ch_name] = stream_url
    except Exception as e:
        print(f"⚠️ Warning loading channels.txt: {e}")
    return channel_map


async def maybe_run_scrapers(now_bd: datetime):
    """Optionally runs livesports1.py and cricket_scraper.py if enabled or JSONs are empty."""
    football_empty = not Path(FOOTBALL_JSON_LOCAL).exists() or Path(FOOTBALL_JSON_LOCAL).stat().st_size <= 2
    cricket_empty = not Path(CRICKET_JSON_LOCAL).exists() or Path(CRICKET_JSON_LOCAL).stat().st_size <= 2

    if not ENABLE_DIRECT_SCRAPE and not (football_empty and cricket_empty):
        return

    for script_name in ("livesports1.py", "livesports.py", "cricket_scraper.py"):
        script_path = Path(script_name)
        if not script_path.exists():
            continue
        try:
            spec = importlib.util.spec_from_file_location(script_path.stem, str(script_path))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if script_name.startswith("livesports") and hasattr(mod, "scrape_livesportsontv") and hasattr(mod, "fetch_footonsat_data"):
                live_g = await mod.scrape_livesportsontv(now_bd)
                foot_g = await mod.fetch_footonsat_data(now_bd)
                merged = {}
                for g in live_g + foot_g:
                    key = (g["Date"], g["Start_Time"], g["League"], g["Matchup"])
                    if key not in merged:
                        merged[key] = g
                    else:
                        for s in g.get("Services", []):
                            if s not in merged[key]["Services"]:
                                merged[key]["Services"].append(s)
                sorted_g = sorted(merged.values(), key=lambda x: (x["Date"], x["Start_Time"]))
                Path(FOOTBALL_JSON_LOCAL).write_text(json.dumps(sorted_g, indent=2, ensure_ascii=False), encoding="utf-8")
            elif script_name == "cricket_scraper.py" and hasattr(mod, "scrape_t20i_wheresthematch"):
                await mod.scrape_t20i_wheresthematch()
        except Exception as e:
            print(f"⚠️ Direct scraper hook ({script_name}) skipped/failed: {e}")


# ==================== TIME & SPORT HELPERS ====================
def parse_match_window_bd(match: dict, now_bd: datetime):
    """
    Parses Date, Start_Time, End_Time in Asia/Dhaka.
    Handles midnight rollover when End_Time < Start_Time.
    """
    try:
        date_str = match["Date"].strip()
        start_str = match["Start_Time"].strip()
        end_str = match.get("End_Time", "").strip()

        start_naive = datetime.strptime(f"{date_str} {start_str}", "%Y-%m-%d %H:%M")
        start_dt = BANGLADESH_TZ.localize(start_naive)

        if end_str:
            end_naive = datetime.strptime(f"{date_str} {end_str}", "%Y-%m-%d %H:%M")
            end_dt = BANGLADESH_TZ.localize(end_naive)
            if end_dt <= start_dt:
                end_dt += timedelta(days=1)
        else:
            end_dt = start_dt + timedelta(hours=3)

        return start_dt, end_dt
    except Exception:
        return None, None


def is_cricket_match(match: dict, source_sport: str) -> bool:
    if source_sport == "cricket":
        return True
    league = (match.get("League") or "").lower()
    cricket_tokens = ("cricket", "twenty20", "t20", "odi", "test", "ipl", "bbl", "psl", "bpl", "world cup cricket")
    return any(tok in league for tok in cricket_tokens)


def split_teams(matchup: str):
    parts = re.split(r"\s+(?:vs|v)\s+", matchup or "", maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return (matchup or "Match").strip(), ""


# ==================== POSTER GENERATION & CLEANUP ====================
def slug_team(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s


def find_team_icon(team_name: str):
    slug = slug_team(team_name)
    if not slug or not ICONS_DIR.exists():
        return None

    candidates = [slug, slug.replace("-", "")]
    for folder in ICON_FOLDERS:
        f_path = ICONS_DIR / folder
        if not f_path.exists():
            continue
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            for cand in candidates:
                img_file = f_path / f"{cand}{ext}"
                if img_file.exists():
                    return img_file
    return None


def get_font(size: int):
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_256_poster(matchup: str, league: str, status_tag: str) -> str:
    """Generates a 256x256 poster in generated_logos/ and returns its public URL."""
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(f"{matchup}|{league}|{status_tag}".encode("utf-8")).hexdigest()[:12]
    filename = f"poster_{digest}.png"
    out_path = LOGOS_DIR / filename

    if not out_path.exists():
        img = Image.new("RGB", POSTER_SIZE, color=(15, 20, 32))
        draw = ImageDraw.Draw(img)

        # Subtle top/bottom accent bars
        accent = (220, 38, 38) if "LIVE" in status_tag else (37, 99, 235)
        draw.rectangle([0, 0, 256, 36], fill=accent)
        draw.rectangle([0, 224, 256, 256], fill=(24, 32, 50))

        t1, t2 = split_teams(matchup)
        icon1 = find_team_icon(t1)
        icon2 = find_team_icon(t2)

        badge_font = get_font(13)
        vs_font = get_font(20)
        team_font = get_font(14)

        draw.text((12, 10), status_tag[:26], fill=(255, 255, 255), font=badge_font)

        if icon1:
            try:
                im1 = Image.open(icon1).convert("RGBA").resize((84, 84), Image.Resampling.LANCZOS)
                img.paste(im1, (24, 72), im1)
            except Exception:
                pass
        if icon2:
            try:
                im2 = Image.open(icon2).convert("RGBA").resize((84, 84), Image.Resampling.LANCZOS)
                img.paste(im2, (148, 72), im2)
            except Exception:
                pass

        draw.text((114, 102), "VS", fill=(250, 204, 21), font=vs_font)
        short_match = matchup if len(matchup) <= 28 else matchup[:25] + "..."
        draw.text((12, 233), short_match, fill=(241, 245, 249), font=team_font)

        img.save(out_path, format="PNG", optimize=True)

    return f"{POSTER_BASE_URL}/{quote(filename)}"


def cleanup_expired_posters(active_urls: set):
    """Removes old posters in generated_logos/ that are no longer in the active playlist."""
    if not LOGOS_DIR.exists():
        return
    active_names = {u.rsplit("/", 1)[-1] for u in active_urls if u}
    for file_path in LOGOS_DIR.glob("poster_*.png"):
        if file_path.name not in active_names:
            try:
                file_path.unlink()
            except Exception:
                pass


# ==================== M3U BUILDER ====================
def build_m3u_entries(matches: list, source_sport: str, channel_map: dict, now_bd: datetime, active_posters: set):
    entries = []
    upcoming_cutoff = now_bd + timedelta(hours=UPCOMING_WINDOW_HOURS)

    for m in matches:
        start_dt, end_dt = parse_match_window_bd(m, now_bd)
        if not start_dt or not end_dt:
            continue

        is_cricket = is_cricket_match(m, source_sport)
        matchup = (m.get("Matchup") or "Live Match").strip()
        league = (m.get("League") or ("Cricket" if is_cricket else "Football")).strip()
        services = m.get("Services") or []
        start_hm = start_dt.strftime("%H:%M")

        # Find which of this match's scraped services exist in channels.txt
        matched_channels = []
        for svc in services:
            clean_svc = (svc or "").strip()
            stream_url = channel_map.get(clean_svc.lower())
            if stream_url:
                matched_channels.append((clean_svc, stream_url))

        # Skip the match completely if none of its channels are in channels.txt
        if not matched_channels:
            continue

        # 1. LIVE NOW bucket (uses matched channel & its live stream URL)
        if start_dt <= now_bd <= end_dt:
            group_title = GROUP_LIVE_CRICKET if is_cricket else GROUP_LIVE_FOOTBALL
            poster_url = build_256_poster(matchup, league, "LIVE NOW")
            active_posters.add(poster_url)

            for ch_name, stream_url in matched_channels:
                title = f"{matchup} ({league}) [{ch_name}] [{start_hm} BST]"
                extinf = (
                    f'#EXTINF:-1 tvg-name="{title}" tvg-logo="{poster_url}" '
                    f'group-title="{group_title}",{title}'
                )
                entries.append(f"{extinf}\n{stream_url}")

        # 2. UPCOMING EVENT bucket (within 5 hours, matched in channels.txt, no channel shown, uses loop video)
        elif now_bd < start_dt <= upcoming_cutoff:
            group_title = GROUP_UPCOMING_CRICKET if is_cricket else GROUP_UPCOMING_FOOTBALL
            poster_url = build_256_poster(matchup, league, f"STARTS {start_hm}")
            active_posters.add(poster_url)

            title = f"{matchup} ({league}) - Starts {start_hm} BST"
            extinf = (
                f'#EXTINF:-1 tvg-name="{title}" tvg-logo="{poster_url}" '
                f'group-title="{group_title}",{title}'
            )
            block = [extinf]
            if UPCOMING_LOOP_STREAM:
                block.append("#EXTVLCOPT:input-repeat=-1")
            # Blank placeholder for your looping "stream starting soon" video (add URL later)
            block.append(UPCOMING_SOON_STREAM_URL)
            entries.append("\n".join(block))

    return entries


async def main():
    now_bd = datetime.now(BANGLADESH_TZ)
    print(f"🎬 Generating M3U Playlist (BD Time: {now_bd.strftime('%Y-%m-%d %H:%M:%S')})")

    await maybe_run_scrapers(now_bd)

    channel_map = load_channels_map()
    football_matches = load_json_source(FOOTBALL_JSON_LOCAL, FOOTBALL_JSON_URL)
    cricket_matches = load_json_source(CRICKET_JSON_LOCAL, CRICKET_JSON_URL)

    active_posters = set()
    all_entries = []

    all_entries.extend(build_m3u_entries(football_matches, "football", channel_map, now_bd, active_posters))
    all_entries.extend(build_m3u_entries(cricket_matches, "cricket", channel_map, now_bd, active_posters))

    cleanup_expired_posters(active_posters)

    m3u_lines = ["#EXTM3U"] + all_entries
    Path(OUTPUT_M3U).write_text("\n".join(m3u_lines) + "\n", encoding="utf-8")

    print(f"✅ Wrote {len(all_entries)} playlist entries to {OUTPUT_M3U}")


if __name__ == "__main__":
    asyncio.run(main())
