# Web App - agente + frontend (capitolo 13)

Un **unico servizio** che, in linea con il capitolo 13:

- espone il team di agenti come **API REST** con **AgentOS** (`agent_finance.py`);
- serve anche la **web app** (interfaccia stile Claude) sulla *stessa origine*.

Niente proxy, niente CORS da gestire nel browser: la pagina chiama direttamente
`POST /teams/{team_id}/runs` e riceve lo **streaming** dei token (Server-Sent Events).

**Caratteristiche della UI**
- Streaming dei token in tempo reale.
- Rendering Markdown delle risposte.
- Selettore di **3 utenti** (email) → `user_id` diverso per ognuno.
- **Nuova chat**: genera un nuovo `session_id` (cambiare utente avvia una nuova chat).

## Struttura

| File | Ruolo |
|---|---|
| `agent_finance.py` | **Backend**: AgentOS (team + agenti) **e** serve la UI su `/app` |
| `static/index.html` | Pagina della web app |
| `static/style.css` | Stile (tema chiaro, accento terracotta) |
| `static/app.js` | Streaming SSE, selettore utente, gestione sessione |
| `requirements.txt` | Dipendenze |
| `railway.json` | Comando di avvio per Railway |
| `.env.example` | `OPENAI_API_KEY`, `USER_IDS` |

## Endpoint utili

| URL | Cosa |
|---|---|
| `/app` | La web app (la pagina della chat) |
| `/docs` | Swagger UI delle API (generata da FastAPI) |
| `/teams/team1/runs` | Endpoint di esecuzione del team (usato dalla UI) |
| `/ui-config` | Le 3 email + l'id del team (letti dalla UI) |

## Avvio in locale

```bash
pip install -r requirements.txt
copy .env.example .env        # poi inserisci la tua OPENAI_API_KEY (Windows: copy; bash: cp)
uvicorn agent_finance:app --port 8010
```

Poi apri **http://localhost:8010/app**

In alternativa, in stile capitolo 13 (auto-reload, porta AgentOS di default 7777):

```bash
python agent_finance.py
# → http://localhost:7777/app
```

> Se la porta scelta dà `WinError 10013` su Windows (porta riservata), usane un'altra
> (es. `--port 8088`) e apri `http://localhost:<porta>/app`.

## Deploy su Railway

1. Porta la cartella in un repo GitHub e imposta la *Root Directory* del servizio su `book/web_app`.
2. Railway rileva Python, legge `requirements.txt` e usa lo `startCommand` di `railway.json`
   (`uvicorn agent_finance:app --host 0.0.0.0 --port $PORT`).
3. In **Variables** imposta:
   - `OPENAI_API_KEY` → la tua chiave
   - `USER_IDS` → es. `mario.rossi@example.com,laura.bianchi@example.com,giulia.verdi@example.com`
4. La web app sarà su `https://<tuo-servizio>.up.railway.app/app` (HTTPS).

## Nota sulla memoria

Il `Team` in `agent_finance.py` non ha un `db=`, quindi le conversazioni **non** vengono
persistite tra i turni: `user_id` e `session_id` vengono inviati correttamente, ma per far
"ricordare" l'agente serve aggiungere un database al team (cap. 7), es. `SqliteDb`/`PostgresDb`.
