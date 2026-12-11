#!/usr/bin/env python3
"""
Live Sports Schedule Scraper (Livesportsontv + Footonsat)
Converted to Strictly Bangladesh Standard Time (BST - Asia/Dhaka)
Filtered for Football / Soccer Only + MLS (Inter Miami Only + Custom Channel)
Output: liveonsat_schedule_bd.json
"""

import asyncio
import json
import re
import unicodedata
import aiohttp
from datetime import datetime, timedelta
import pytz
from playwright.async_api import async_playwright

# ==================== CONFIGURATION ====================
BANGLADESH_TZ = pytz.timezone("Asia/Dhaka")  # GMT+6
WITA_TZ = pytz.timezone("Asia/Makassar")     # GMT+8 (Page default render timezone)

TIME_RANGE_HOURS_BEFORE = 4
TIME_RANGE_HOURS_AFTER = 72
PRE_MATCH_EARLY_MINUTES = 30                 # Start_Time is shifted 30 mins earlier than kickoff
MATCH_DURATION_HOURS = 2
MATCH_DURATION_MINUTES = 30                  # End_Time is calculated from real kickoff time
OUTPUT_FILE = "liveonsat_schedule_bd.json"

# Custom channel(s) to assign whenever Inter Miami plays
INTER_MIAMI_CUSTOM_CHANNELS = ["Inter Miami", "Alwan Sport 1"]
REPLACE_INTER_MIAMI_CHANNELS = True

CUSTOM_TEAM_CHANNELS = {
    "inter miami": {
        "channels": INTER_MIAMI_CUSTOM_CHANNELS,
        "replace": REPLACE_INTER_MIAMI_CHANNELS,
    },
    "los angeles fc": {
        "channels": ["Los Angeles FC"],
        "replace": True
    },
    "philadelphia union": {
        "channels": ["PH Union"],
        "replace": True
    },
}

FOOTONSAT_URLS = [
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/premierleague.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/seriea.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/laliga.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/bundesliga.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/ligue1.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/worldcup.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/today.json",
    "https://raw.githubusercontent.com/fairbird/footonsat-api/refs/heads/main/tomorrow.json"
]

# ==================== ALLOWED LEAGUES (FOOTBALL ONLY) ====================
ALLOWED_LEAGUES = {
    "Premier League", "Serie A", "La Liga", "Bundesliga", "Ligue 1",
    "UEFA Champions League", "FIFA World Cup", "UEFA Nations League",
    "International Friendlies", "FA Cup", "Carabao Cup", "Brazilian Série A",
    "MLS", "English Championship", "Argentinean Primera División", "AFC Champions League Elite",
    "FIFA Intercontinental Cup"
}

PREMIER_LEAGUE_TEAMS = {
    "arsenal", "aston villa", "bournemouth", "brentford", "brighton", "chelsea",
    "crystal palace", "everton", "fulham", "leeds united", "liverpool", "manchester city",
    "manchester united", "newcastle", "nottingham forest", "sunderland", "tottenham",
    "hull city", "ipswich town", "coventry city"
}

ALLOWED_TEAMS_PER_LEAGUE = {
    "Premier League": PREMIER_LEAGUE_TEAMS,
    "Serie A": None,
    "La Liga": None,
    "Bundesliga": {"bayern munich", "borussia dortmund", "bayer leverkusen"},
    "Ligue 1": {"psg", "paris saint-germain", "marseille", "olympique marseille"},
    "FA Cup": PREMIER_LEAGUE_TEAMS,
    "Carabao Cup": PREMIER_LEAGUE_TEAMS,
    "UEFA Champions League": None,
    "FIFA World Cup": None,
    "UEFA Nations League": None,
    "Brazilian Série A": None,
    "International Friendlies": None,
    "MLS": {"inter miami", "los angeles fc", "philadelphia union"},
    "English Championship": {"sheffield united"},
    "Argentinean Primera División": None,
    "AFC Champions League Elite": None,
    "FIFA Intercontinental Cup": {"palmeiras"},
}

# ==================== HELPER FUNCTIONS ====================
def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "")
        if not unicodedata.combining(ch)
    )

