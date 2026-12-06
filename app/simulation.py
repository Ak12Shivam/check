import os, asyncio, statistics
from .llm import chat_json, FAST, SMART
from .research import idea_text

MODE = os.getenv("SIM_MODE", "lite")
N = int(os.getenv("SIM_PERSONAS", "24"))
MF_URL = os.getenv("MIROFISH_URL", "http://localhost:5001")


async def run_simulation(idea, research, on_progress):
    if MODE == "mirofish":
        try:
            return await run_mirofish(idea, research, on_progress)
        except Exception as e:
            on_progress(f"MiroFish failed ({e}), using lite simulation")
    return await run_lite(idea, research, on_progress)


async def run_lite(idea, research, on_progress):
    data = await chat_json([{"role": "user", "content": f"""Create {N} realistic potential customers for this idea.
Mix enthusiasts, sceptics, price-sensitive people and people loyal to competitors. Base them on the research.
{idea_text(idea)}
Research:
{research['brief'][:6000]}
Return JSON: {{"personas":[{{"name":"...","age":0,"city":"...","segment":"...","income":"...",
"current_solution":"...","personality":"one line"}}]}}"""}], model=SMART, temperature=0.9, max_tokens=6000)
    personas = [p for p in data.get("personas", []) if isinstance(p, dict)][:N]
    if not personas:
        raise RuntimeError("Could not create simulated customers")
    on_progress(f"Created {len(personas)} simulated customers, collecting reactions")

    async def react(p):
        try:
            r = await chat_json([
                {"role": "system", "content":
                 f"You are {p.get('name')}, {p.get('age')}, from {p.get('city')}. Segment: {p.get('segment')}. "
                 f"Income: {p.get('income')}. You currently use: {p.get('current_solution')}. "
                 f"Personality: {p.get('personality')}. Answer honestly as this person, not as a polite assistant. "
                 f"Most new products do not interest most people."},
                {"role": "user", "content": f"""Someone shows you this product:
{idea_text(idea)}
Return JSON: {{"interest":1-10,"would_pay":true/false,"max_price":"what you would really pay, or 0",
"main_objection":"...","what_would_convince_me":"...","quote":"one sentence in your own words"}}"""}],
                model=FAST, temperature=0.8, max_tokens=600)
            return {**p, **r}
        except Exception:
            return None

    results = [r for r in await asyncio.gather(*(react(p) for p in personas)) if r]
    if not results:
        raise RuntimeError("No customer reactions came back")

    def interest(r):
        try:
            return float(r.get("interest", 0))
        except Exception:
            return 0.0

    pay_rate = sum(1 for r in results if str(r.get("would_pay")).lower() in ("true", "yes")) / len(results)
    segs = {}
    for r in results:
        segs.setdefault(str(r.get("segment", "other")), []).append(interest(r))

    summary = await chat_json([{"role": "user", "content": f"""Summarise these simulated customer reactions.
{[{k: r.get(k) for k in ('segment', 'interest', 'would_pay', 'max_price', 'main_objection', 'what_would_convince_me')} for r in results]}
Return JSON: {{"top_objections":["max 5"],"best_segment":"...","worst_segment":"...",
"price_insight":"...","what_would_increase_demand":["..."]}}"""}], model=SMART)

    avg = statistics.mean(interest(r) for r in results)
    ranked = sorted(results, key=interest)
    pick = ranked[-3:][::-1] + ranked[:3]
    return {
        "engine": "lite",
        "demand_score": round(avg * 10 * 0.6 + pay_rate * 100 * 0.4),
        "avg_interest": round(avg, 1),
        "pay_rate": round(pay_rate * 100),
        "respondents": len(results),
        "segments": {s: round(statistics.mean(v), 1) for s, v in segs.items()},
        "quotes": [f"{r.get('name')} ({r.get('segment')}, interest {r.get('interest')}/10): {r.get('quote')}" for r in pick],
        **summary,
    }


async def run_mirofish(idea, research, on_progress):
    """MiroFish adapter placeholder.
    Fill in after checking backend/app/api/graph.py, simulation.py and report.py
    of your MiroFish-Offline install:
      1. POST seed (research['brief'] + idea) to the graph build endpoint, poll the task
      2. Start the simulation, poll run status
      3. Generate the report, download the markdown
      4. return await mirofish_to_scores(report_md)
    """
    raise NotImplementedError("MiroFish adapter not configured yet")


async def mirofish_to_scores(report_md):
    """Turn a MiroFish markdown report into the same shape as run_lite()."""
    s = await chat_json([{"role": "user", "content": f"""Read this market simulation report and extract numbers.
{report_md[:12000]}
Return JSON: {{"demand_score":0-100,"avg_interest":0-10,"pay_rate":0-100,"top_objections":["..."],
"best_segment":"...","worst_segment":"...","price_insight":"...","quotes":["..."],"what_would_increase_demand":["..."]}}"""}])
    return {"engine": "mirofish", **s}
