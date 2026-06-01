"""
Approach 2: Render each PDF page as a full-page image and send it to a VLM.

WHY THIS APPROACH SEEMS BETTER THAN APPROACH 1:
Instead of handing the whole PDF as a document blob, we render each page as a high-
resolution PNG image. The intuition: "VLMs are great at understanding images, so if
I give it a page image that contains the chart, it should read it well."

WHY IT STILL FALLS SHORT:
A typical utility bill page is dense — it contains logos, account tables, rate schedules,
payment summaries, legal footnotes, AND the usage chart, all packed into one image.
The usage history chart might occupy only 15–25% of the total page area.

Problems:
  1. Attention dilution: the model attends to the entire page; the chart competes with
     surrounding content for the model's "focus"
  2. Chart resolution: the chart occupies a fraction of the image pixels, making bar
     height precision poor
  3. Context interference: rate tables and charge breakdowns on the same page cause
     the model to conflate dollar amounts with consumption values

The fix is to pass ONLY the chart crop as an image — not the entire page.

Run:
    python demos/approach2_page_images.py
    python demos/approach2_page_images.py data/coned-sample-bill.pdf

Output:
    demos/outputs/approach2_results.csv
"""

import os
import sys
import csv
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel
import fitz                    # PyMuPDF
from google import genai
from google.genai import types

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

MODEL = "gemini-2.5-flash"
PAGE_RENDER_SCALE = 2.0       # 2× = 144 DPI — enough detail, not too large
OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_CSV = OUTPUT_DIR / "approach2_results.csv"
DATA_DIR = Path(__file__).parent.parent / "data"

# ── Schema ────────────────────────────────────────────────────────────────────

class UsageDataPoint(BaseModel):
    period: str           # "YYYY-MM" or "YYYY-MM-DD"
    value: float | None = None

class PageExtractionResult(BaseModel):
    has_usage_data: bool = False
    commodity: str | None = None
    unit: str | None = None
    account_number: str | None = None
    billing_date: str | None = None
    usage_history: list[UsageDataPoint] = []
    extraction_notes: str = ""

# ── Prompt ────────────────────────────────────────────────────────────────────

PAGE_PROMPT = """This is a full page from a utility bill rendered as an image.

Step 1 — Detect: Does this page contain a utility usage history chart or table?
  A usage history chart shows CONSUMPTION (kWh, therms, CCF, gallons) over time.
  It typically has:
    - Time periods on the X-axis (months like Jan/Feb/Mar or dates like 11/16, 12/01)
    - Consumption quantities on the Y-axis (NOT dollar amounts)
    - Bars or a line plot

  Do NOT confuse these with:
    - Bill charge summary tables (these have $ amounts, not consumption)
    - Rate schedule tables
    - Payment history

Step 2 — Extract (only if Step 1 = yes):
  - has_usage_data: true
  - commodity: electric / gas / water / other
  - unit: the Y-axis unit (kWh, therms, CCF, gallons, etc.)
  - account_number: customer account number if visible on this page
  - billing_date: billing or statement date if visible (YYYY-MM-DD)
  - usage_history: EVERY data point in the chart — period (YYYY-MM or YYYY-MM-DD) and
    the numeric value read from the Y-axis scale. Read bar heights carefully.
    Do NOT include dollar amounts.

If this page has no usage history data, return has_usage_data=false and empty lists."""

# ── Core logic ────────────────────────────────────────────────────────────────

def render_pages(pdf_path: Path) -> list[tuple[int, bytes]]:
    """Render each PDF page to PNG bytes at PAGE_RENDER_SCALE."""
    pdf = fitz.open(str(pdf_path))
    mat = fitz.Matrix(PAGE_RENDER_SCALE, PAGE_RENDER_SCALE)
    pages = []
    for page_num in range(len(pdf)):
        pix = pdf[page_num].get_pixmap(matrix=mat)
        pages.append((page_num + 1, pix.tobytes("png")))
    pdf.close()
    return pages


def extract_from_page(page_num: int, img_bytes: bytes, client: genai.Client) -> PageExtractionResult:
    """Send a single page image to Gemini and extract usage data."""
    response = client.models.generate_content(
        model=MODEL,
        contents=[
            types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
            PAGE_PROMPT,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PageExtractionResult,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        ),
    )
    return PageExtractionResult.model_validate_json(response.text)


def results_to_rows(pdf_file: str, page_num: int, result: PageExtractionResult) -> list[dict]:
    """Flatten PageExtractionResult into CSV rows."""
    base = {
        "approach": "approach2_page_images",
        "pdf_file": pdf_file,
        "page": page_num,
        "account_number": result.account_number,
        "billing_date": result.billing_date,
        "commodity": result.commodity,
        "unit": result.unit,
        "has_usage_data": result.has_usage_data,
        "extraction_notes": result.extraction_notes,
    }

    if not result.usage_history:
        return [{**base, "period": None, "usage_value": None}]

    return [{**base, "period": dp.period, "usage_value": dp.value}
            for dp in result.usage_history]


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: Set GOOGLE_API_KEY or GEMINI_API_KEY in your .env file.")
        sys.exit(1)

    client = genai.Client(api_key=api_key)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if len(sys.argv) > 1:
        pdf_paths = [Path(p) for p in sys.argv[1:]]
    else:
        pdf_paths = sorted(DATA_DIR.glob("*.pdf"))
        if not pdf_paths:
            print(f"No PDFs found in {DATA_DIR}. Pass paths as arguments.")
            sys.exit(1)

    print(f"\nApproach 2: Page-as-image extraction via {MODEL}")
    print(f"Processing {len(pdf_paths)} PDF(s)...\n")

    all_rows = []
    for pdf_path in pdf_paths:
        print(f"[{pdf_path.name}]")
        pages = render_pages(pdf_path)
        print(f"  Rendered {len(pages)} page(s) at {PAGE_RENDER_SCALE}× scale")

        page_results = []
        for page_num, img_bytes in pages:
            size_kb = len(img_bytes) / 1024
            print(f"  Page {page_num} ({size_kb:.0f} KB) -> ", end="", flush=True)
            try:
                result = extract_from_page(page_num, img_bytes, client)
                rows = results_to_rows(pdf_path.name, page_num, result)
                all_rows.extend(rows)
                page_results.append(result)
                if result.has_usage_data:
                    print(f"USAGE FOUND: {len(result.usage_history)} data points "
                          f"({result.unit or '?'})")
                else:
                    print("no usage data")
            except Exception as e:
                print(f"ERROR: {e}")
                all_rows.append({
                    "approach": "approach2_page_images",
                    "pdf_file": pdf_path.name, "page": page_num,
                    "account_number": None, "billing_date": None,
                    "commodity": None, "unit": None,
                    "has_usage_data": False, "period": None,
                    "usage_value": None, "extraction_notes": f"EXCEPTION: {e}",
                })

        # Summarise across pages
        pages_with_data = [r for r in page_results if r.has_usage_data]
        total_points = sum(len(r.usage_history) for r in pages_with_data)
        print(f"  Summary: {len(pages_with_data)} page(s) with usage data, "
              f"{total_points} total data points\n")

    # Write CSV
    fieldnames = ["approach", "pdf_file", "page", "account_number", "billing_date",
                  "commodity", "unit", "has_usage_data", "period", "usage_value",
                  "extraction_notes"]
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Results saved to: {OUTPUT_CSV}")
    print(f"Total rows: {len(all_rows)}")


if __name__ == "__main__":
    main()
