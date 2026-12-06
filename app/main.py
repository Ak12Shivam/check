import os, uuid, json, asyncio, traceback
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import store
from .llm import KEY, BASE
from .research import build_seed
from .simulation import run_simulation
from .panel import run_panel
from .report import build_report

app = FastAPI(title="Idea Reality Check")
store.init()
_tasks = set()
_slots = asyncio.Semaphore(int(os.getenv("MAX_PARALLEL_CHECKS", "2")))


class Idea(BaseModel):
    idea: str
    problem: str = ""
    target_customer: str = ""
    price: str = ""
    location: str = "India"
    competitors_known: str = ""
    budget_and_team: str = ""
    success_goal: str = ""
    founder_lean: str = ""


async def pipeline(job_id, idea):
    def stage(text, pct=None):
        kw = {"stage": text}
        if pct is not None:
            kw["progress"] = pct
        store.update(job_id, **kw)

    stage("Waiting for a free slot", 1)
    async with _slots:
        try:
            stage("Checking real-world data and researching the market", 5)
            research = await build_seed(idea)
            stage("Simulating customers", 30)
            sim = await run_simulation(idea, research, stage)
            stage("Judging panel round 1", 60)
            panel = await run_panel(idea, research, sim, stage)
            stage("Writing the report", 85)
            report = await build_report(idea, research, sim, panel)
            store.update(job_id, status="done", stage="Done", progress=100, result=json.dumps(report))
        except Exception as e:
            traceback.print_exc()
            store.update(job_id, status="failed", error=str(e)[:500])


@app.get("/api/health")
def health():
    return {"ok": True, "llm_base_url": BASE, "llm_key_set": bool(KEY)}


@app.get("/api/stats")
def stats():
    return store.stats()


@app.get("/api/jobs")
def jobs():
    return store.list_jobs()


@app.post("/api/ideas")
async def submit(idea: Idea):
    if len(idea.idea.strip()) < 15:
        raise HTTPException(400, "Describe the idea in at least one full sentence.")
    job_id = uuid.uuid4().hex[:12]
    data = idea.model_dump()
    store.create(job_id, data)
    t = asyncio.create_task(pipeline(job_id, data))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = store.get(job_id)
    if not j:
        raise HTTPException(404, "Not found")
    j["idea"] = json.loads(j["idea"])
    j["result"] = json.loads(j["result"]) if j["result"] else None
    return j


app.mount("/", StaticFiles(directory="static", html=True), name="static")
