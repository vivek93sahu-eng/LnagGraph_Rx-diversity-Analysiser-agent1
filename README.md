# Rx Diversity Trend Analyser (Streamlit)

A Streamlit application based on `LangGraph_test_project_Rxdiversity_Analyser.ipynb`. It accepts a network trend CSV, runs the notebook's sequential LangGraph workflow, creates carrier-level Rx Diversity trend charts, and exports an Excel report.

## Important scope note

The notebook's `process_rtwp_data()` function is explicitly a placeholder that returns a copy of the input DataFrame unchanged. This application preserves that behaviour. It analyses Rx Diversity values already present in the CSV; it does **not** implement RTWP antenna mapping, radio-module mapping, or diversity calculations. Those functions must be added to `process_rtwp_data()` when the actual RTWP processor is available.

## CSV input format

Upload a CSV file containing these exact column names:

- `Period start time` — measurement timestamp
- `LNCEL Name` — carrier/cell name
- `Rx diversity` — numeric Rx Diversity measurement

Rows with an invalid timestamp, blank carrier name, non-numeric or non-finite Rx Diversity value, or a negative Rx Diversity value are excluded from trend analysis. The app reports how many rows were excluded.

## Workflow

The app runs these LangGraph nodes in sequence:

1. **Load CSV** — reads the uploaded file.
2. **Process RTWP** — currently a pass-through placeholder, matching the notebook.
3. **Prepare analysis** — maps the source fields to `_timestamp`, `_carrier`, and `_diversity`.
4. **Validate** — filters invalid records and negative measurements.
5. **Build pivots** — calculates average Rx Diversity by timestamp for each carrier.
6. **Generate charts** — creates one PNG trend chart per carrier.
7. **Export workbook** — writes the original data, filtered trends, summary statistics, and carrier pivots to Excel.
8. **Summary** — creates a local metrics summary and can optionally request an AI-assisted summary using OpenAI.

## Run locally

Use Python 3.10 or newer.

### 1. Create and activate a virtual environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Start Streamlit

```bash
streamlit run main.py
```

Streamlit will print a local URL. Open it in your browser, upload the CSV, and run the analysis.

## Optional OpenAI summary

The local metrics summary works without an API key. To enable the AI-assisted summary, either:

- Set `OPENAI_API_KEY` in your environment before starting Streamlit, or
- Enable **Generate an AI-assisted summary** in the sidebar and enter the key there.

**Windows PowerShell:**

```powershell
$env:OPENAI_API_KEY = "your-api-key"
streamlit run main.py
```

**macOS / Linux:**

```bash
export OPENAI_API_KEY="your-api-key"
streamlit run main.py
```

The optional summary uses `gpt-4o-mini` and sends aggregate analysis metrics rather than the uploaded CSV rows. The application does not include the API key in the Excel report.

## Deploy on Streamlit Community Cloud

1. Put `main.py`, `requirements.txt`, and `README.md` in the root of a GitHub repository.
2. Push the repository to GitHub.
3. In Streamlit Community Cloud, create a new app and select the repository, branch, and `main.py` as the app file.
4. Deploy the app. Streamlit will install the dependencies from `requirements.txt`.
5. To enable AI summaries in the deployed app, add `OPENAI_API_KEY` to the app's Secrets settings. AI summaries are optional.

Do not commit API keys or other secrets to GitHub.

## Generated outputs

After a successful run, the app provides:

- An Excel workbook with `Original Data`, `Filtered Trends`, `Analysis Summary`, and one pivot worksheet per carrier.
- Carrier-level Rx Diversity trend charts displayed in the app.
- A ZIP archive containing all generated PNG charts.

## Troubleshooting

- **Missing required columns:** Check the CSV header row; the three column names must match the names above, including spaces and capitalization.
- **No valid records remain:** Check timestamp formats, carrier names, and ensure Rx Diversity values are numeric and non-negative.
- **CSV encoding error:** Re-save the input file as UTF-8 CSV and upload it again.
- **OpenAI summary error:** Confirm that the API key is valid and that the environment has network access. The local metrics summary does not require OpenAI.