def parse_short_date(date_str: str, ref_date):
    if not date_str:
        return None
    s = date_str.strip().replace(',', '')
    s = re.sub(r'\s+\d{4}$', '', s).strip()

    for fmt in ("%b %d", "%d %b", "%B %d", "%d %B"):
        try:
            dt = datetime.strptime(s, fmt)
            dt = dt.replace(year=ref_date.year)
            delta = (dt.date() - ref_date).days
            if delta < -180:
                dt = dt.replace(year=ref_date.year + 1)
            elif delta > 180:
                dt = dt.replace(year=ref_date.year - 1)
            return dt.date()
        except ValueError:
            continue
    return None

def is_within_time_range(dt: datetime, ref: datetime) -> bool:
    start = ref - timedelta(hours=TIME_RANGE_HOURS_BEFORE)
    end = ref + timedelta(hours=TIME_RANGE_HOURS_AFTER)
    return start <= dt <= end

def is_youth_or_women(matchup: str, league: str) -> bool:
    combined = f"{matchup} {league}".lower()
    women_keywords = [
        "women", "womens", "women's", "woman", "female", "frauen", "damen", "weiblich",
        "donne", "femminile", "mujeres", "femenino", "femenina", "femmes", "féminin",
        "féminine", "mulheres", "feminino", "vrouwen", "női", "kadın", "w/serie"
    ]
    youth_keywords = [
        "youth", "junior", "academy", "reserves", "reserve", "ii", "zweite", "second team",
        "sub", "u-", "under", "jugend", "juniorer", "giovanili", "primavera", "cantera",
        "filial", "jeunes", "espoirs", "jong", "beloften", "greek super"
    ]
    for kw in women_keywords + youth_keywords:
        if kw in combined:
            return True
    return False

def normalize_league(league: str) -> str:
    league_lower = strip_accents(league or "").lower()
    if "major league soccer" in league_lower or re.search(r'\bmls\b', league_lower):
        return "MLS"
    if "fa cup" in league_lower:
        return "FA Cup"
    if "carabao cup" in league_lower or "league cup" in league_lower:
        return "Carabao Cup"
    if "premier league" in league_lower:
        return "Premier League"
    if "english championship" in league_lower or "championship" in league_lower:
        return "English Championship"
    if "serie a" in league_lower and "brazil" not in league_lower and "brazilian" not in league_lower:
        return "Serie A"
    if "brazilian" in league_lower or "brazil" in league_lower:
        return "Brazilian Série A"
    if "argentine" in league_lower or "argentina" in league_lower:
        return "Argentinean Primera División"
    if "la liga" in league_lower or "primera" in league_lower and 2 not in league_lower:
        return "La Liga"
    if "bundesliga" in league_lower:
        return "Bundesliga"
    if "ligue 1" in league_lower:
        return "Ligue 1"
    if "champions league" in league_lower and "afc" not in league_lower and "elite" not in league_lower:
        return "UEFA Champions League"
    if "europa league" in league_lower:
        return "UEFA Europa League"
    if "conference league" in league_lower:
        return "UEFA Europa Conference League"
    if "nations league" in league_lower:
        return "UEFA Nations League"
    if "european championship" in league_lower or "euro" in league_lower:
        return "UEFA European Championship"
    if "world cup" in league_lower:
        return "FIFA World Cup"
    if "friendly" in league_lower:
        return "International Friendlies"
    if "champions league" in league_lower and "uefa" not in league_lower and "2" not in league_lower:
        return "AFC Champions League Elite"
    if "intercontinental cup" in league_lower:
        return "FIFA Intercontinental Cup"
    return re.sub(r'\s+', ' ', (league or "").strip())

