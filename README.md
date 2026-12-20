# QQQ GEX and NQ level estimate

Streamlit dashboard that reads QQQ gamma flip, call wall, put wall, net GEX, and
timestamps from FlashAlpha's stock-summary API. It maps the QQQ price levels to
an approximate NQ price scale using a manually entered current NQ quote. This is
not NQ options GEX.

## Run locally

Use Python 3.11–3.13, then install the dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create `.streamlit/secrets.toml` (this file is ignored by Git):

```toml
APP_PASSWORD = "choose-a-private-password"
FLASHALPHA_API_KEY = "paste-your-rotated-key-here"
```

Start the app:

```powershell
streamlit run app.py
```

Or, from this project directory, use the local npm launcher:

```powershell
npm start
```

`npm start` uses the local `.venv313` Python environment and enables Streamlit
`runOnSave`, so saved Python changes rerun the app. It is a project-local
launcher; it does not restart an already-running server or stop a process that
is already using port 8501.

Do not share or commit API keys. If a key has been exposed, regenerate it with
FlashAlpha before putting the replacement in the secrets file.

## Data refresh and storage

- The app makes no API calls when it starts, reloads, or reruns.
- Click **Refresh from FlashAlpha** to fetch a new QQQ summary. If its response
  has no QQQ quote, the app makes one additional stock-quote request.
- FlashAlpha's Free plan allows 5 requests per day; a manual refresh can use
  one or two of them. Avoid repeated refreshes.
- The last successful snapshot is saved as one JSON file in `.data/` and reused
  after a local app restart. A failed refresh does not overwrite that snapshot.
- The snapshot contains only the latest data, not a history. Refresh replaces
  the old snapshot. NQ reference price is entered manually and saved alongside
  the snapshot.
- `QQQ_SNAPSHOT_PATH` can override the default snapshot path.
- The required snapshot field is a positive finite `qqq_price`. QQQ walls,
  gamma flip, net GEX and timestamps are optional; invalid optional fields are
  shown as unavailable instead of rejecting the whole snapshot.
- The dashboard uses `as_of` to estimate QQQ price age. A missing or invalid
  `as_of` is shown as "QQQ price timestamp unknown". Data at least 30 minutes
  old receives a staleness warning. `fetched_at` is not used as the price age.
- A saved NQ reference is accepted only when it is plausible for the current
  QQQ price and is within 5% of the saved reference. Invalid saved values are
  ignored instead of being reused.

Render's free service does not provide persistent local disk across all
restarts/redeploys. This file-based cache therefore survives local restarts,
but persistence on Render requires a persistent disk or an external storage
service; neither is included in this free deployment configuration.

## NQ estimate

The user enters the current NQ futures quote. QQQ levels are mapped by:

```text
mapped NQ level = QQQ level × (current NQ quote ÷ current QQQ quote)
```

This rescales price levels only. It does not transform QQQ options exposure
into NQ options exposure. NQ and QQQ can diverge due to futures basis, trading
hours, and other market effects.

The dashboard labels these values as "Scaled QQQ ... (NQ scale)" to make clear
that they are QQQ levels translated to the NQ price scale.

FlashAlpha data may be delayed or incomplete. Open interest does not disclose
dealer long/short positions. This dashboard is informational, not a trading
signal or financial advice.

## Tests

The pure validation, parsing, mapping and staleness logic lives in `core.py`.
Run its focused test suite with:

```powershell
py -m unittest discover -s tests -v
```
