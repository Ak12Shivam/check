from .llm import chat, chat_json, SEARCH, SMART
from . import realdata


def idea_text(idea):
    return "\n".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in idea.items() if v)


async def build_seed(idea):
    txt = idea_text(idea)
    real = await realdata.collect(txt)
    facts = realdata.as_markdown(real)

    prompt = f"""You are a market research analyst. Research this business idea using web search.
{txt}

VERIFIED REAL-WORLD DATA (from OpenStreetMap, Wikidata and GDELT; treat as fact, use it):
{facts}

Write a factual research brief in Markdown with these sections:
1. Market overview (size, growth, trends in the target area, with numbers and years)
2. Target customers (segments, current behaviour, pain points)
3. Competitors (real ones, including the mapped businesses above: name, offer, price, weakness)
4. Pricing benchmarks
5. Regulations or barriers
6. Recent news or signals
Mark anything you are unsure about with (unverified). Never invent company names or addresses."""
    grounded = True
    try:
        brief = await chat([{"role": "user", "content": prompt}], model=SEARCH,
                           temperature=0.3, max_tokens=4000,
                           tools=[{"type": "function",
                                   "function": {"name": "google_search", "parameters": {}}}])
        if not brief:
            raise RuntimeError("empty search answer")
    except Exception:
        grounded = False
        brief = await chat([{"role": "user", "content": prompt +
                             "\n\nYou have no web access. Use your own knowledge and label it (from model knowledge)."}],
                           model=SMART, temperature=0.3, max_tokens=4000)

    market = await chat_json([{"role": "user", "content": f"""Rate the market for this idea.
Idea: {idea.get('idea')}
Verified data:
{facts}
Research brief:
{brief}

Return JSON: {{"market_score": 0-100 (size, growth, room vs competitors), "competition_level": "low|medium|high",
"biggest_competitor": "...", "market_summary": "2 sentences", "red_flags": ["..."]}}"""}])
    return {"brief": brief, "grounded": grounded, "real": real, "facts": facts, **market}