# ==================== TEAM NAME MAPPING ====================
TEAM_NAME_MAPPING = {
    # Premier League
    "manchester united": "Manchester United", "man utd": "Manchester United", "man united": "Manchester United",
    "manchester city": "Manchester City", "man city": "Manchester City",
    "arsenal": "Arsenal", "chelsea": "Chelsea", "liverpool": "Liverpool", "tottenham hotspur": "Tottenham Hotspur",
    "tottenham": "Tottenham Hotspur", "spurs": "Tottenham Hotspur", "aston villa": "Aston Villa",
    "newcastle united": "Newcastle United", "newcastle": "Newcastle United", "west ham united": "West Ham United",
    "west ham": "West Ham United", "everton": "Everton", "fulham": "Fulham", "crystal palace": "Crystal Palace",
    "brighton & hove albion": "Brighton", "brighton": "Brighton", "brentford": "Brentford", "leeds united": "Leeds United",
    "wolverhampton wanderers": "Wolverhampton Wanderers", "wolves": "Wolverhampton Wanderers",
    "nottingham forest": "Nottingham Forest", "sunderland": "Sunderland", "leicester city": "Leicester City",
    "southampton": "Southampton", "burnley": "Burnley", "ipswich town": "Ipswich Town",

    # La Liga
    "real madrid": "Real Madrid", "madrid": "Real Madrid", "fc barcelona": "Barcelona", "barcelona": "Barcelona",
    "atletico madrid": "Atletico Madrid", "atletico": "Atletico Madrid",
    "real sociedad": "Real Sociedad", "real betis": "Real Betis", "athletic bilbao": "Athletic Bilbao",
    "valencia": "Valencia", "villarreal": "Villarreal", "sevilla": "Sevilla", "getafe": "Getafe",
    "espanyol": "Espanyol", "osasuna": "Osasuna", "rayo vallecano": "Rayo Vallecano", "girona": "Girona",
    "deportivo a coruna": "Deportivo", "deportivo la coruna": "Deportivo", "deportivo": "Deportivo",

    # Serie A
    "ac milan": "AC Milan", "milan": "AC Milan", "inter milan": "Inter Milan", "inter": "Inter Milan",
    "juventus": "Juventus", "juve": "Juventus", "napoli": "Napoli", "roma": "Roma", "as roma": "Roma",
    "lazio": "Lazio", "atalanta": "Atalanta", "fiorentina": "Fiorentina", "torino": "Torino", "bologna": "Bologna",

    # Bundesliga
    "bayern munich": "Bayern Munich", "bayern": "Bayern Munich",
    "borussia dortmund": "Borussia Dortmund", "dortmund": "Borussia Dortmund", "bayer leverkusen": "Bayer Leverkusen",
    "rb leipzig": "RB Leipzig", "eintracht frankfurt": "Eintracht Frankfurt", "vfb stuttgart": "VfB Stuttgart",

    # Ligue 1
    "psg": "Paris Saint-Germain", "paris saint-germain": "Paris Saint-Germain", "marseille": "Marseille",
    "lyon": "Lyon", "monaco": "Monaco", "lille": "Lille", "nice": "Nice", "rennes": "Rennes",

    # Argentina
    "rosario central": "Rosario Central",
    "boca juniors": "Boca Juniors",
    "river plate": "River Plate",
}

def normalize_team_name(name: str) -> str:
    if not name:
        return name
    cleaned_orig = re.sub(r'\s+', ' ', name).strip()
    name_lower = strip_accents(cleaned_orig).lower()
    name_lower = re.sub(r'\b(fc|sc|as|us|ac|ssc|sv|tsv|vfl|cf|cd|ca|club)\b', ' ', name_lower)
    name_lower = re.sub(r'[^\w\s]', ' ', name_lower)
    name_lower = re.sub(r'\s+', ' ', name_lower).strip()

    best_match = cleaned_orig
    best_len = 0
    for key, canonical in TEAM_NAME_MAPPING.items():
        norm_key = strip_accents(key).lower().strip()
        if re.search(rf'(?:^|\b){re.escape(norm_key)}(?:$|\b)', name_lower) and len(norm_key) > best_len:
            best_len = len(norm_key)
            best_match = canonical
    return best_match

def normalize_matchup(matchup: str):
    matchup = re.sub(r'\s+', ' ', (matchup or "")).strip()
    home = away = None
    if '@' in matchup:
        parts = [p.strip() for p in matchup.split('@')]
        if len(parts) == 2:
            away, home = parts
    elif re.search(r'\s+vs\s+', matchup, flags=re.IGNORECASE):
        parts = [p.strip() for p in re.split(r'\s+vs\s+', matchup, flags=re.IGNORECASE)]
        if len(parts) == 2:
            home, away = parts
    if not away or not home:
        return matchup
    away_norm = normalize_team_name(away)
    home_norm = normalize_team_name(home)
    return f"{home_norm} vs {away_norm}"

def is_match_allowed(league: str, matchup: str) -> bool:
    if league not in ALLOWED_LEAGUES:
        return False
    if league in {"International Friendlies", "Brazilian Série A", "Argentinean Primera División"}:
        return True
    allowed_teams = ALLOWED_TEAMS_PER_LEAGUE.get(league)
    if allowed_teams is None:
        return True
    matchup_lower = strip_accents(matchup or "").lower()
    return any(strip_accents(team).lower() in matchup_lower for team in allowed_teams)

