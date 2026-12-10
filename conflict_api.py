"""
Live Conflict Data Integration
Sources: ACLED (Armed Conflict Location & Event Data) + UNHCR Population API
SA Home Affairs — Asylum Seeker Management System

ACLED API docs: https://apidocs.acleddata.com/
UNHCR API docs: https://data.unhcr.org/en/documentation
"""
import json
import os
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
import config

BASE_DIR    = os.path.dirname(__file__)
CACHE_FILE  = os.path.join(BASE_DIR, 'data', 'live_conflict_cache.json')
STATIC_FILE = os.path.join(BASE_DIR, 'data', 'countries.json')
CACHE_TTL_HOURS = 24  # Refresh every 24 hours

# Country ISO codes mapping
ISO_CODES = {
    'AF': 'AFG', 'SS': 'SSD', 'SO': 'SOM', 'SD': 'SDN',
    'ET': 'ETH', 'ER': 'ERI', 'KE': 'KEN', 'TZ': 'TZA',
    'UG': 'UGA', 'RW': 'RWA', 'BI': 'BDI', 'CD': 'COD',
    'ZW': 'ZWE', 'MZ': 'MOZ', 'MW': 'MWI', 'SY': 'SYR',
    'YE': 'YEM', 'PK': 'PAK', 'BD': 'BGD', 'NG': 'NGA',
    'CM': 'CMR', 'ZA': 'ZAF',
}

# ACLED country names (as they appear in the API)
ACLED_NAMES = {
    'AF': 'Afghanistan', 'SS': 'South Sudan', 'SO': 'Somalia',
    'SD': 'Sudan', 'ET': 'Ethiopia', 'ER': 'Eritrea',
    'KE': 'Kenya', 'TZ': 'Tanzania', 'UG': 'Uganda',
    'RW': 'Rwanda', 'BI': 'Burundi', 'CD': 'Democratic Republic of Congo',
    'ZW': 'Zimbabwe', 'MZ': 'Mozambique', 'MW': 'Malawi',
    'SY': 'Syria', 'YE': 'Yemen', 'PK': 'Pakistan',
    'BD': 'Bangladesh', 'NG': 'Nigeria', 'CM': 'Cameroon',
}


def _load_cache():
    """Load cached live data if it exists and is fresh."""
    if not os.path.exists(CACHE_FILE):
        return None
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        cached_at = datetime.fromisoformat(data.get('cached_at', '2000-01-01'))
        if datetime.now() - cached_at < timedelta(hours=CACHE_TTL_HOURS):
            return data
    except Exception:
        pass
    return None


def _save_cache(data):
    """Save live data to cache file."""
    data['cached_at'] = datetime.now().isoformat()
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


def fetch_acled_events(country_name, days_back=90):
    """
    Fetch recent conflict events from ACLED API.
    Returns event count and summary.
    """
    if not config.ACLED_CONFIGURED:
        return None, "ACLED API not configured"

    try:
        start_date = (datetime.now() - timedelta(days=days_back)).strftime('%Y-%m-%d')
        params = urllib.parse.urlencode({
            'key':      config.ACLED_KEY,
            'email':    config.ACLED_EMAIL,
            'country':  country_name,
            'event_date': start_date,
            'event_date_where': 'BETWEEN',
            'event_date_to': datetime.now().strftime('%Y-%m-%d'),
            'limit':    1000,
            'fields':   'event_type|fatalities|event_date|location',
        })
        url = f"https://api.acleddata.com/acled/read/?{params}"
        req = urllib.request.Request(url, headers={'User-Agent': 'SA-HomeAffairs/2.0'})
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())

        events = result.get('data', [])
        total_events   = len(events)
        total_fatalities = sum(int(e.get('fatalities', 0) or 0) for e in events)
        event_types    = {}
        for e in events:
            t = e.get('event_type', 'Unknown')
            event_types[t] = event_types.get(t, 0) + 1

        return {
            'total_events':    total_events,
            'total_fatalities':total_fatalities,
            'event_types':     event_types,
            'period_days':     days_back,
            'source':          'ACLED',
            'fetched_at':      datetime.now().isoformat(),
        }, None

    except Exception as e:
        return None, f"ACLED fetch error: {str(e)}"


