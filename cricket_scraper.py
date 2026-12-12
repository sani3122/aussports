#!/usr/bin/env python3
"""
Live Cricket Scraper (WherestheMatch + TVSports.in + Team Whitelist)
Sources:
  1. https://www.wheresthematch.com/live-cricket-on-tv/ (Europe/London -> Asia/Dhaka)
  2. https://www.tvsports.in/sport/cricket (Asia/Dhaka)
Output: cricket_schedule_bd.json
"""

import asyncio
import json
import re
from datetime import datetime, timedelta
import pytz
from playwright.async_api import async_playwright

# ==================== CONFIGURATION ====================
WHERESTHEMATCH_URL = "https://www.wheresthematch.com/live-cricket-on-tv/"
TVSPORTS_CRICKET_URL = "https://www.tvsports.in/sport/cricket"

ENABLE_WHERESTHEMATCH = True
ENABLE_TVSPORTS_IN = True

UK_TZ = pytz.timezone("Europe/London")
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")

# 👇 ADD YOUR ALLOWED TEAMS HERE (Case-insensitive)
# Only matches involving at least ONE team in this list will be saved.
# Leave empty [] if you want to scrape ALL teams.
ALLOWED_TEAMS = []

# Set TIME_RANGE_HOURS_AFTER = None to include ALL upcoming fixtures on the page
TIME_RANGE_HOURS_BEFORE = 6
TIME_RANGE_HOURS_AFTER = 2160  # ~90 days ahead
PRE_MATCH_EARLY_MINUTES = 30   # Start_Time is 30 mins earlier; End_Time stays based on real start
OUTPUT_FILE = "cricket_schedule_bd.json"

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


# ==================== HELPERS ====================
def clean_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def is_team_allowed(matchup: str) -> bool:
    if not ALLOWED_TEAMS:
        return True
    allowed_lower = [t.strip().lower() for t in ALLOWED_TEAMS if t.strip()]
    if not allowed_lower:
        return True

    teams = [part.strip().lower() for part in re.split(r"\s+vs\s+", matchup, flags=re.IGNORECASE)]
    for team in teams:
        for allowed in allowed_lower:
            if team == allowed or re.search(rf"\b{re.escape(allowed)}\b", team):
                return True
    return False


def get_duration_hours(league: str) -> int:
    low = (league or "").lower()
    if any(k in low for k in ("one day", "odi", "50 over", "world cup", "champions trophy")):
        return 8
    if "test" in low or "ashes" in low or "county" in low or "sheffield" in low:
        return 8
    return 4


