import base64
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.adk.tools import ToolContext
from pydantic import BaseModel

from agent.config import GEMINI_MODEL
from agent.schemas import ChartData
from agent.prompts import IDENTIFY_CHARTS_PROMPT, EXTRACT_CHART_PROMPT

load_dotenv()

# ── singleton client ─────────────────────────────────────────────────────────
# Created once at module load so the underlying httpx.Client is never closed
# mid-request by ADK's async runner garbage-collecting a short-lived instance.
_client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))

def _get_client() -> genai.Client:
    return _client

def _to_part(image_bytes: bytes) -> types.Part:
    return types.Part.from_bytes(data=image_bytes, mime_type="image/png")

# Session state stores images as base64 strings so the SQLite-backed session
# service used by `adk web` can JSON-serialize them.
def _encode(images: list[bytes]) -> list[str]:
    return [base64.b64encode(b).decode() for b in images]

def _decode(images: list[str]) -> list[bytes]:
    return [base64.b64decode(s) for s in images]


# ── Tool 0: PDF processing ────────────────────────────────────────────────────
def process_pdf_document(pdf_path: str, tool_context: ToolContext) -> dict:
    """Process a utility bill PDF file.
    Runs Docling to extract markdown text and crops candidate chart images via PyMuPDF.
    Stores candidate images in session state for use by identify_usage_charts and extract_chart_data.
    Returns the full markdown text and the number of candidate images found.
    Accepts absolute paths or paths relative to the project root or its data/ folder."""
    from pathlib import Path
    from pdf_processor import process_pdf

    project_root = Path(__file__).parent.parent
    p = Path(pdf_path)

    # Resolution order: as-is → relative to project root → inside data/ by filename only
    resolved = next(
        (candidate for candidate in [p, project_root / p, project_root / "data" / p.name]
         if candidate.exists()),
        None,
    )
    if resolved is None:
        return {"error": f"PDF not found: '{pdf_path}'. Place the file in the data/ folder and pass its filename."}

    markdown, candidate_images = process_pdf(str(resolved))
    tool_context.state["candidate_images"] = _encode(candidate_images)
    tool_context.state["confirmed_chart_images"] = []
    tool_context.state["markdown"] = markdown  # full text kept in state, not returned

    # Return only a context-window-friendly summary.
    # The first 3000 chars contain account/billing info on virtually all utility bills.
    preview = markdown[:3000]
    return {
        "markdown_preview": preview,
        "markdown_total_chars": len(markdown),
        "candidate_count": len(candidate_images),
    }


# ── Tool 1 ───────────────────────────────────────────────────────────────────
class ChartIndices(BaseModel):
    indices: list[int]
    reasoning: list[str]

def identify_usage_charts(tool_context: ToolContext) -> dict:
    """Identify which candidate images are utility usage history charts.
    Reads candidates from session state. Returns confirmed indices."""
    candidates_b64: list[str] = tool_context.state.get("candidate_images", [])
    if not candidates_b64:
        return {"indices": [], "reasoning": ["No candidate images found"]}

    candidates = _decode(candidates_b64)
    parts = [IDENTIFY_CHARTS_PROMPT]
    for i, img_bytes in enumerate(candidates):
        parts.append(f"\nImage {i}:")
        parts.append(_to_part(img_bytes))

    response = _get_client().models.generate_content(
        model=GEMINI_MODEL,
        contents=parts,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ChartIndices,
        ),
    )
    result = ChartIndices.model_validate_json(response.text)
    confirmed = [candidates[i] for i in result.indices]
    tool_context.state["confirmed_chart_images"] = _encode(confirmed)
    return result.model_dump()


# ── Tool 2 ───────────────────────────────────────────────────────────────────
def extract_chart_data(
    candidate_index: int,
    billing_date: str,
    tool_context: ToolContext,
) -> dict:
    """Extract structured usage data from a chart image.
    Pass candidate_index from the indices returned by identify_usage_charts.
    Pass billing_date as YYYY-MM-DD, or as an empty string "" if unknown —
    the chart's own axis labels will be used to assign dates in that case."""
    candidates_b64: list[str] = tool_context.state.get("candidate_images", [])
    if candidate_index >= len(candidates_b64):
        return {"error": f"No candidate image at index {candidate_index}"}

    image_bytes = base64.b64decode(candidates_b64[candidate_index])
    prompt = EXTRACT_CHART_PROMPT.format(billing_date=billing_date)
    response = _get_client().models.generate_content(
        model=GEMINI_MODEL,
        contents=[_to_part(image_bytes), prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ChartData,
        ),
    )
    result = ChartData.model_validate_json(response.text)
    return result.model_dump()
