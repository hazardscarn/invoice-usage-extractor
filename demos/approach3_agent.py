"""
Approach 3: The agentic pipeline — Docling + PyMuPDF + Gemini ADK Agent.

WHY THIS APPROACH WORKS:
Instead of sending the whole document (Approach 1) or a whole page (Approach 2),
we surgically locate and crop ONLY the usage chart, then pass just that crop to
the VLM.

The pipeline:
  1. Docling parses the PDF → extracts markdown text (account info, billing data)
     and catalogs ALL embedded image bounding boxes with page/position metadata.
  2. PyMuPDF applies a size filter (drops logos, icons) and renders each candidate
     region as a high-resolution PNG crop — just the image, nothing else.
  3. Gemini VLM receives only those cropped images and classifies which ones are
     usage history charts.
  4. A second Gemini VLM call receives ONLY the confirmed chart crop and extracts
     structured data from it — the same task a human would do with the chart alone.
  5. The orchestrating ADK Agent (Gemini 2.5 Flash) cross-validates the chart values
     against the markdown text and assembles the final structured result.

WHY THIS IS MORE ACCURATE:
Models like Gemini are trained extensively on chart images as standalone inputs.
Passing just the chart crop matches the distribution they were trained on.
There is no competing content diluting the model's attention.

Run:
    python demos/approach3_agent.py
    python demos/approach3_agent.py data/coned-sample-bill.pdf

Output:
    demos/outputs/approach3_results.csv
"""

import os
import sys
import csv
import asyncio
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_CSV = OUTPUT_DIR / "approach3_results.csv"
DATA_DIR = Path(__file__).parent.parent / "data"

# Add project root to sys.path so agent package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.agent import run_extraction
from agent.schemas import BillExtractionResult


def result_to_rows(pdf_file: str, result: BillExtractionResult) -> list[dict]:
    """Flatten BillExtractionResult into CSV rows (one per usage data point)."""
    rows = []
    for chart in result.charts:
        for dp in chart.usage:
            rows.append({
                "approach": "approach3_agent",
                "pdf_file": pdf_file,
                "account_number": result.account_number,
                "billing_date": result.billing_date,
                "commodity": ", ".join(result.utility_types) if result.utility_types else None,
                "unit": chart.unit,
                "chart_title": chart.chart_title,
                "period": dp.period,
                "usage_value": dp.value,
                "validated": dp.validated,
                "overall_validated": result.validated,
                "extraction_notes": "; ".join(result.validation_notes) if result.validation_notes else "",
            })

    if not rows:
        rows.append({
            "approach": "approach3_agent",
            "pdf_file": pdf_file,
            "account_number": result.account_number,
            "billing_date": result.billing_date,
            "commodity": ", ".join(result.utility_types) if result.utility_types else None,
            "unit": None, "chart_title": None,
            "period": None, "usage_value": None,
            "validated": False, "overall_validated": result.validated,
            "extraction_notes": "No usage charts extracted; "
                                + "; ".join(result.validation_notes),
        })

    return rows


async def process_pdfs(pdf_paths: list[Path]) -> list[dict]:
    all_rows = []
    for pdf_path in pdf_paths:
        print(f"[{pdf_path.name}]")
        print("  Running agentic pipeline (Docling → chart crop → Gemini VLM)...")
        try:
            result, confirmed_charts = await run_extraction(str(pdf_path))
            rows = result_to_rows(pdf_path.name, result)
            all_rows.extend(rows)

            data_points = sum(len(c.usage) for c in result.charts)
            validated_points = sum(
                sum(1 for dp in c.usage if dp.validated) for c in result.charts
            )
            print(f"  -> account: {result.account_number or '?'} | "
                  f"billing: {result.billing_date or '?'} | "
                  f"charts found: {len(confirmed_charts)} | "
                  f"data points: {data_points} "
                  f"({validated_points} cross-validated)")
            if result.validation_notes:
                for note in result.validation_notes:
                    print(f"     note: {note}")
        except Exception as e:
            print(f"  ERROR: {e}")
            all_rows.append({
                "approach": "approach3_agent",
                "pdf_file": pdf_path.name,
                "account_number": None, "billing_date": None,
                "commodity": None, "unit": None, "chart_title": None,
                "period": None, "usage_value": None,
                "validated": False, "overall_validated": False,
                "extraction_notes": f"EXCEPTION: {e}",
            })
        print()

    return all_rows


def main():
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: Set GOOGLE_API_KEY or GEMINI_API_KEY in your .env file.")
        sys.exit(1)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if len(sys.argv) > 1:
        pdf_paths = [Path(p) for p in sys.argv[1:]]
    else:
        pdf_paths = sorted(DATA_DIR.glob("*.pdf"))
        if not pdf_paths:
            print(f"No PDFs found in {DATA_DIR}. Pass paths as arguments.")
            sys.exit(1)

    print(f"\nApproach 3: Agentic pipeline (Docling + chart crop + Gemini ADK)")
    print(f"Processing {len(pdf_paths)} PDF(s)...\n")

    all_rows = asyncio.run(process_pdfs(pdf_paths))

    fieldnames = ["approach", "pdf_file", "account_number", "billing_date",
                  "commodity", "unit", "chart_title", "period", "usage_value",
                  "validated", "overall_validated", "extraction_notes"]
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Results saved to: {OUTPUT_CSV}")
    print(f"Total rows: {len(all_rows)}")
    print("\nTip: open the Streamlit app for a visual comparison:")
    print("  streamlit run app.py")


if __name__ == "__main__":
    main()
