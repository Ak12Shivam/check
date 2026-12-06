import os, re, math, time, asyncio, datetime, httpx
from .llm import chat_json, SMART

UA = f"IdeaRealityCheck/1.0 ({os.getenv('CONTACT_EMAIL', 'admin@example.com')})"
NOMINATIM = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
OVERPASS = os.getenv("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
ENABLED = os.getenv("REAL_DATA", "on") == "on"

ALLOWED_KEYS = {"amenity", "shop", "office", "craft", "healthcare", "leisure", "tourism", "industrial"}
_SAFE = re.compile(r"^[a-z0-9_;]+$")
_nom_lock = asyncio.Lock()
_last_nom = [0.0]
_cache = {}


async def _get_json(url, params=None, timeout=30):
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": UA}, follow_redirects=True) as c:
        r = await c.get(url, params=params)
        r.raise_for_status()
        return r.json()


# ---------- 1. Location (Nominatim) ----------
async def geocode(place):
    key = ("geo", place.lower().strip())
    if key in _cache:
        return _cache[key]
    async with _nom_lock:                       # Nominatim policy: max 1 request/second
        wait = 1.1 - (time.time() - _last_nom[0])
        if wait > 0:
            await asyncio.sleep(wait)
        data = await _get_json(f"{NOMINATIM}/search", {
            "q": place, "format": "jsonv2", "limit": 1, "addressdetails": 1, "extratags": 1})
        _last_nom[0] = time.time()
    if not data:
        return None
    d = data[0]
    out = {
        "name": d.get("display_name"),
        "lat": float(d["lat"]), "lon": float(d["lon"]),
        "wikidata": (d.get("extratags") or {}).get("wikidata"),
        "osm_url": f"https://www.openstreetmap.org/{d.get('osm_type')}/{d.get('osm_id')}",
    }
    _cache[key] = out
    return out


# ---------- 2. Population (Wikidata) ----------
async def population(qid):
    if not qid:
        return None
    data = await _get_json(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")
    entity = next(iter(data.get("entities", {}).values()), {})
    best = None
    for c in entity.get("claims", {}).get("P1082", []):          # P1082 = population
        try:
            amount = int(float(c["mainsnak"]["datavalue"]["value"]["amount"]))
            q = c.get("qualifiers", {}).get("P585", [])           # P585 = point in time
            year = q[0]["datavalue"]["value"]["time"][1:5] if q else "0000"
            if best is None or year > best[1]:
                best = (amount, year)
        except Exception:
            continue
    if not best:
        return None
    return {"population": best[0], "year": best[1] if best[1] != "0000" else "unknown",
            "source": f"https://www.wikidata.org/wiki/{qid}"}


# ---------- 3. Real competitors nearby (Overpass) ----------
def _km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


def _address(t):
    parts = [t.get(k) for k in ("addr:housenumber", "addr:street", "addr:suburb",
                                "addr:city", "addr:postcode")]
    return ", ".join(p for p in parts if p)


async def nearby_businesses(lat, lon, tags, radius_m):
    safe = [(str(k), str(v)) for k, v in tags if k in ALLOWED_KEYS and _SAFE.match(str(v))][:4]
    if not safe:
        return []
    filters = "".join(f'nwr["{k}"="{v}"](around:{radius_m},{lat},{lon});' for k, v in safe)
    query = f"[out:json][timeout:25];({filters});out center 300;"
    async with httpx.AsyncClient(timeout=45, headers={"User-Agent": UA}, follow_redirects=True) as c:
        r = await c.post(OVERPASS, data={"data": query})
        r.raise_for_status()
        elements = r.json().get("elements", [])
    out = []
    for e in elements:
        t = e.get("tags", {})
        la = e.get("lat") or e.get("center", {}).get("lat")
        lo = e.get("lon") or e.get("center", {}).get("lon")
        if la is None or lo is None:
            continue
        category = next((f"{k}={t[k]}" for k, _ in safe if k in t), "")
        out.append({
            "name": t.get("name", "(no name on map)"),
            "category": category,
            "address": _address(t),
            "phone": t.get("phone") or t.get("contact:phone", ""),
            "website": t.get("website") or t.get("contact:website", ""),
            "distance_km": round(_km(lat, lon, la, lo), 2),
            "map": f"https://www.openstreetmap.org/{e['type']}/{e['id']}",
        })
    out.sort(key=lambda x: x["distance_km"])
    return out


# ---------- 4. Recent news (GDELT) ----------
async def recent_news(keywords, days=180):
    end = datetime.datetime.utcnow()
    start = end - datetime.timedelta(days=days)
    terms = " ".join(f'"{w}"' if " " in w else w for w in keywords)
    params = {"query": terms, "mode": "artlist", "format": "json", "maxrecords": 15,
              "sort": "datedesc",
              "startdatetime": start.strftime("%Y%m%d%H%M%S"),
              "enddatetime": end.strftime("%Y%m%d%H%M%S")}
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": UA}, follow_redirects=True) as c:
        r = await c.get(GDELT, params=params)
        r.raise_for_status()
        try:
            data = r.json()
        except Exception:                      # GDELT returns plain text on bad queries
            return []
    return [{"title": a.get("title"), "url": a.get("url"), "source": a.get("domain"),
             "date": (a.get("seendate") or "")[:8]} for a in data.get("articles", [])]


# ---------- Orchestration ----------
async def plan_checks(idea_txt):
    return await chat_json([{"role": "user", "content": f"""Plan real-world data checks for this business idea.
{idea_txt}
Return JSON: {{
 "is_local_business": true/false (true if customers must be physically near it),
 "place": "area to look up, specific as possible, e.g. 'Sector 62, Noida, India'",
 "radius_km": 1-20,
 "osm_tags": [["key","value"]] up to 4 OpenStreetMap tags for DIRECT competitors.
    Allowed keys: amenity, shop, office, craft, healthcare, leisure, tourism, industrial.
    Examples: ["amenity","restaurant"], ["shop","computer"], ["amenity","cafe"], ["shop","car_rental"].
 "news_keywords": ["2-4 short English keywords for news search"]
}}"""}], model=SMART, temperature=0.2, max_tokens=600)


def _radius_km(v):
    try:
        return max(1.0, min(20.0, float(str(v).split()[0])))
    except Exception:
        return 3.0


async def collect(idea_txt):
    """Returns real, verifiable data. Every step is independent: one failing doesn't stop the others."""
    if not ENABLED:
        return {"enabled": False}
    rd = {"enabled": True, "errors": []}
    try:
        plan = await plan_checks(idea_txt)
    except Exception as e:
        rd["errors"].append(f"planning: {e}")
        return rd
    rd["plan"] = plan

    try:
        rd["location"] = await geocode(plan.get("place", "")) if plan.get("place") else None
    except Exception as e:
        rd["errors"].append(f"location lookup: {e}")
        rd["location"] = None

    loc = rd["location"]
    tasks = {}
    if loc:
        tasks["population"] = population(loc.get("wikidata"))
        if plan.get("is_local_business") in (True, "true") and plan.get("osm_tags"):
            rd["radius_km"] = _radius_km(plan.get("radius_km", 3))
            tasks["competitors"] = nearby_businesses(loc["lat"], loc["lon"], plan["osm_tags"],
                                                     int(rd["radius_km"] * 1000))
    if plan.get("news_keywords"):
        tasks["news"] = recent_news(plan["news_keywords"][:4])

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    for name, res in zip(tasks.keys(), results):
        if isinstance(res, Exception):
            rd["errors"].append(f"{name}: {res}")
            rd[name] = None
        else:
            rd[name] = res
    return rd


def as_markdown(rd):
    """Short fact sheet that the AI agents receive as verified evidence."""
    if not rd.get("enabled"):
        return "Real-world data checks are turned off."
    lines = []
    loc = rd.get("location")
    if loc:
        lines.append(f"- Location: {loc['name']} ({loc['lat']:.4f}, {loc['lon']:.4f})")
    pop = rd.get("population")
    if pop:
        lines.append(f"- Population: {pop['population']:,} (Wikidata, {pop['year']})")
    comps = rd.get("competitors")
    if comps is not None:
        lines.append(f"- Businesses of the same type mapped within {rd.get('radius_km')} km: {len(comps)} "
                     f"(OpenStreetMap; the real number is usually higher because many shops aren't mapped)")
        for c in comps[:10]:
            lines.append(f"  - {c['name']} · {c['category']} · {c['distance_km']} km · "
                         f"{c['address'] or 'no address on map'}")
    news = rd.get("news")
    if news:
        lines.append("- Recent news headlines:")
        lines += [f"  - {n['date']} {n['source']}: {n['title']}" for n in news[:8]]
    if rd.get("errors"):
        lines.append(f"- Checks that failed: {'; '.join(rd['errors'])}")
    return "\n".join(lines) or "No real-world data found."
