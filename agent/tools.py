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


# ── Tool 1 ───────────────────────────────────────────────────────────────────
class ChartIndices(BaseModel):
    indices: list[int]
    reasoning: list[str]

def identify_usage_charts(tool_context: ToolContext) -> dict:
    """Identify which candidate images are utility usage history charts.
    Reads candidates from session state. Returns confirmed indices."""
    candidates: list[bytes] = tool_context.state.get("candidate_images", [])
    if not candidates:
        return {"indices": [], "reasoning": ["No candidate images found"]}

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
    tool_context.state["confirmed_chart_images"] = confirmed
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
    candidates: list[bytes] = tool_context.state.get("candidate_images", [])
    if candidate_index >= len(candidates):
        return {"error": f"No candidate image at index {candidate_index}"}

    prompt = EXTRACT_CHART_PROMPT.format(billing_date=billing_date)
    response = _get_client().models.generate_content(
        model=GEMINI_MODEL,
        contents=[_to_part(candidates[candidate_index]), prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ChartData,
        ),
    )
    result = ChartData.model_validate_json(response.text)
    return result.model_dump()