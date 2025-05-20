# API Bridge

Connect any two APIs with configurable data pipelines. Fetch data from a source, transform it with field mapping, and send it to a destination — no code required.

![Python](https://img.shields.io/badge/Python-3.9+-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-green)

## Features

- **Visual Dashboard** — Monitor bridges and view activity logs
- **Field Mapping** — Transform data between APIs with dot-notation mapping
- **Webhook Receiver** — Trigger bridges from incoming webhooks
- **Nested Extraction** — Pull data from deeply nested API responses
- **Activity Logging** — Track all bridge executions with success/error status
- **Test Mode** — Preview field transformations before running a bridge

## Quick Start

```bash
pip install fastapi uvicorn requests
python bridge.py
```

Open `http://localhost:8801`

## Example: Weather API to Slack

```bash
curl -X POST http://localhost:8801/api/bridges -H "Content-Type: application/json" -d '{
  "name": "weather-to-slack",
  "source": {
    "method": "GET",
    "url": "https://api.weather.gov/gridpoints/TOP/32,81/forecast",
    "extract_path": "properties.periods"
  },
  "mapping": {
    "text": "detailedForecast",
    "period": "name"
  },
  "destination": {
    "method": "POST",
    "url": "https://hooks.slack.com/services/YOUR/WEBHOOK"
  }
}'

# Run it
curl -X POST http://localhost:8801/api/bridges/weather-to-slack/run
```

## API

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/bridges` | List all bridges |
| POST | `/api/bridges` | Create a bridge |
| POST | `/api/bridges/{name}/run` | Execute a bridge |
| DELETE | `/api/bridges/{name}` | Delete a bridge |
| GET | `/api/logs` | View activity logs |
| POST | `/api/transform` | Test a field mapping |
| POST | `/webhook/{name}` | Webhook trigger endpoint |
