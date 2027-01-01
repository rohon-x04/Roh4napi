"""Roh4nAPI-compatible Waifus API. Uses local SQLite; source archive had no DB/backend."""
from __future__ import annotations
import os, sqlite3, secrets, random
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
DB_PATH = Path(os.getenv("WAIFUS_DB_PATH") or (PROJECT_ROOT / "data" / "waifus.sqlite3"))
if not DATABASE_URL:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="Roh4nAPI Waifus", version="1.0.0",
              description="Waifu catalogue and CRUD API. New local database starts empty.")
mount_path = "/waifus"

def connect():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db

def execute(db, sql, params=()):
    if DATABASE_URL:
        sql = sql.replace("?", "%s")
    return db.execute(sql, params)

with connect() as db:
    execute(db, """CREATE TABLE IF NOT EXISTS waifus (
        waifu_id TEXT PRIMARY KEY, name TEXT NOT NULL, img_url TEXT NOT NULL,
        rarity TEXT NOT NULL DEFAULT '⚪ Common', event_tag TEXT NOT NULL DEFAULT 'Standard',
        source_message_id BIGINT NOT NULL DEFAULT 0, added_by TEXT NOT NULL DEFAULT ''
    )""")

class WaifuItem(BaseModel):
    name: str
    img_url: str
    rarity: str = "⚪ Common"
    event_tag: str = "Standard"
    source_message_id: int = 0
    added_by: str

class WaifuUpdateItem(BaseModel):
    img_url: Optional[str] = None
    rarity: Optional[str] = None
    event_tag: Optional[str] = None
    source_message_id: Optional[int] = None

def auth(x_api_key: str | None):
    expected = os.getenv("WAIFUS_API_KEY", "")
    if not expected:
        raise HTTPException(503, "Set WAIFUS_API_KEY to enable Waifus write operations")
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(403, "Invalid API key")

def serialize(row):
    d = dict(row)
    d["id"] = d["waifu_id"]
    return d

@app.get("/")
def home():
    return {"status":"success","service":"Roh4nAPI Waifus","message":"Waifus API ready",
            "write_auth":"Configure WAIFUS_API_KEY for protected mutations"}

@app.get("/openapi-source.json", include_in_schema=False)
def source_openapi():
    spec_path = PROJECT_ROOT / "integrations" / "waifus_source" / "openapi.json"
    return __import__("json").loads(spec_path.read_text(encoding="utf-8"))

@app.get("/Ping")
def ping():
    return {"status":"success","message":"pong"}

@app.get("/Stats")
def stats():
    with connect() as db:
        row = execute(db, "SELECT COUNT(*) AS total FROM waifus").fetchone()
        total = row["total"] if DATABASE_URL else row[0]
    return {"status":"success","total_records":total,"database":"postgresql" if DATABASE_URL else "local-sqlite"}

@app.get("/Random")
def get_random():
    with connect() as db:
        rows = execute(db, "SELECT * FROM waifus").fetchall()
    if not rows:
        raise HTTPException(404, "Waifu database is empty; add records using POST /Waifuadd")
    weights = {"⚪ Common":60,"Common":60,"🔵 Rare":20,"Rare":20,"🟡 Legendary":12,
               "Legendary":12,"💸 Expensive":5,"Expensive":5,"🔮 Limited Edition":3}
    selected = random.choices(rows, weights=[weights.get(r["rarity"], 1) for r in rows], k=1)[0]
    return {"status":"success","data":serialize(selected)}

@app.get("/Find")
def find_waifu(name: str = Query(..., min_length=1)):
    with connect() as db:
        rows = execute(db, "SELECT * FROM waifus WHERE lower(name) LIKE ? ORDER BY name LIMIT 100",
                          (f"%{name.lower()}%",)).fetchall()
    return {"status":"success","data":[serialize(r) for r in rows]}

@app.get("/FindById/{waifu_id}")
def find_by_id(waifu_id: str):
    with connect() as db:
        row = execute(db, "SELECT * FROM waifus WHERE waifu_id=?", (waifu_id,)).fetchone()
    if not row: raise HTTPException(404, "Waifu not found")
    return {"status":"success","data":serialize(row)}

@app.get("/List")
def list_waifus(skip: int = 0, limit: int = 50):
    if skip < 0 or limit < 1 or limit > 200: raise HTTPException(400, "Use skip >= 0 and limit 1-200")
    with connect() as db:
        rows = execute(db, "SELECT * FROM waifus ORDER BY name LIMIT ? OFFSET ?", (limit,skip)).fetchall()
        row = execute(db, "SELECT COUNT(*) AS total FROM waifus").fetchone()
        total = row["total"] if DATABASE_URL else row[0]
    return {"status":"success","total":total,"skip":skip,"limit":limit,"data":[serialize(r) for r in rows]}

@app.post("/Waifuadd")
def add_waifu(item: WaifuItem, x_api_key: str | None = Header(default=None, alias="x-api-key")):
    auth(x_api_key)
    waifu_id = secrets.token_hex(8)
    with connect() as db:
        execute(db, "INSERT INTO waifus VALUES (?,?,?,?,?,?,?)",
                   (waifu_id,item.name,item.img_url,item.rarity,item.event_tag,item.source_message_id,item.added_by))
    return {"status":"success","message":"Waifu added","waifu_id":waifu_id}

@app.put("/Update")
def update_waifu(name: str, item: WaifuUpdateItem,
                 x_api_key: str | None = Header(default=None, alias="x-api-key")):
    auth(x_api_key)
    updates = {k:v for k,v in item.model_dump(exclude_none=True).items()}
    if not updates: raise HTTPException(400, "No update fields supplied")
    with connect() as db:
        row = execute(db, "SELECT waifu_id FROM waifus WHERE lower(name)=lower(?) LIMIT 1",(name,)).fetchone()
        if not row: raise HTTPException(404, "Waifu not found")
        execute(db, "UPDATE waifus SET "+", ".join(f"{k}=?" for k in updates)+" WHERE waifu_id=?",
                   (*updates.values(),row["waifu_id"]))
    return {"status":"success","message":"Waifu updated","waifu_id":row["waifu_id"]}

@app.delete("/Rmwafus")
def remove_by_name(name: str, x_api_key: str | None = Header(default=None, alias="x-api-key")):
    auth(x_api_key)
    with connect() as db:
        cur = execute(db, "DELETE FROM waifus WHERE lower(name)=lower(?)",(name,))
    return {"status":"success","deleted":cur.rowcount}

@app.delete("/RmById/{waifu_id}")
def remove_by_id(waifu_id: str, x_api_key: str | None = Header(default=None, alias="x-api-key")):
    auth(x_api_key)
    with connect() as db:
        cur = execute(db, "DELETE FROM waifus WHERE waifu_id=?",(waifu_id,))
    if not cur.rowcount: raise HTTPException(404, "Waifu not found")
    return {"status":"success","deleted":1}
