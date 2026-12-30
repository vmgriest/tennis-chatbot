# Tennis Gear Advisor

A local chatbot that recommends racquets, strings, tension, shoes, balls, grips and dampeners from a player's experience, swing speed, play style, arm health and budget, looks up live prices and finds nearby tennis shops.

## Run

```powershell
cd tennis-chatbot
.venv\Scripts\python server.py
```

Open http://localhost:8000. Ollama must be running. Pick any installed chat model in the sidebar; set `TENNIS_MODEL` to change the default (`llama3:8b`).

Fresh setup on another computer: `uv venv`, `uv pip install -r requirements.txt`, then `.venv\Scripts\python -m playwright install chromium` (installed Chrome or Edge also works).

## How it works

| File | Job |
|---|---|
| `advisor.py` | Reads player facts from chat, filters and scores gear, sets tension. Plain rules, no AI. |
| `prices.py` | Uses Playwright to read Tennis Express and Midwest Racquet Sports. |
| `stores.py` | Finds stores within 25 miles using OpenStreetMap. Clubs appear only when the player asks for them. |
| `server.py` | Gives the picks to Ollama to explain, and serves the page. |
| `data/catalog.json` | Products. Add your own here. |
| `data/extra_stores.json` | Stores OpenStreetMap is missing. Add your own with a name, address, `lat` and `lon`. |
| `data/guide.md` | Tennis knowledge used in answers. Edit freely. |

The rules choose the products, and code (not the model) writes price answers and the suggested tension. Any model sentence containing a price or tension that isn't in the facts is removed. The model's explanations can still contain mistakes; larger models make fewer.

## Limits

- Specs and typical prices were collected in December 2026; `null` means unconfirmed. The 0-10 `traits` are this project's own judgement, so adjust them if you disagree.
- Prices are cached for 6 hours. Only the first one or two pages of each brand are read, so "not listed" does not prove a store lacks it.
- Tennis Warehouse blocks automated browsers, so it is only linked. If a store redesigns its site, `prices.py` may need updating.
- Shop search sends the place you type (or your location rounded to about 1 km) to OpenStreetMap services. Volunteers maintain that map, so shops can be missing or closed, and stock is unknown.

Tests: `.venv\Scripts\python -m unittest`. Check prices alone: `.venv\Scripts\python prices.py pure-drive hyper-g`. Check shops alone: `.venv\Scripts\python stores.py "Austin, TX"` (add `--clubs` to include clubs)
