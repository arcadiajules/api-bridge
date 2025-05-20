# api bridge - glues APIs together so I don't have to write zapier integrations
#
#    (o>
#    //\    <- this penguin approves of your data pipeline
#    V_/_

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse
import requests
import json
import os
import time
from datetime import datetime
from pathlib import Path

app = FastAPI(title="API Bridge", version="1.0.0")

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)
BRIDGES_FILE = DATA_DIR / "bridges.json"
LOG_FILE = DATA_DIR / "log.json"


def load_json(path, default=None):
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return default if default is not None else []


def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2, default=str)


def append_log(entry):
    logs = load_json(LOG_FILE, [])
    logs.append({**entry, "timestamp": datetime.now().isoformat()})
    # keep last 500 entries. if you need more than that something is wrong
    save_json(LOG_FILE, logs[-500:])


# ── Field Mapper ──

def map_fields(data, mapping):
    """Remap fields. Supports dot notation for nested stuff like 'a.b.c'."""
    if isinstance(data, list):
        return [map_fields(item, mapping) for item in data]

    result = {}
    for target, source in mapping.items():
        if isinstance(source, str) and source.startswith("$"):
            # Static value
            result[target] = source[1:]
        elif isinstance(source, str):
            # Dot notation traversal
            val = data
            for key in source.split("."):
                if isinstance(val, dict):
                    val = val.get(key)
                elif isinstance(val, list) and key.isdigit():
                    val = val[int(key)]
                else:
                    val = None
                    break
            result[target] = val
        else:
            result[target] = source
    return result


# ── Bridge Execution ──

def execute_bridge(bridge):
    # fetch -> transform -> send. the whole shebang
    source = bridge["source"]
    dest = bridge["destination"]
    mapping = bridge.get("mapping", {})

    # Fetch from source
    try:
        headers = source.get("headers", {})
        if source["method"] == "GET":
            resp = requests.get(source["url"], headers=headers, params=source.get("params", {}), timeout=15)
        else:
            resp = requests.post(source["url"], headers=headers, json=source.get("body", {}), timeout=15)
        resp.raise_for_status()
        source_data = resp.json()
    except Exception as e:
        append_log({"bridge": bridge["name"], "status": "error", "stage": "source", "error": str(e)})
        return {"success": False, "error": f"Source fetch failed: {e}"}

    # Extract nested data if path specified
    extract_path = source.get("extract_path", "")
    if extract_path:
        for key in extract_path.split("."):
            if isinstance(source_data, dict):
                source_data = source_data.get(key, source_data)

    # Transform
    if mapping:
        transformed = map_fields(source_data, mapping)
    else:
        transformed = source_data

    # Send to destination
    try:
        dest_headers = dest.get("headers", {"Content-Type": "application/json"})
        if dest["method"] == "POST":
            resp = requests.post(dest["url"], headers=dest_headers, json=transformed, timeout=15)
        elif dest["method"] == "PUT":
            resp = requests.put(dest["url"], headers=dest_headers, json=transformed, timeout=15)
        else:
            resp = requests.get(dest["url"], headers=dest_headers, params=transformed if isinstance(transformed, dict) else {}, timeout=15)
        resp.raise_for_status()
        result_data = resp.text[:500]
    except Exception as e:
        append_log({"bridge": bridge["name"], "status": "error", "stage": "destination", "error": str(e)})
        return {"success": False, "error": f"Destination send failed: {e}"}

    append_log({
        "bridge": bridge["name"],
        "status": "success",
        "records": len(transformed) if isinstance(transformed, list) else 1,
    })

    return {
        "success": True,
        "records_processed": len(transformed) if isinstance(transformed, list) else 1,
        "destination_response": result_data,
    }


# ── API Routes ──

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return DASHBOARD_HTML


@app.get("/api/bridges")
async def list_bridges():
    return load_json(BRIDGES_FILE, [])


@app.post("/api/bridges")
async def create_bridge(request: Request):
    bridge = await request.json()
    required = ["name", "source", "destination"]
    for field in required:
        if field not in bridge:
            raise HTTPException(400, f"Missing: {field}")
    bridges = load_json(BRIDGES_FILE, [])
    bridge["created_at"] = datetime.now().isoformat()
    bridges.append(bridge)
    save_json(BRIDGES_FILE, bridges)
    return bridge


@app.post("/api/bridges/{name}/run")
async def run_bridge(name: str):
    bridges = load_json(BRIDGES_FILE, [])
    bridge = next((b for b in bridges if b["name"] == name), None)
    if not bridge:
        raise HTTPException(404, "Bridge not found")
    return execute_bridge(bridge)


