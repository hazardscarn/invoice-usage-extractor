"""
Approach 1: Send the entire PDF directly to a VLM and ask it to extract usage history.

WHY THIS APPROACH SEEMS REASONABLE:
Modern VLMs like Gemini 2.5 Flash support PDFs as native input. The intuition is:
"The model is multimodal, so just hand it the document and ask."

WHY IT FALLS SHORT:
When a PDF is passed as a document, the model encodes the entire content holistically.
Usage history charts embedded in the PDF lose spatial context — the chart becomes part
of a much larger document representation. The model struggles to:
  1. Focus attention on the specific chart region vs. surrounding text/tables
  2. Accurately read bar heights against axis scales (this requires precise attention)
  3. Distinguish the usage history chart from bill summary tables and other visuals

Run:
    python demos/approach1_whole_pdf.py
    python demos/approach1_whole_pdf.py data/coned-sample-bill.pdf data/PGE-Example-RES-Bill-Anonymous.pdf

Output:
    demos/outputs/approach1_results.csv
"""

import os
import sys
import json
import csv
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel
from google import genai
from google.genai import types

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

MODEL = "gemini-2.5-flash"
OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_CSV = OUTPUT_DIR / "approach1_results.csv"
DATA_DIR = Path(__file__).parent.parent / "data"

# ── Schema ────────────────────────────────────────────────────────────────────

class UsageDataPoint(BaseModel):
    period: str           # "YYYY-MM" or "YYYY-MM-DD"
    value: float | None = None

class ExtractionResult(BaseModel):
    account_number: str | None = None
    billing_date: str | None = None   # "YYYY-MM-DD"
    commodity: str | None = None      # electric, gas, water
    unit: str | None = None           # kWh, therms, CCF, gallons
    usage_history: list[UsageDataPoint] = []
    extraction_notes: str = ""

# ── Prompt ────────────────────────────────────────────────────────────────────

EXTRACTION_PROMPT = """You are analyzing a utility bill PDF document.

Your task: Extract the complete utility usage history — the historical consumption data
shown over multiple time periods.

This data typically appears as:
- A bar chart titled something like "Your Usage History" or "Electric Usage"
  showing monthly or daily consumption
- A table with historical usage values across multiple months
- A graph with consumption on the Y-axis and dates on the X-axis

Extract ALL of the following:
1. account_number: the customer account number printed on the bill
2. billing_date: the statement or billing date in YYYY-MM-DD format
3. commodity: type of utility (electric, gas, water, etc.)
4. unit: the consumption unit (kWh, therms, CCF, gallons, etc.)
5. usage_history: EVERY data point visible in the usage history chart or table.
   - period: date as "YYYY-MM" for monthly or "YYYY-MM-DD" for daily
   - value: the numeric consumption amount (NOT a dollar amount)

Important:
- Read bar heights precisely against the Y-axis scale
- Do NOT include billing charges or dollar amounts as usage values
- Extract all visible periods — do not stop after a few data points
- If a value is unclear, provide your best estimate
- Use null only if information is genuinely absent from the document"""

# ── Core logic ────────────────────────────────────────────────────────────────

def extract_from_pdf(pdf_path: Path, client: genai.Client) -> ExtractionResult:
    """Send the entire PDF to Gemini and extract usage data."""
    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    print(f"  Sending PDF ({len(pdf_bytes) / 1024:.1f} KB) as a single document to {MODEL}...")

    response = client.models.generate_content(
        model=MODEL,
        contents=[
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            EXTRACTION_PROMPT,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExtractionResult,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        ),
    )

    return ExtractionResult.model_validate_json(response.text)


def results_to_rows(pdf_file: str, result: ExtractionResult) -> list[dict]:
    """Flatten ExtractionResult into CSV rows (one row per usage data point)."""
    if not result.usage_history:
        return [{
            "approach": "approach1_whole_pdf",
            "pdf_file": pdf_file,
            "account_number": result.account_number,
            "billing_date": result.billing_date,
            "commodity": result.commodity,
            "unit": result.unit,
            "period": None,
            "usage_value": None,
            "extraction_notes": result.extraction_notes or "No usage data extracted",
        }]

    rows = []
    for dp in result.usage_history:
        rows.append({
            "approach": "approach1_whole_pdf",
            "pdf_file": pdf_file,
            "account_number": result.account_number,
            "billing_date": result.billing_date,
            "commodity": result.commodity,
            "unit": result.unit,
            "period": dp.period,
            "usage_value": dp.value,
            "extraction_notes": result.extraction_notes,
        })
    return rows


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: Set GOOGLE_API_KEY or GEMINI_API_KEY in your .env file.")
        sys.exit(1)

    client = genai.Client(api_key=api_key)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Collect PDF paths from CLI args or default to data/ folder
    if len(sys.argv) > 1:
        pdf_paths = [Path(p) for p in sys.argv[1:]]
    else:
        pdf_paths = sorted(DATA_DIR.glob("*.pdf"))
        if not pdf_paths:
            print(f"No PDFs found in {DATA_DIR}. Pass paths as arguments.")
            sys.exit(1)

    print(f"\nApproach 1: Whole-PDF extraction via {MODEL}")
    print(f"Processing {len(pdf_paths)} PDF(s)...\n")

    all_rows = []
    for pdf_path in pdf_paths:
        print(f"[{pdf_path.name}]")
        try:
            result = extract_from_pdf(pdf_path, client)
            rows = results_to_rows(pdf_path.name, result)
            all_rows.extend(rows)
            print(f"  -> account: {result.account_number or '?'} | "
                  f"billing: {result.billing_date or '?'} | "
                  f"unit: {result.unit or '?'} | "
                  f"data points: {len(result.usage_history)}")
            if result.extraction_notes:
                print(f"  -> notes: {result.extraction_notes}")
        except Exception as e:
            print(f"  ERROR: {e}")
            all_rows.append({
                "approach": "approach1_whole_pdf",
                "pdf_file": pdf_path.name,
                "account_number": None, "billing_date": None,
                "commodity": None, "unit": None,
                "period": None, "usage_value": None,
                "extraction_notes": f"EXCEPTION: {e}",
            })
        print()

    # Write CSV
    fieldnames = ["approach", "pdf_file", "account_number", "billing_date",
                  "commodity", "unit", "period", "usage_value", "extraction_notes"]
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Results saved to: {OUTPUT_CSV}")
    print(f"Total rows: {len(all_rows)}")


if __name__ == "__main__":
    main()
