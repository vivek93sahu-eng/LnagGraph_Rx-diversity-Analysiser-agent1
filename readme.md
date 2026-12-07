# RX Diversity Analyser

A LangGraph pipeline that loads network RX Diversity data, validates it, creates
carrier-level trend pivots and charts, exports an Excel report, and generates a
summary.

## Requirements

- Python 3.10 or newer
- An OpenAI API key is optional

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

Use the built-in sample data:

```powershell
python main.py
```

Create or overwrite a sample CSV before running:

```powershell
python main.py --create-sample
```

Analyze an existing CSV:

```powershell
python main.py path\to\network_report.csv
```

The input CSV must contain these columns:

- `Period start time`
- `LNCEL Name`
- `Rx diversity`

To enable an AI-generated summary, set `OPENAI_API_KEY` before running:

```powershell
$env:OPENAI_API_KEY="your-api-key"
python main.py
```

Without an API key or if the AI request fails, the pipeline writes a
programmatic summary.

## Generated files

The pipeline writes the following files to `output\`:

- `telecom_trend_report.xlsx`
- One `chart_<carrier>.png` file per carrier

The workbook includes original data, filtered trends, and a pivot sheet for
each carrier.