@app.delete("/api/bridges/{name}")
async def delete_bridge(name: str):
    bridges = load_json(BRIDGES_FILE, [])
    bridges = [b for b in bridges if b["name"] != name]
    save_json(BRIDGES_FILE, bridges)
    return {"deleted": name}


@app.get("/api/logs")
async def get_logs(limit: int = 50):
    logs = load_json(LOG_FILE, [])
    return logs[-limit:]


@app.post("/api/transform")
async def test_transform(request: Request):
    # dry run - test mapping without actually firing the bridge
    body = await request.json()
    data = body.get("data", {})
    mapping = body.get("mapping", {})
    return {"result": map_fields(data, mapping)}


# ── Webhook Receiver ──

@app.post("/webhook/{bridge_name}")
async def webhook_trigger(bridge_name: str, request: Request):
    # TODO: add signature verification so randos can't trigger bridges
    bridges = load_json(BRIDGES_FILE, [])
    bridge = next((b for b in bridges if b["name"] == bridge_name), None)
    if not bridge:
        raise HTTPException(404, "Bridge not found")
    payload = await request.json()
    mapping = bridge.get("mapping", {})
    transformed = map_fields(payload, mapping) if mapping else payload
    dest = bridge["destination"]
    try:
        resp = requests.post(dest["url"], headers=dest.get("headers", {}), json=transformed, timeout=15)
        append_log({"bridge": bridge_name, "status": "success", "trigger": "webhook"})
        return {"success": True, "response": resp.status_code}
    except Exception as e:
        append_log({"bridge": bridge_name, "status": "error", "trigger": "webhook", "error": str(e)})
        return {"success": False, "error": str(e)}


# ── Dashboard ──

DASHBOARD_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>API Bridge</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: 'Segoe UI', sans-serif; background: #0a0a0a; color: #e0e0e0; padding: 32px; }
  .container { max-width: 960px; margin: 0 auto; }
  h1 { font-size: 28px; margin-bottom: 8px; color: #fff; }
  h1 span { color: #f59e0b; }
  .subtitle { color: #888; margin-bottom: 32px; }
  .card { background: #161616; border: 1px solid #2a2a2a; border-radius: 12px; padding: 24px; margin-bottom: 20px; }
  h2 { font-size: 18px; margin-bottom: 16px; color: #f0f0f0; }
  pre { background: #0a0a0a; border: 1px solid #2a2a2a; border-radius: 8px; padding: 16px; overflow-x: auto; font-size: 13px; color: #d4d4d4; }
  .log-entry { padding: 8px 12px; border-bottom: 1px solid #1a1a1a; font-size: 13px; display: flex; justify-content: space-between; }
  .log-entry .success { color: #4ade80; }
  .log-entry .error { color: #f87171; }
  .badge { display: inline-block; padding: 2px 10px; border-radius: 4px; font-size: 12px; font-weight: 600; }
  .badge-success { background: #14532d; color: #4ade80; }
  .badge-error { background: #450a0a; color: #f87171; }
  .btn { background: #f59e0b; color: #000; border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 13px; }
  .btn:hover { background: #d97706; }
</style>
</head>
<body>
<div class="container">
  <h1><span>API</span> Bridge</h1>
  <p class="subtitle">Connect any two services with configurable data pipelines</p>

  <div class="card">
    <h2>Example Bridge Configuration</h2>
    <pre>{
  "name": "weather-to-slack",
  "source": {
    "method": "GET",
    "url": "https://api.weather.gov/gridpoints/TOP/32,81/forecast",
    "extract_path": "properties.periods"
  },
  "mapping": {
    "text": "detailedForecast",
    "period": "name",
    "temp": "temperature"
  },
  "destination": {
    "method": "POST",
    "url": "https://hooks.slack.com/services/YOUR/WEBHOOK/URL",
    "headers": {"Content-Type": "application/json"}
  }
}</pre>
  </div>

  <div class="card">
    <h2>Recent Activity</h2>
    <div id="logs"><p style="color:#666">Loading...</p></div>
  </div>
</div>
<script>
fetch('/api/logs?limit=20').then(r=>r.json()).then(logs=>{
  const el = document.getElementById('logs');
  if(!logs.length){el.innerHTML='<p style="color:#666">No activity yet. Create a bridge to get started.</p>';return;}
  el.innerHTML = logs.reverse().map(l=>`<div class="log-entry"><span>${l.bridge} <span class="badge badge-${l.status}">${l.status}</span></span><span style="color:#666">${new Date(l.timestamp).toLocaleString()}</span></div>`).join('');
});
</script>
</body>
</html>"""

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8801)
