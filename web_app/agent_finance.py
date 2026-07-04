import os
from pathlib import Path
from agno.team import Team
from agno.agent import Agent
from agno.models.openai import OpenAIResponses
from agno.tools.hackernews import HackerNewsTools
from agno.tools.yfinance import YFinanceTools
from agno.os import AgentOS
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv

LOCAL = True
# In locale carica la chiave da un file .env. In produzione (Railway) la chiave
# arriva dalle variabili d'ambiente della piattaforma: load_dotenv è innocuo se non c'è .env.
if LOCAL: load_dotenv()

news_agent = Agent(
    id="news_agent",
    name="News Agent",
    role="Get trending tech news from HackerNews",
    tools=[HackerNewsTools()]
)

finance_agent = Agent(
    id="finance_agent",
    name="Finance Agent",
    role="Get stock prices and financial data",
    tools=[YFinanceTools()]
)
# read api key from env
api_key = os.getenv("OPENAI_API_KEY")

team = Team(
    id="team1",
    name="Research Team",
    members=[news_agent, finance_agent],
    model=OpenAIResponses(id="gpt-4.1", api_key=api_key),
    instructions="Delegate to the appropriate agent based on the request.",
)

agent_os = AgentOS(teams=[team], agents=[news_agent, finance_agent])
app = agent_os.get_app()

# --- CORS: in produzione il frontend (anche esterno) deve poter chiamare l'API (cap. 13.2.3) ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Frontend integrato: la stessa app AgentOS serve anche la web app statica.
# Un solo servizio da avviare e da deployare (cap. 13). La UI vive su /app,
# parla con l'API sulla *stessa origine* (POST /teams/{team_id}/runs): niente
# proxy, niente CORS da configurare lato browser.
# ---------------------------------------------------------------------------
STATIC_DIR = Path(__file__).parent / "static"

# Le 3 email selezionabili nell'interfaccia (configurabili via env).
USER_IDS = [
    u.strip()
    for u in os.getenv(
        "USER_IDS",
        "mario.rossi@example.com,laura.bianchi@example.com,giulia.verdi@example.com",
    ).split(",")
    if u.strip()
]


@app.get("/ui-config")
async def ui_config():
    """Impostazioni per il frontend: le 3 email e l'id del team da interrogare."""
    return {"user_ids": USER_IDS, "team_id": team.id}


@app.get("/app")
async def web_app():
    """La pagina della web app (stile Claude)."""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    # Sviluppo: avvio con auto-reload (cap. 13.2.2). Default AgentOS: porta 7777.
    # In produzione: uvicorn agent_finance:app --host 0.0.0.0 --port $PORT
    agent_os.serve(app="agent_finance:app", reload=True)