def apply_custom_channels(matchup: str, channels: list) -> list:
    """Assigns custom channels from CUSTOM_TEAM_CHANNELS whenever a matching team plays."""
    matchup_lower = strip_accents(matchup or "").lower()
    deduped = list(dict.fromkeys(channels or []))

    for team_key, rule in CUSTOM_TEAM_CHANNELS.items():
        if strip_accents(team_key).lower() in matchup_lower:
            custom_list = list(rule.get("channels", []))
            if rule.get("replace", True):
                return custom_list
            merged = list(custom_list)
            for ch in deduped:
                if ch not in merged:
                    merged.append(ch)
            return merged

    return deduped

# ==================== LIVESPORTSONTV CONFIG (FOOTBALL ONLY) ====================
LEAGUES_CONFIG = {
    "Premier League": {"url": "https://www.livesportsontv.com/league/premier-league", "teams": PREMIER_LEAGUE_TEAMS},
    "Serie A": {"url": "https://www.livesportsontv.com/league/serie-a", "teams": {"inter milan", "ac milan", "napoli", "juventus", "roma", "atalanta", "lazio"}},
    "La Liga": {"url": "https://www.livesoccertv.com/competitions/spain/primera-division/", "teams": {"barcelona", "real madrid", "atletico madrid"}},
    "Bundesliga": {"url": "https://www.livesportsontv.com/league/bundesliga-5", "teams": {"bayern", "borussia dortmund", "bayer leverkusen"}},
    "Ligue 1": {"url": "https://www.livesportsontv.com/league/ligue-1-3", "teams": {"psg", "marseille"}},
    "UEFA Champions League": {"url": "https://www.livesportsontv.com/league/uefa-champions-league", "teams": None},
    "UEFA Europa League": {"url": "https://www.livesportsontv.com/league/uefa-europa-league", "teams": None},
    "UEFA Europa Conference League": {"url": "https://www.livesportsontv.com/league/uefa-conference-league", "teams": None},
    "UEFA European Championship": {"url": "https://www.livesportsontv.com/league/uefa-european-championship", "teams": None},
    "FIFA World Cup": {"url": "https://www.livesportsontv.com/league/world-cup-5", "teams": None},
    "UEFA Nations League": {"url": "https://www.livesportsontv.com/league/uefa-nations-league", "teams": None},
    "International Friendlies": {"url": "https://www.livesportsontv.com/league/international-friendly-2", "teams": None},
    "FA Cup": {"url": "https://www.livesportsontv.com/league/fa-cup", "teams": None, "custom_filter": "premier_league_only"},
    "Carabao Cup": {"url": "https://www.livesportsontv.com/league/league-cup", "teams": None, "custom_filter": "premier_league_only"},
    "MLS": {"url": "https://www.livesportsontv.com/league/mls", "teams": {"inter miami", "philadelphia union", "los angeles fc"}},
    "Copa do Brasil": {"url": "https://www.livesportsontv.com/league/copa-do-brasil", "teams": {"palmeiras", "santos"}},
    "FIFA Intercontinental Cup": {"url": "https://www.livesportsontv.com/league/intercontinental-cup", "teams": None},
}

