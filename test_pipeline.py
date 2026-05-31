# test_run.py
from dotenv import load_dotenv
load_dotenv()
import os
print("GOOGLE_API_KEY loaded:", os.getenv("GOOGLE_API_KEY", "NOT FOUND")[:10], "...")

import asyncio
from pdf_processor import process_pdf
from agent.agent import run_extraction

async def main():
    pdf_path = "data/coned-sample-bill.pdf"

    print("=" * 50)
    print("STEP 1: Processing PDF...")
    markdown, candidate_images = process_pdf(pdf_path)
    print(f"  Markdown length: {len(markdown)} chars")
    print(f"  Candidate images after size filter: {len(candidate_images)}")

    print("\nSTEP 2: Running agent...")
    result, confirmed_charts = await run_extraction(markdown, candidate_images)

    print(f"\n  Confirmed charts found: {len(confirmed_charts)}")
    print(f"  Account number: {result.account_number}")
    print(f"  Billing date: {result.billing_date}")
    print(f"  Utility types: {result.utility_types}")
    print(f"  Overall validated: {result.validated}")

    print("\nSTEP 3: Extracted usage data...")
    for chart in result.charts:
        print(f"\n  [{chart.chart_title}] — {chart.unit}")
        for dp in chart.usage:
            tick = "✓" if dp.validated else "?"
            print(f"    {tick} {dp.period}  {dp.value}")
        for series in chart.additional_series:
            print(f"\n  Secondary: {series.label} ({series.unit})")
            for dp in series.data:
                print(f"    {dp.period}  {dp.value}")

    if result.validation_notes:
        print("\nValidation notes:")
        for note in result.validation_notes:
            print(f"  - {note}")

if __name__ == "__main__":
    asyncio.run(main())