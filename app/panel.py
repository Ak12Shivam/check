import asyncio
from .llm import chat_json, SMART
from .research import idea_text

JUDGES = [
    {"id": "customer", "name": "Customer Advocate", "pillar": "Customer needs",
     "question": "Do real customers feel this pain strongly enough to switch?", "weight": 1.3},
    {"id": "competitor", "name": "Competitor Analyst", "pillar": "Competition",
     "question": "Who already solves this, and why would customers leave them?", "weight": 1.0},
    {"id": "demand", "name": "Demand Forecaster", "pillar": "Demand and growth",
     "question": "How many people want this, and will it grow?", "weight": 1.1},
    {"id": "pricing", "name": "Pricing Analyst", "pillar": "Pricing and sales",
     "question": "Will people pay enough to make a profit, and how do we close them?", "weight": 1.2},
    {"id": "marketing", "name": "Growth Marketer", "pillar": "Marketing",
     "question": "Where will customers come from, and at what cost per customer?", "weight": 1.0},
    {"id": "legal", "name": "Legal and Regulatory Advisor", "pillar": "Regulation",
     "question": "Which licences, rules or legal risks in India could block or slow this?", "weight": 0.8},
    {"id": "investor", "name": "Investor and Risk Advisor", "pillar": "Money and risk",
     "question": "What does this do to cash and risk? Could it ruin the founder?", "weight": 1.2, "guard": True},
]
MIN_JUDGES = 4

SCHEMA = ('{"score":0-100,"vote":"GO|PIVOT|STOP","strengths":["..."],"concerns":["..."],'
          '"ruin_risk":true/false,"ruin_reason":"... or empty","advice":"one concrete action",'
          '"debate_point":"round 2 only: your reply to the panelist you disagree with most"}')


def num(x, default=50):
    try:
        return max(0, min(100, int(float(x))))
    except Exception:
        return default


def evidence(idea, research, sim):
    return f"""BUSINESS IDEA
{idea_text(idea)}

VERIFIED REAL-WORLD DATA
{research.get('facts', '')}

MARKET RESEARCH (market score {research.get('market_score')}/100, competition {research.get('competition_level')})
{research.get('market_summary', '')}
Red flags: {research.get('red_flags', [])}

CUSTOMER SIMULATION ({sim.get('engine')} engine, {sim.get('respondents', '?')} customers)
Demand score {sim.get('demand_score')}/100, average interest {sim.get('avg_interest')}/10, {sim.get('pay_rate')}% would pay
Top objections: {sim.get('top_objections')}
Best segment: {sim.get('best_segment')} | Weakest segment: {sim.get('worst_segment')}
Price insight: {sim.get('price_insight')}"""


async def ask(judge, ev, extra=""):
    system = (f"You are the {judge['name']} on a startup judging panel. Your area: {judge['pillar']}. "
              f"The question you own: {judge['question']} Judge only from the evidence given. "
              f"Be direct and specific. A score of 50 means an average idea that needs big changes.")
    if judge.get("guard"):
        system += (" You protect the founder's downside: set ruin_risk true if this could plausibly "
                   "wipe out their savings or put them in serious debt.")
    out = await chat_json([{"role": "system", "content": system},
                           {"role": "user", "content": f"{ev}\n\n{extra}\nReturn JSON only: {SCHEMA}"}],
                          model=SMART, temperature=0.6, max_tokens=1200)
    result = {**out, **judge}                 # advisor identity always wins over model output
    result["score"] = num(out.get("score"))
    for k in ("strengths", "concerns"):
        if not isinstance(result.get(k), list):
            result[k] = [str(result.get(k))] if result.get(k) else []
    return result


async def run_panel(idea, research, sim, on_progress):
    ev = evidence(idea, research, sim)
    first = await asyncio.gather(*(ask(j, ev) for j in JUDGES), return_exceptions=True)
    r1 = [r for r in first if isinstance(r, dict)]
    if len(r1) < MIN_JUDGES:
        errors = [str(r) for r in first if not isinstance(r, dict)]
        raise RuntimeError(f"Only {len(r1)} of {len(JUDGES)} advisors answered. "
                           f"The AI providers may be busy; try again. ({'; '.join(errors)[:300]})")

    on_progress("Judging panel round 2 (debate)", 72)
    table = "\n".join(f"- {j['name']}: {j['score']}/100, {j.get('vote')}. "
                      f"Concerns: {'; '.join(map(str, j.get('concerns', [])[:2]))}" for j in r1)
    scores = [j["score"] for j in r1]
    push = ("The panel is agreeing too easily. Before scoring, name the single weakest assumption "
            "everyone missed and let it affect your score.") if max(scores) - min(scores) < 15 else ""

    async def debate(prev):
        judge = next(j for j in JUDGES if j["id"] == prev["id"])
        extra = (f"ROUND 1 SCORES FROM THE PANEL\n{table}\n\nYour round 1 score was {prev['score']}. "
                 f"Reply to the panelist you most disagree with, then give your FINAL score. "
                 f"Change your score only if an argument actually convinced you. {push}")
        r = await ask(judge, ev, extra)
        r["round1_score"] = prev["score"]
        return r

    second = await asyncio.gather(*(debate(j) for j in r1), return_exceptions=True)
    r2 = [b if isinstance(b, dict) else {**a, "round1_score": a["score"]} for a, b in zip(r1, second)]

    total_w = sum(j["weight"] for j in r2)
    ruin = [j for j in r2 if str(j.get("ruin_risk")).lower() in ("true", "yes")]
    return {
        "panel_score": round(sum(j["score"] * j["weight"] for j in r2) / total_w),
        "judges": r2,
        "votes": {v: sum(1 for j in r2 if str(j.get("vote", "")).upper() == v) for v in ("GO", "PIVOT", "STOP")},
        "ruin_flag": bool(ruin),
        "ruin_reasons": [f"{j['name']}: {j.get('ruin_reason')}" for j in ruin],
    }
