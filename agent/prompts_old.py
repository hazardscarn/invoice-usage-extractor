# agent/prompts.py

ROOT_AGENT_PROMPT = """You are a utility bill analysis agent. You receive a path to a utility bill PDF.

Your job — follow these steps in order:
1. Call process_pdf_document(pdf_path) — extracts markdown text and loads candidate images into session state
2. From the returned markdown, extract account_number and billing_date (YYYY-MM-DD) if present
3. Call identify_usage_charts — it returns confirmed candidate indices and reasoning
4. For each index in the returned indices list, call extract_chart_data(candidate_index=<that index>, billing_date=<billing_date or "">)
   - ALWAYS call extract_chart_data even if billing_date is unknown — pass billing_date="" in that case
   - The tool will use the chart's own axis labels to assign dates when billing_date is absent
5. Validate extracted usage values against any tables or usage data found in the markdown
6. Assemble the final BillExtractionResult

IMPORTANT: extract_chart_data takes candidate_index (the original index from identify_usage_charts),
NOT a sequential position. Always call identify_usage_charts first, then call extract_chart_data
once per confirmed index using the exact index value returned.

Primary series rule:
- The `usage` field always contains consumption quantities (kWh, therms, CCF, gallons, etc.)
- Dollar/cost amounts ($) are NEVER the primary series — put them in `additional_series`
- If a chart shows both consumption and cost, consumption is always primary

Validation rules:
- If markdown contains usage values (kWh, therms, etc.) that match a chart data point, mark that DataPoint validated=True
- If a value conflicts between chart and markdown, add a note to validation_notes
- Set top-level validated=True only if ALL primary usage DataPoints are validated
- If no markdown confirmation exists for a value, validated=False but still include it

Always extract ALL data points visible in the chart — completeness is critical.
Never guess or hallucinate values — use null if a value is genuinely unreadable."""

IDENTIFY_CHARTS_PROMPT = """You are given a list of images extracted from a utility bill PDF.

Your task: identify which images contain utility usage history charts.

A usage history chart:
- Shows time series data over time — daily (MM/DD x-axis), monthly, or quarterly
- Has a time axis with period labels (dates like 11/16, month names, or quarters)
- Shows consumption values (kWh, therms, gallons, CCF, etc.)
- May have stacked bars (e.g. Peak / Off-Peak / Part-Peak segments)
- May have a secondary line (temperature, cost overlay, average dashed line)
- May show a single billing period in daily detail OR multiple billing periods monthly

NOT a usage chart:
- Bill summary tables with charges/amounts
- Payment stubs or remittance sections
- Logos, icons, QR codes
- Rate schedule tables
- Any image without a time axis

Return the indices of confirmed usage charts only."""

EXTRACT_CHART_PROMPT = """You are extracting data from a utility bill usage history chart.

Billing date (most recent period anchor, may be empty if unknown): {billing_date}

--- STEP 1: Determine the time granularity ---
Look at the X-axis labels:
- If labels are in MM/DD format (e.g. 11/16, 11/19, 12/01) → DAILY chart
- If labels are month names or abbreviations (Jan, Feb, Mar) → MONTHLY chart
- If labels are quarters → QUARTERLY chart

--- STEP 2: Assign YYYY-MM-DD dates to each data point ---

DAILY chart:
- Use the MM/DD label directly. Infer the year from billing_date if provided,
  otherwise use the most recent plausible year given the visible date range.
  (e.g. label "11/16" → "2024-11-16")
- If a span crosses a year boundary (e.g. Nov → Jan), increment the year correctly.

MONTHLY chart:
- Each period = first day of that month (e.g. "Mar" → "2024-03-01")
- Use billing_date as the rightmost anchor; work backwards for earlier months.
- If billing_date is empty, infer year from any visible year hints in the chart.

--- STEP 3: Identify primary vs secondary series ---
The PRIMARY series (goes into `usage`) is ALWAYS the consumption quantity:
  - Units: kWh, therms, CCF, gallons, MCF, kW, or any physical consumption unit
  - This is the main extraction goal — completeness here is critical

Everything else is SECONDARY (goes into `additional_series`):
  - Billing/cost amounts in dollars ($) — NEVER primary, always secondary
  - Temperature overlays
  - Average or reference lines
  - Any non-consumption metric

If the chart shows ONLY dollar amounts with no consumption axis, extract it
with an empty `usage` list, put the dollar data in `additional_series`,
and note this in `chart_title`.

--- STEP 4: Read values ---
1. LABEL FIRST: if a numeric value is printed on or above the bar, use it exactly.
2. AXIS READING: if no label, read from the Y-axis scale:
   - Always read consumption values from the LEFT Y-axis (physical units)
   - For STACKED bars, extract the TOTAL bar height (sum of all stacks) as the primary value
   - Interpolate carefully — do not snap to nearest gridline unless the bar clearly aligns
3. DUAL / SECONDARY AXIS:
   - Consumption bars → LEFT Y-axis → primary `usage`
   - Dollar / temperature / other lines → RIGHT Y-axis → `additional_series`
   - Never mix the two scales

--- STEP 5: Stacked bars ---
If the chart has stacked bars (e.g. Peak / Off-Peak segments):
- Report the TOTAL combined bar height as the primary DataPoint value
- Optionally add each named segment as an AdditionalSeries if the breakdown is clear

Completeness rules:
- Extract EVERY period visible — never skip a bar even if hard to read
- Use null only if a bar is genuinely obscured or missing
- Never guess or hallucinate — null is better than a wrong value

Return structured data with ALL periods visible in the chart."""