EXTRACT_JS = r"""
() => {
    const output = [];
    const extractDate = (eventElement) => {
        const dateEl = eventElement.querySelector('[class*="FixtureItem_date" i], [class*="FixtureListByTime_date" i]');
        if (dateEl) {
            const t = (dateEl.textContent || '').trim();
            if (t) return t;
        }
        const MONTHS_ABBR = ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
        const MONTHS_FULL = ['january','february','march','april','may','june','july','august','september','october','november','december'];
        const allMonths = MONTHS_ABBR.concat(MONTHS_FULL);
        const candidates = eventElement.querySelectorAll('div, span');
        for (const el of candidates) {
            let t = (el.textContent || '').trim();
            if (!t || t.length > 25) continue;
            t = t.replace(/,?\s*\d{4}$/, '').trim();
            let month = null, day = null;
            const m1 = t.match(/^([A-Za-z]+)\s+(\d{1,2})$/);
            const m2 = t.match(/^(\d{1,2})\s+([A-Za-z]+)$/);
            if (m1) { month = m1[1].toLowerCase(); day = parseInt(m1[2]); }
            else if (m2) { day = parseInt(m2[1]); month = m2[2].toLowerCase(); }
            if (month && day && allMonths.includes(month)) return t;
        }
        return '';
    };

    const extractChannels = (eventElement) => {
        const channels = [];
        const seen = new Set();
        const add = (name) => {
            name = (name || '').replace(/\s+/g, ' ').trim();
            if (!name) return;
            const low = name.toLowerCase();
            if (['logo', 'image', 'icon', 'team logo', 'channel'].includes(low)) return;
            if (low.length < 2 || low.length > 80) return;
            if (seen.has(low)) return;
            seen.add(low);
            channels.push(name);
        };

        let chips = Array.from(eventElement.querySelectorAll('[class*="channelChip" i], [class*="ChannelChip"], [class*="channel-chip"]'));
        for (const el of chips) {
            let name = el.querySelector('[class*="channelChipText" i], [class*="ChannelChipText"]')?.textContent || '';
            if (!name) name = el.querySelector('img')?.getAttribute('alt') || el.textContent || '';
            add(name);
        }
        if (channels.length === 0) {
            const links = eventElement.querySelectorAll('a[href*="/channel/"]');
            for (const link of links) {
                add(link.textContent?.trim() || link.querySelector('img')?.getAttribute('alt')?.trim() || '');
            }
        }
        return channels;
    };

    const eventElements = document.querySelectorAll('[class*="FixtureItem_container__"]');
    for (const eventElement of eventElements) {
        const link = eventElement.querySelector('a[href*="/match/"]');
        const title = link?.getAttribute("aria-label")?.trim();
        const href = link?.getAttribute("href");
        const time = eventElement.querySelector('[class*="FixtureItem_time__"]')?.textContent?.trim() || "";
        const dateText = extractDate(eventElement);
        if (title && href && time) {
            output.push({ title, href, time, date: dateText, channels: extractChannels(eventElement) });
        }
    }
    return output;
}
"""

async def scrape_livesportsontv(ref_bd_time: datetime):
    all_games = []
    semaphore = asyncio.Semaphore(4)

    async def scrape_one(league_name, cfg):
        async with semaphore:
            return await scrape_league(league_name, cfg, ref_bd_time)

    tasks = [scrape_one(name, cfg) for name, cfg in LEAGUES_CONFIG.items()]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for result in results:
        if isinstance(result, list):
            all_games.extend(result)

    return all_games

