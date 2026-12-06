from datetime import date
from .llm import chat_json, SMART
from .panel import num

WEIGHTS = {"demand": 0.35, "panel": 0.40, "market": 0.25}


def verdict(s):
    return "GO" if s >= 70 else ("PIVOT" if s >= 45 else "STOP")


def cell(x):
    return str(x if x is not None else "").replace("|", "/").replace("\n", " ")


def as_list(x):
    return x if isinstance(x, list) else ([x] if x else [])


async def build_report(idea, research, sim, panel):
    demand, pscore, market = num(sim.get("demand_score")), panel["panel_score"], num(research.get("market_score"))
    raw = round(WEIGHTS["demand"] * demand + WEIGHTS["panel"] * pscore + WEIGHTS["market"] * market)
    score = min(raw, 45) if panel["ruin_flag"] else raw
    v = verdict(score)
    real = research.get("real") or {}
    comps = real.get("competitors")

    judges_txt = "\n".join(f"{j['name']}: {j['score']} ({j.get('vote')}) - {j.get('advice')}" for j in panel["judges"])
    w = await chat_json([{"role": "user", "content": f"""Write the final verdict for a founder. The numbers are final; do not change them.
Idea: {idea['idea']}
Overall {score}/100, verdict {v}. Demand {demand}, panel {pscore}, market {market}.
Verified data: {research.get('facts', '')[:3000]}
Customer objections: {sim.get('top_objections')}
Panel: {judges_txt}
Ruin risks: {panel['ruin_reasons']}
Market red flags: {research.get('red_flags')}
Return JSON: {{"summary":"3-4 plain sentences","why":["3-5 reasons"],"riskiest_assumption":"...",
"next_steps":[{{"test":"cheap real-world test","cost":"time and money in INR","pass_signal":"result that means continue"}}],
"pivots":["2-3 stronger versions of the idea, if any"]}}
Give 3-5 next_steps, each doable in under 2 weeks."""}], model=SMART, temperature=0.5, max_tokens=2500)

    steps = [s for s in as_list(w.get("next_steps")) if isinstance(s, dict)]
    objections = as_list(sim.get("top_objections"))

    L = []
    a = L.append
    a(f"# Idea Reality Check: {idea['idea'][:90]}")
    a(f"*{date.today():%d %b %Y} · Simulation: {sim.get('engine')} · Research: "
      f"{'web-grounded' if research.get('grounded') else 'model knowledge only'}*\n")
    a(f"## Verdict: {v} ({score}/100)\n")
    if panel["ruin_flag"]:
        a("> Score capped at 45 because an advisor flagged a risk that could ruin the founder.\n")
    a(str(w.get("summary", "")) + "\n")
    a("| Part | Score | Weight |\n|---|---|---|")
    a(f"| Customer demand (simulation) | {demand} | 35% |")
    a(f"| Advisor panel | {pscore} | 40% |")
    a(f"| Market and competition | {market} | 25% |")

    a("\n## Why this verdict")
    L += [f"- {cell(x)}" for x in as_list(w.get("why"))]
    a(f"\n**Riskiest assumption:** {w.get('riskiest_assumption', '')}")

    a("\n## Customer reality check")
    a(f"- Average interest: **{sim.get('avg_interest')}/10**")
    a(f"- Would pay: **{sim.get('pay_rate')}%**")
    a(f"- Strongest segment: {sim.get('best_segment')}")
    a(f"- Weakest segment: {sim.get('worst_segment')}")
    a(f"- Price insight: {sim.get('price_insight')}")
    a("\n**Top objections**")
    L += [f"{i}. {o}" for i, o in enumerate(objections, 1)]
    a("\n**What simulated customers said**")
    L += [f"> {q}\n" for q in as_list(sim.get("quotes"))]

    vt = panel["votes"]
    a(f"\n## Advisor panel\nVotes: GO {vt['GO']} · PIVOT {vt['PIVOT']} · STOP {vt['STOP']}\n")
    a("| Advisor | Area | Round 1 | Final | Vote |\n|---|---|---|---|---|")
    for j in panel["judges"]:
        a(f"| {j['name']} | {j['pillar']} | {j.get('round1_score')} | {j['score']} | {cell(j.get('vote'))} |")
    for j in panel["judges"]:
        a(f"\n### {j['name']} ({j['score']}/100)")
        a(f"**Strengths:** {cell('; '.join(map(str, j.get('strengths', []))))}  ")
        a(f"**Concerns:** {cell('; '.join(map(str, j.get('concerns', []))))}  ")
        if j.get("debate_point"):
            a(f"**In the debate:** {cell(j['debate_point'])}  ")
        a(f"**Advice:** {cell(j.get('advice', ''))}")

    a("\n## Next steps: test before you build")
    a("| Test | Cost | Continue if |\n|---|---|---|")
    for s in steps:
        a(f"| {cell(s.get('test'))} | {cell(s.get('cost'))} | {cell(s.get('pass_signal'))} |")
    pivots = as_list(w.get("pivots"))
    if pivots:
        a("\n## Stronger versions to consider")
        L += [f"- {cell(p)}" for p in pivots]

    if real.get("enabled"):
        a("\n## Real-world check (verified data)")
        loc = real.get("location")
        if loc:
            a(f"- Location checked: [{cell(loc['name'])}]({loc['osm_url']})")
        pop = real.get("population")
        if pop:
            a(f"- Population: **{pop['population']:,}** ([Wikidata, {pop['year']}]({pop['source']}))")
        if comps is not None:
            a(f"- Same-type businesses on the map within {real.get('radius_km')} km: **{len(comps)}**")
            if comps:
                a("\n| Business | Type | Distance | Address | Contact |\n|---|---|---|---|---|")
                for c in comps[:15]:
                    contact = c["phone"] or (f"[website]({c['website']})" if c["website"] else "")
                    a(f"| [{cell(c['name'])}]({c['map']}) | {cell(c['category'])} | {c['distance_km']} km "
                      f"| {cell(c['address'] or '-')} | {cell(contact or '-')} |")
            a("\n> Map data comes from OpenStreetMap volunteers. Many small Indian shops aren't mapped, "
              "so treat this as the minimum number of competitors, not the full count.")
        news = real.get("news")
        if news:
            a("\n**Recent news**")
            L += [f"- {n['date'][:4]}-{n['date'][4:6]}-{n['date'][6:8]} · [{cell(n['title'])}]({n['url']}) ({n['source']})"
                  for n in news[:8]]
        if real.get("errors"):
            a(f"\n*Some checks didn't complete: {cell('; '.join(real['errors']))}*")

    a("\n## Appendix: market research\n")
    a(research["brief"])
    a("\n---\n*This report is an AI simulation combined with public data. Simulated customers and advisors are AI "
      "estimates. Map data © OpenStreetMap contributors (ODbL). News via GDELT. Population via Wikidata. "
      "Use the next steps to test with real people before spending serious money.*")

    return {
        "score": score, "verdict": v, "summary": str(w.get("summary", "")),
        "parts": {"demand": demand, "panel": pscore, "market": market},
        "pay_rate": sim.get("pay_rate"),
        "judges": [{"name": j["name"], "score": j["score"], "vote": j.get("vote")} for j in panel["judges"]],
        "top_objections": [str(o) for o in objections[:5]],
        "next_test": steps[0] if steps else None,
        "competitors_count": len(comps) if comps is not None else None,
        "radius_km": real.get("radius_km"),
        "markdown": "\n".join(L),
    }
