from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import json, glob, os
from fritzconnection.core.fritzconnection import FritzConnection

app = FastAPI()
FRITZ_IP = os.environ.get("FRITZ_IP", "192.168.178.1")
FRITZ_PW = os.environ.get("FRITZ_PW", "")
MEMORY_DIR = "/var/lib/asterisk/phone-memory"
AKITO_SCRIPTS = "/home/alex/akito-scripts"
STATIC = Path(__file__).parent / "static"

VOICES = {
    "v1": {"label": "Kerstin", "detail": "Llama 8B · weiblich"},
    "v2": {"label": "Thorsten", "detail": "Llama 70B · Backup"},
    "v3": {"label": "Thorsten", "detail": "Llama 4 Scout · aktiv"},
}

def fritz():
    return FritzConnection(address=FRITZ_IP, password=FRITZ_PW)

def active_version():
    link = os.path.realpath(f"{AKITO_SCRIPTS}/akito_active.agi")
    stem = Path(link).stem  # e.g. "akito_v3"
    return stem.replace("akito_", "")  # e.g. "v3"

@app.get("/api/status")
def get_status():
    fc = fritz()
    r = fc.call_action("X_AVM-DE_OnTel1", "GetDeflection", NewDeflectionId=0)
    ver = active_version()
    v = VOICES.get(ver, {})
    return {
        "akito_enabled": r["NewEnable"],
        "active_version": f"akito_{ver}.agi",
        "active_version_label": f"{v.get('label',ver)} – {v.get('detail','')}",
    }

@app.post("/api/toggle")
def toggle_akito():
    fc = fritz()
    r = fc.call_action("X_AVM-DE_OnTel1", "GetDeflection", NewDeflectionId=0)
    new_state = not r["NewEnable"]
    fc.call_action("X_AVM-DE_OnTel1", "SetDeflectionEnable",
                   NewDeflectionId=0, NewEnable=new_state)
    return {"akito_enabled": new_state}

@app.get("/api/calls")
def get_calls():
    calls = []
    for f in sorted(glob.glob(f"{MEMORY_DIR}/*.json"), key=os.path.getmtime, reverse=True)[:20]:
        try:
            data = json.loads(Path(f).read_text())
            number = Path(f).stem
            for entry in data.get("calls", []):
                calls.append({
                    "number": number,
                    "date": entry.get("date", ""),
                    "summary": entry.get("summary", ""),
                })
        except Exception:
            pass
    # Sort by date string "DD.MM.YYYY HH:MM" — lexicographic sort works after key transform
    def sort_key(c):
        d = c["date"]
        try:
            # "19.05.2026 14:59" → "2026.05.19 14:59" for correct sort
            parts = d.split(" ")
            day, mon, year = parts[0].split(".")
            return f"{year}.{mon}.{day} {parts[1] if len(parts)>1 else ''}"
        except Exception:
            return d
    calls.sort(key=sort_key, reverse=True)
    return {"calls": calls[:30]}

@app.get("/api/memory")
def get_memory():
    entries = []
    for f in glob.glob(f"{MEMORY_DIR}/*.json"):
        try:
            data = json.loads(Path(f).read_text())
            number = Path(f).stem
            call_list = data.get("calls", [])
            if not call_list:
                continue
            last = call_list[-1]
            entries.append({
                "number": number,
                "last_date": last.get("date", ""),
                "last_summary": last.get("summary", ""),
                "call_count": len(call_list),
            })
        except Exception:
            pass
    entries.sort(key=lambda e: e["last_date"], reverse=True)
    return {"entries": entries}

@app.post("/api/voice/{version}")
def set_voice(version: str):
    if version not in VOICES:
        raise HTTPException(400, "Ungültige Version")
    target = f"{AKITO_SCRIPTS}/akito_{version}.agi"
    link = f"{AKITO_SCRIPTS}/akito_active.agi"
    if not Path(target).exists():
        raise HTTPException(404, f"{target} nicht gefunden")
    if Path(link).is_symlink():
        os.remove(link)
    os.symlink(target, link)
    return {"active_version": f"akito_{version}.agi"}

# Explicit static file routes so FastAPI catch-all doesn't serve index.html for them
for _name in ["icon-192.png", "icon-512.png", "manifest.json"]:
    _p = STATIC / _name
    app.add_api_route(
        f"/{_name}",
        (lambda p=_p: lambda: FileResponse(p))(),
        methods=["GET"]
    )

@app.get("/")
@app.get("/{path:path}")
def frontend(path: str = ""):
    return FileResponse(STATIC / "index.html")
