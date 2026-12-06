# Idea Reality Check

Enter a business idea and get a scored GO / PIVOT / STOP report from:
1. Real-world data (OpenStreetMap, Wikidata, GDELT news)
2. Web-grounded market research
3. A simulated customer panel
4. 7 AI advisors debating in 2 rounds

## Folder layout (keep exactly this structure)
    idea-reality-check/
    ├── docker-compose.yml
    ├── Dockerfile
    ├── requirements.txt
    ├── .env.example
    ├── README.md
    ├── app/
    │   ├── __init__.py
    │   ├── llm.py
    │   ├── store.py
    │   ├── realdata.py
    │   ├── research.py
    │   ├── simulation.py
    │   ├── panel.py
    │   ├── report.py
    │   └── main.py
    └── static/
        └── index.html

## Run with Docker
    cp .env.example .env      # then edit LLM_API_KEY and CONTACT_EMAIL
    mkdir -p data
    docker compose up -d --build
    open http://localhost:8000

## Run without Docker (Python 3.11+)
    pip install -r requirements.txt
    # in .env set LLM_BASE_URL=http://localhost:3001/v1 and DB_PATH=./data/jobs.db
    uvicorn app.main:app --port 8000

## Check health
    curl http://localhost:8000/api/health

## Test the real-world data step alone
    docker compose exec orchestrator python -c "
    import asyncio; from app import realdata
    rd = asyncio.run(realdata.collect('Idea: tiffin delivery for office workers. Location: Sector 62, Noida, India'))
    print(realdata.as_markdown(rd))"

## Logs
    docker compose logs -f orchestrator

## Troubleshooting
- Many 429 errors: lower LLM_CONCURRENCY to 2 and SIM_PERSONAS to 16.
- Research says "model knowledge only": add a Google key in FreeLLMAPI.
- No competitors found: OpenStreetMap coverage is incomplete in many Indian areas.
- "Only N of 7 advisors answered": the free AI providers were busy; try again later.

## Notes
- Public Nominatim/Overpass servers are for light use. For regular paid traffic,
  self-host them (India extract from Geofabrik) and change the URLs in .env.
- The MiroFish adapter in app/simulation.py is a placeholder (SIM_MODE=lite works now).

Map data (c) OpenStreetMap contributors (ODbL). News via GDELT. Population via Wikidata.