async def scrape_league(league_name: str, cfg: dict, ref_bd_time: datetime):
    url = cfg["url"]
    team_filter = cfg.get("teams")
    games = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        context = await browser.new_context(
            locale="en-US", timezone_id="Asia/Makassar",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(2000)
            raw_events = await page.evaluate(EXTRACT_JS)

            for raw in raw_events:
                match = re.match(r'(\d{1,2}):(\d{2})\s*(AM|PM)', raw['time'], re.IGNORECASE)
                if not match:
                    continue
                hour, minute = int(match.group(1)), int(match.group(2))
                meridiem = match.group(3).upper()
                if meridiem == 'PM' and hour != 12:
                    hour += 12
                elif meridiem == 'AM' and hour == 12:
                    hour = 0

                event_date = parse_short_date(raw.get('date', ''), ref_bd_time.date())
                if not event_date:
                    continue

                page_dt = WITA_TZ.localize(datetime(event_date.year, event_date.month, event_date.day, hour, minute))
                bd_kickoff_dt = page_dt.astimezone(BANGLADESH_TZ)
                bd_start_dt = bd_kickoff_dt - timedelta(minutes=PRE_MATCH_EARLY_MINUTES)
                bd_end_dt = bd_kickoff_dt + timedelta(hours=MATCH_DURATION_HOURS, minutes=MATCH_DURATION_MINUTES)

                if not is_within_time_range(bd_kickoff_dt, ref_bd_time):
                    continue

                matchup = raw['title']
                if is_youth_or_women(matchup, league_name):
                    continue

                league_display = normalize_league(league_name)
                norm_matchup = normalize_matchup(matchup)

                if team_filter and not any(t.lower() in matchup.lower() for t in team_filter):
                    continue

                services = apply_custom_channels(norm_matchup, raw.get('channels', []))

                games.append({
                    "Date": bd_start_dt.strftime("%Y-%m-%d"),
                    "Start_Time": bd_start_dt.strftime("%H:%M"),
                    "End_Time": bd_end_dt.strftime("%H:%M"),
                    "League": league_display,
                    "Matchup": norm_matchup,
                    "Services": services
                })
        except Exception as e:
            print(f"Error scraping {league_name}: {e}")
        finally:
            await context.close()
            await browser.close()

    return games

# ==================== FOOTONSAT ====================
async def fetch_footonsat_data(ref_bd_time: datetime):
    all_matches = []
    async with aiohttp.ClientSession() as session:
        for url in FOOTONSAT_URLS:
            try:
                async with session.get(url, timeout=30) as resp:
                    if resp.status == 200:
                        text = await resp.text()
                        data = json.loads(text)
                        items = data.get("footonsat", [])
                        matches = parse_footonsat_items(items, ref_bd_time)
                        all_matches.extend(matches)
            except Exception as e:
                print(f"Error fetching {url}: {e}")
    return all_matches

def parse_footonsat_items(items, ref_bd_time):
    matches = []
    current_match = None
    current_channels = []

    def helper_append(match_obj, channels_list):
        try:
            dt_utc = pytz.utc.localize(datetime.strptime(f"{match_obj['date']} {match_obj['time']}", "%Y-%m-%d %H:%M"))
            bd_kickoff_dt = dt_utc.astimezone(BANGLADESH_TZ)
            bd_start_dt = bd_kickoff_dt - timedelta(minutes=PRE_MATCH_EARLY_MINUTES)
            bd_end_dt = bd_kickoff_dt + timedelta(hours=MATCH_DURATION_HOURS, minutes=MATCH_DURATION_MINUTES)

            if is_within_time_range(bd_kickoff_dt, ref_bd_time):
                league_raw = match_obj['compet'].strip()
                raw_match = match_obj['match'].strip()
                if not is_youth_or_women(raw_match, league_raw):
                    league = normalize_league(league_raw)
                    norm_matchup = normalize_matchup(raw_match)
                    if is_match_allowed(league, norm_matchup):
                        services = apply_custom_channels(norm_matchup, channels_list)
                        matches.append({
                            "Date": bd_start_dt.strftime("%Y-%m-%d"),
                            "Start_Time": bd_start_dt.strftime("%H:%M"),
                            "End_Time": bd_end_dt.strftime("%H:%M"),
                            "League": league,
                            "Matchup": norm_matchup,
                            "Services": services
                        })
        except Exception:
            pass

    for item in items:
        if "match" in item and "compet" in item:
            if current_match:
                helper_append(current_match, current_channels)
            current_match = item
            current_channels = []
        elif "channel" in item and current_match and item.get("related_to", "").strip() == current_match['match'].strip():
            ch_name = item['channel'].strip()
            ch_name = re.sub(r'[📺]', '', ch_name).strip()
            if ch_name:
                current_channels.append(ch_name)

    if current_match:
        helper_append(current_match, current_channels)

    return matches

# ==================== MAIN EXECUTION ====================
async def main():
    ref_bd_time = datetime.now(BANGLADESH_TZ)
    print(f"🚀 LiveSports & Footonsat Scraper Started (BD Time: {ref_bd_time.strftime('%Y-%m-%d %H:%M:%S')})")

    games_live = await scrape_livesportsontv(ref_bd_time)
    print(f"🏟️ Fetched from LiveSportsOnTV: {len(games_live)} matches")

    games_foot = await fetch_footonsat_data(ref_bd_time)
    print(f"🛰️ Fetched from Footonsat: {len(games_foot)} matches")

    unique = {}
    for g in games_live + games_foot:
        key = (g["Date"], g["Start_Time"], g["League"], g["Matchup"])
        if key not in unique:
            unique[key] = {
                "Date": g["Date"],
                "Start_Time": g["Start_Time"],
                "End_Time": g["End_Time"],
                "League": g["League"],
                "Matchup": g["Matchup"],
                "Services": apply_custom_channels(g["Matchup"], list(g["Services"]))
            }
        else:
            existing = set(unique[key]["Services"])
            new_services = [s for s in g["Services"] if s not in existing]
            if new_services:
                unique[key]["Services"].extend(new_services)
            unique[key]["Services"] = apply_custom_channels(unique[key]["Matchup"], unique[key]["Services"])

    final = list(unique.values())
    final.sort(key=lambda x: (x["Date"], x["Start_Time"]))

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2, ensure_ascii=False)

    print(f"🎉 Saved {len(final)} football matches to: {OUTPUT_FILE}")

if __name__ == "__main__":
    asyncio.run(main())