def parse_uk_date(date_text: str, ref_uk_date):
    if not date_text:
        return None
    cleaned = re.sub(r"\bToday\b", "", date_text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"\b(\d{1,2})(st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)

    for fmt in ("%a %d %B %Y", "%d %B %Y", "%a %d %b %Y", "%d %b %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue

    no_year = re.sub(r"\s+\d{4}$", "", cleaned).strip()
    for fmt in ("%a %d %B", "%d %B", "%a %d %b", "%d %b"):
        try:
            return datetime.strptime(no_year, fmt).replace(year=ref_uk_date.year).date()
        except ValueError:
            continue

    return None


def parse_month_day_date(date_text: str, ref_bd_date):
    """Parses dates like 'Dec 12' or '12 Dec' with year rollover support."""
    s = clean_space(date_text).lower()
    if not s:
        return None

    m = re.search(r"\b([a-z]{3,9})\s+(\d{1,2})\b", s)
    if m:
        month_num = MONTH_MAP.get(m.group(1))
        day_num = int(m.group(2))
    else:
        m2 = re.search(r"\b(\d{1,2})\s+([a-z]{3,9})\b", s)
        if not m2:
            return None
        day_num = int(m2.group(1))
        month_num = MONTH_MAP.get(m2.group(2))

    if not month_num:
        return None

    year = ref_bd_date.year
    if ref_bd_date.month == 12 and month_num == 1:
        year += 1
    elif ref_bd_date.month == 1 and month_num == 12:
        year -= 1

    try:
        return datetime(year, month_num, day_num).date()
    except ValueError:
        return None


def parse_time_24h_or_12h(time_text: str):
    if not time_text:
        return None
    t = time_text.strip().upper()
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)?\b", t)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    meridiem = m.group(3)

    if meridiem == "PM" and hour != 12:
        hour += 12
    elif meridiem == "AM" and hour == 12:
        hour = 0

    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return None


def normalize_matchup(fixture_text: str) -> str:
    text = clean_space(fixture_text)
    text = re.sub(r"\s+vs\.?\s+", " vs ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+v\s+", " vs ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+-\s+", " vs ", text)
    return text.strip(" -.")


def is_within_range(bd_dt: datetime, ref_bd_dt: datetime) -> bool:
    start = ref_bd_dt - timedelta(hours=TIME_RANGE_HOURS_BEFORE)
    if TIME_RANGE_HOURS_AFTER is None:
        return bd_dt >= start
    end = ref_bd_dt + timedelta(hours=TIME_RANGE_HOURS_AFTER)
    return start <= bd_dt <= end


def add_record_to_map(
    unique_matches: dict,
    bd_kickoff_dt: datetime,
    matchup: str,
    league: str,
    services: list[str],
    ref_bd_now: datetime,
):
    norm_matchup = normalize_matchup(matchup)
    if not norm_matchup or not is_team_allowed(norm_matchup):
        return
    if not is_within_range(bd_kickoff_dt, ref_bd_now):
        return

    clean_league = clean_space(league) or "Cricket"
    duration_hours = get_duration_hours(clean_league)

    bd_start_dt = bd_kickoff_dt - timedelta(minutes=PRE_MATCH_EARLY_MINUTES)
    bd_end_dt = bd_kickoff_dt + timedelta(hours=duration_hours)

    dedup_key = (
        bd_start_dt.strftime("%Y-%m-%d"),
        bd_start_dt.strftime("%H:%M"),
        norm_matchup.lower(),
    )

    clean_services = []
    seen_svc = set()
    for s in services or []:
        sc = clean_space(str(s))
        if sc and sc.lower() not in seen_svc:
            seen_svc.add(sc.lower())
            clean_services.append(sc)

    if dedup_key not in unique_matches:
        unique_matches[dedup_key] = {
            "Date": bd_start_dt.strftime("%Y-%m-%d"),
            "Start_Time": bd_start_dt.strftime("%H:%M"),
            "End_Time": bd_end_dt.strftime("%H:%M"),
            "League": clean_league,
            "Matchup": norm_matchup,
            "Services": clean_services,
        }
    else:
        existing = {x.lower() for x in unique_matches[dedup_key]["Services"]}
        for sc in clean_services:
            if sc.lower() not in existing:
                existing.add(sc.lower())
                unique_matches[dedup_key]["Services"].append(sc)


# ==================== DOM EXTRACTORS ====================
WHERESTHEMATCH_EXTRACT_JS = r"""
() => {
    const results = [];
    const rows = Array.from(document.querySelectorAll('table tr, [class*="fixture"], [class*="Fixture"], tr'));

    const cleanChannelName = (raw) => {
        if (!raw) return null;
        let s = raw.replace(/\s+/g, ' ').trim();
        if (!s || s.length > 40) return null;

        if (
            /live cricket|tv channels|start time|broadcast on|get sky sports|watch live|download|t\.?b\.?c\.?|^\s*sky\s*$|^\s*tnt\s*$/i.test(s)
        ) {
            return null;
        }

        const low = s.toLowerCase();
        const tntNum = low.match(/tnt\s*sports?\s*(\d{1,2})/);
        if (tntNum) return `TNT Sports ${tntNum[1]}`;
        if (low.includes('tnt sports')) return 'TNT Sports';
        if (low.includes('sky sports cricket')) return 'Sky Sports Cricket';
        if (low.includes('sky sports main event')) return 'Sky Sports Main Event';
        if (low.includes('sky sports mix')) return 'Sky Sports Mix';
        if (low.includes('hbo max') || low === 'hbomax') return 'HBO Max';
        if (low.includes('willow')) return 'Willow Cricket';
        if (low.includes('sony ten') || low.includes('sony sports')) return 'Sony Sports';
        if (low.includes('star sports+')) return 'Star Sports+';
        if (low.includes('premier sports 1')) return 'Premier Sports 1';
        if (low.includes('premier sports 2')) return 'Premier Sports 2';
        if (low.includes('premier sports')) return 'Premier Sports';

        return s;
    };

    const extractLeague = (row, lines, matchup) => {
        for (const img of row.querySelectorAll('img')) {
            const alt = (img.getAttribute('alt') || '').trim();
            if (/-\s*live cricket$/i.test(alt)) {
                return alt.replace(/\s*-\s*live cricket$/i, '').trim();
            }
        }

        for (const a of row.querySelectorAll('a')) {
            const txt = (a.innerText || '').replace(/\s+/g, ' ').trim();
            if (
                txt &&
                txt.length >= 3 &&
                txt.length <= 60 &&
                !/\bv(?:s)?\b/i.test(txt) &&
                !/^\d{1,2}:\d{2}/.test(txt) &&
                !/get sky|watch live|download/i.test(txt)
            ) {
                return txt;
            }
        }

        for (const line of lines) {
            if (line === matchup || line.length > 60) continue;
            if (/(one day|twenty20|t20|test|big bash|premier league|super smash|ashes|world cup|champions trophy|hundred|tri-series|series)/i.test(line)) {
                return line;
            }
        }

        return 'Cricket';
    };

    for (const row of rows) {
        const text = (row.innerText || '').trim();
        if (!text) continue;

        if (/get sky sports|watch live!|download the wheresthematch/i.test(text) && !/\d{1,2}:\d{2}/.test(text)) {
            continue;
        }

        const timeMatch = text.match(/\b(\d{1,2}:\d{2}(?:\s*(?:AM|PM))?)\b/i);
        if (!timeMatch) continue;

        let matchup = '';
        const vMatch = text.match(/([A-Za-z][A-Za-z\s\.\'-]{1,40}?)\s+(?:v|vs)\s+([A-Za-z][A-Za-z\s\.\'-]{1,40}?)(?=\s+(?:One Day|Twenty20|ODI|T20|Test|International|Women's|Today|Mon|Tue|Wed|Thu|Fri|Sat|Sun|\d{1,2}(?:st|nd|rd|th)|\d{1,2}:\d{2})|\n|$)/i);
        if (vMatch) {
            matchup = `${vMatch[1].trim()} vs ${vMatch[2].trim()}`;
        }

        const dateMatch = text.match(/(?:Today\s+)?(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\d{1,2}(?:st|nd|rd|th)\s+[A-Za-z]+\s+\d{4}/i)
            || text.match(/\d{1,2}(?:st|nd|rd|th)\s+[A-Za-z]+\s+\d{4}/i);

        if (!matchup || !dateMatch) continue;

        const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
        const league = extractLeague(row, lines, matchup);

        const channels = [];
        const seen = new Set();
        const addChannel = (rawName) => {
            const norm = cleanChannelName(rawName);
            if (!norm) return;
            const key = norm.toLowerCase();
            if (!seen.has(key)) {
                seen.add(key);
                channels.push(norm);
            }
        };

        for (const img of row.querySelectorAll('img')) {
            const alt = (img.getAttribute('alt') || '').trim();
            const title = (img.getAttribute('title') || '').trim();
            const src = (img.getAttribute('src') || '').toLowerCase();

            if (/-\s*live cricket$/i.test(alt) || /-\s*live cricket$/i.test(title)) {
                continue;
            }

            if (alt || title) {
                addChannel(alt || title);
            }
            if (src) {
                const srcTnt = src.match(/tnt[^a-z0-9]?(\d{1,2})/i);
                if (srcTnt) addChannel(`TNT Sports ${srcTnt[1]}`);
                else if (src.includes('tnt')) addChannel('TNT Sports');
                if (src.includes('sky') && src.includes('cricket')) addChannel('Sky Sports Cricket');
                if (src.includes('hbo')) addChannel('HBO Max');
            }
        }

        for (const line of lines) {
            if (line.length <= 35 && /tnt sports|sky sports|hbo\s?max|willow|sony|star sports|premier sports/i.test(line)) {
                addChannel(line);
            }
        }

        results.push({
            matchup,
            date_raw: dateMatch[0],
            time_raw: timeMatch[1],
            league,
            services: channels
        });
    }

    return results;
}
"""

TVSPORTS_EXTRACT_JS = r"""
() => {
    const results = [];
    const monthRe = /\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2}\b|\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\b/i;
    const timeRe = /\b\d{1,2}:\d{2}(?:\s*(?:AM|PM))?\b/i;

    const ignoreChannel = (s) => {
        const low = s.toLowerCase();
        return (
            !s ||
            s.length > 45 ||
            /tv schedule|show previous events|what cricket events are on tv\?|latest sports news|vs\.?$/i.test(low) ||
            /^(dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov)\s+\d{1,2}$/i.test(low) ||
            /^\d{1,2}:\d{2}(\s*(am|pm))?$/i.test(low)
        );
    };

    const containers = Array.from(
        document.querySelectorAll('[class*="Fixture"], [class*="fixture"], [class*="Event"], [class*="event"], [class*="Match"], [class*="match"], tr, li')
    );

    for (const el of containers) {
        const text = (el.innerText || '').trim();
        if (!text || text.length > 900) continue;

        const timeMatch = text.match(timeRe);
        if (!timeMatch) continue;

        const dateMatch = text.match(monthRe);
        const lines = text
            .split('\n')
            .map(l => l.replace(/\s+/g, ' ').trim())
            .filter(Boolean);

        // Find matchup line (e.g., "UAE U19 - Nepal U19", "South Africa vs.", or split across two lines around "vs.")
        let matchup = '';
        let league = 'Cricket';

        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            if (/^vs\.?$/i.test(line) && i > 0 && i + 1 < lines.length) {
                const left = lines[i - 1].replace(/\s+vs\.?$/i, '').trim();
                const right = lines[i + 1].replace(/^vs\.?\s+/i, '').trim();
                if (left && right && left.length <= 45 && right.length <= 45) {
                    matchup = `${left} vs ${right}`;
                    if (i + 2 < lines.length && lines[i + 2].length <= 75 && !timeRe.test(lines[i + 2])) {
                        league = lines[i + 2];
                    }
                    break;
                }
            }

            if (/\s+vs\.?\s+/i.test(line) || (/\s+-\s+/.test(line) && !monthRe.test(line) && !timeRe.test(line))) {
                const candidate = line.replace(/\s+vs\.?\s+/i, ' vs ').replace(/\s+-\s+/, ' vs ').trim();
                if (candidate.length >= 5 && candidate.length <= 90) {
                    matchup = candidate;
                    if (i + 1 < lines.length && lines[i + 1].length <= 75 && !timeRe.test(lines[i + 1])) {
                        league = lines[i + 1];
                    }
                    break;
                }
            }
        }

        if (!matchup) continue;

        const services = [];
        const seenSvc = new Set();
        const addSvc = (raw) => {
            const s = (raw || '').replace(/\s+/g, ' ').trim();
            if (ignoreChannel(s)) return;
            if (s === matchup || s === league) return;
            const low = s.toLowerCase();
            if (!seenSvc.has(low)) {
                seenSvc.add(low);
                services.push(s);
            }
        };

        // Extract channel badges/chips/buttons/images inside the card
        for (const chip of el.querySelectorAll('[class*="channel"], [class*="Channel"], [class*="broadcaster"], [class*="Broadcaster"], button, span, a, img')) {
            if (chip.tagName === 'IMG') {
                addSvc(chip.getAttribute('alt') || chip.getAttribute('title') || '');
            } else {
                const cText = (chip.innerText || '').replace(/\s+/g, ' ').trim();
                // Avoid adding the whole card block or matchup/league lines
                if (cText && cText.length <= 40 && !/\s+vs\.?\s+/i.test(cText) && cText !== league) {
                    addSvc(cText);
                }
                const img = chip.querySelector('img');
                if (img) {
                    addSvc(img.getAttribute('alt') || img.getAttribute('title') || '');
                }
            }
        }

        results.push({
            matchup,
            date_raw: dateMatch ? dateMatch[0] : '',
            time_raw: timeMatch[0],
            league,
            services
        });
    }

    return results;
}
"""


# ==================== SCRAPER RUNNER ====================
async def scrape_cricket_all():
    ref_bd_now = datetime.now(BANGLADESH_TZ)
    ref_uk_now = ref_bd_now.astimezone(UK_TZ)

    print("🏏 Starting Live Cricket Scraper...")
    print(f"🕒 BD Now: {ref_bd_now.strftime('%Y-%m-%d %H:%M:%S')} | UK Now: {ref_uk_now.strftime('%Y-%m-%d %H:%M:%S')}")
    if ALLOWED_TEAMS:
        print(f"🎯 Allowed Teams Filter: {', '.join(ALLOWED_TEAMS)}")

    wheresthematch_items = []
    tvsports_items = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])

        if ENABLE_WHERESTHEMATCH:
            uk_context = await browser.new_context(
                locale="en-GB",
                timezone_id="Europe/London",
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            )
            uk_page = await uk_context.new_page()
            uk_page.set_default_timeout(60000)
            try:
                await uk_page.goto(WHERESTHEMATCH_URL, wait_until="domcontentloaded", timeout=60000)
                await uk_page.wait_for_timeout(2500)
                wheresthematch_items = await uk_page.evaluate(WHERESTHEMATCH_EXTRACT_JS)
            except Exception as e:
                print(f"⚠️ WherestheMatch scrape error: {e}")
            finally:
                await uk_context.close()

        if ENABLE_TVSPORTS_IN:
            bd_context = await browser.new_context(
                locale="en-US",
                timezone_id="Asia/Dhaka",
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            )
            bd_page = await bd_context.new_page()
            bd_page.set_default_timeout(60000)
            try:
                await bd_page.goto(TVSPORTS_CRICKET_URL, wait_until="domcontentloaded", timeout=60000)
                await bd_page.wait_for_timeout(2500)
                tvsports_items = await bd_page.evaluate(TVSPORTS_EXTRACT_JS)
            except Exception as e:
                print(f"⚠️ TVSports.in scrape error: {e}")
            finally:
                await bd_context.close()

        await browser.close()

    unique_matches = {}

    # 1. Process WherestheMatch (UK Time -> Asia/Dhaka)
    for item in wheresthematch_items:
        uk_date = parse_uk_date(item.get("date_raw", ""), ref_uk_now.date())
        parsed_hm = parse_time_24h_or_12h(item.get("time_raw", ""))
        if not uk_date or not parsed_hm:
            continue

        hour, minute = parsed_hm
        uk_dt = UK_TZ.localize(datetime(uk_date.year, uk_date.month, uk_date.day, hour, minute))
        bd_kickoff_dt = uk_dt.astimezone(BANGLADESH_TZ)

        add_record_to_map(
            unique_matches=unique_matches,
            bd_kickoff_dt=bd_kickoff_dt,
            matchup=item.get("matchup", ""),
            league=item.get("league", "Cricket"),
            services=item.get("services", []),
            ref_bd_now=ref_bd_now,
        )

    # 2. Process TVSports.in (Asia/Dhaka)
    for item in tvsports_items:
        parsed_hm = parse_time_24h_or_12h(item.get("time_raw", ""))
        if not parsed_hm:
            continue

        bd_date = parse_month_day_date(item.get("date_raw", ""), ref_bd_now.date()) or ref_bd_now.date()
        hour, minute = parsed_hm
        bd_kickoff_dt = BANGLADESH_TZ.localize(
            datetime(bd_date.year, bd_date.month, bd_date.day, hour, minute)
        )

        add_record_to_map(
            unique_matches=unique_matches,
            bd_kickoff_dt=bd_kickoff_dt,
            matchup=item.get("matchup", ""),
            league=item.get("league", "Cricket"),
            services=item.get("services", []),
            ref_bd_now=ref_bd_now,
        )

    final_list = sorted(unique_matches.values(), key=lambda x: (x["Date"], x["Start_Time"]))

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final_list, f, indent=2, ensure_ascii=False)

    print(
        f"✅ Saved {len(final_list)} cricket matches (BD Time) to {OUTPUT_FILE} "
        f"[WherestheMatch raw: {len(wheresthematch_items)}, TVSports.in raw: {len(tvsports_items)}]"
    )


if __name__ == "__main__":
    asyncio.run(scrape_cricket_all())