def fetch_unhcr_population(iso3_code):
    """
    Fetch UNHCR refugee/displacement population for a country.
    """
    try:
        url = f"https://api.unhcr.org/population/v1/population/?limit=1&dataset=population&displayType=totals&countries={iso3_code}"
        req = urllib.request.Request(url, headers={'User-Agent': 'SA-HomeAffairs/2.0', 'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())

        items = result.get('items', [])
        if not items:
            return None, "No UNHCR data found"

        item = items[0]
        return {
            'refugees':    item.get('refugees', 0),
            'asylum_seekers': item.get('asylum_seekers', 0),
            'idps':        item.get('idp', 0),
            'year':        item.get('year', ''),
            'source':      'UNHCR',
        }, None
    except Exception as e:
        return None, f"UNHCR fetch error: {str(e)}"


def get_live_country_data(country_code):
    """
    Get enriched live data for a single country.
    Tries cache first, then live APIs, then falls back to static data.
    """
    cache = _load_cache() or {}
    country_cache = cache.get('countries', {}).get(country_code, {})

    # If cached and fresh, return it
    if country_cache.get('live_fetched_at'):
        cached_at = datetime.fromisoformat(country_cache['live_fetched_at'])
        if datetime.now() - cached_at < timedelta(hours=CACHE_TTL_HOURS):
            return country_cache

    # Load static baseline
    with open(STATIC_FILE, 'r', encoding='utf-8') as f:
        static = json.load(f)
    base = static['countries'].get(country_code, {}).copy()

    # Fetch ACLED data
    acled_name = ACLED_NAMES.get(country_code, base.get('name', ''))
    acled_data, acled_err = fetch_acled_events(acled_name)
    if acled_data:
        base['live_acled'] = acled_data
        # Auto-update conflict_active based on recent events
        if acled_data['total_events'] > 50:
            base['conflict_active'] = True
            base['live_conflict_events_90d'] = acled_data['total_events']
            base['live_fatalities_90d'] = acled_data['total_fatalities']

    # Fetch UNHCR data
    iso3 = ISO_CODES.get(country_code, '')
    if iso3:
        unhcr_data, unhcr_err = fetch_unhcr_population(iso3)
        if unhcr_data:
            base['live_unhcr'] = unhcr_data
            # UNHCR designation check — if >10k refugees, country is a major source
            if unhcr_data.get('refugees', 0) > 10000:
                base['unhcr_designated'] = True

    base['live_fetched_at'] = datetime.now().isoformat()
    base['apis_used'] = []
    if acled_data: base['apis_used'].append('ACLED')
    if 'live_unhcr' in base: base['apis_used'].append('UNHCR')

    # Save back to cache
    if 'countries' not in cache:
        cache['countries'] = {}
    cache['countries'][country_code] = base
    _save_cache(cache)

    return base


def refresh_all_countries():
    """
    Refresh live data for all tracked countries.
    Returns summary of results.
    """
    with open(STATIC_FILE, 'r', encoding='utf-8') as f:
        static = json.load(f)

    results = {'success': [], 'failed': [], 'timestamp': datetime.now().isoformat()}
    for code in static['countries']:
        try:
            get_live_country_data(code)
            results['success'].append(code)
        except Exception as e:
            results['failed'].append({'code': code, 'error': str(e)})
    return results


def get_conflict_summary():
    """
    Return a quick summary of global conflict status for the dashboard.
    Uses cached data or static fallback.
    """
    with open(STATIC_FILE, 'r', encoding='utf-8') as f:
        static = json.load(f)

    cache = _load_cache() or {}
    cached_countries = cache.get('countries', {})

    summary = {
        'critical_countries': [],
        'high_countries':     [],
        'total_watched':      len(static['countries']),
        'acled_enabled':      config.ACLED_CONFIGURED,
        'unhcr_enabled':      True,
        'last_refresh':       cache.get('cached_at', 'Never'),
    }

    for code, info in static['countries'].items():
        live = cached_countries.get(code, {})
        level = live.get('conflict_level', info.get('conflict_level', 'UNKNOWN'))
        if level == 'CRITICAL':
            summary['critical_countries'].append(live.get('name', info.get('name', code)))
        elif level == 'HIGH':
            summary['high_countries'].append(live.get('name', info.get('name', code)))

    return summary


if __name__ == '__main__':
    print("Testing conflict API...")
    summary = get_conflict_summary()
    print(f"Critical countries: {summary['critical_countries']}")
    print(f"ACLED configured: {summary['acled_enabled']}")
