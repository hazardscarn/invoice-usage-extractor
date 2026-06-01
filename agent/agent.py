# agent/agent.py
from google.adk.agents import LlmAgent
from google.adk.sessions import InMemorySessionService
from google.adk.runners import Runner

from agent.config import GEMINI_MODEL, GEMINI_API_KEY, ADK_APP_NAME, ADK_USER_ID
from agent.schemas import BillExtractionResult
from agent.prompts import ROOT_AGENT_PROMPT
from agent.tools import process_pdf_document, identify_usage_charts, extract_chart_data

# ADK's LlmAgent resolves Gemini models via GOOGLE_API_KEY in the environment.
# Ensure it's set even if the caller only defined GEMINI_API_KEY.
import os
if GEMINI_API_KEY:
    os.environ.setdefault("GOOGLE_API_KEY", GEMINI_API_KEY)


# ── Agent ────────────────────────────────────────────────────────────────────
bill_agent = LlmAgent(
    name="bill_usage_extractor",
    model=GEMINI_MODEL,
    instruction=ROOT_AGENT_PROMPT,
    tools=[process_pdf_document, identify_usage_charts, extract_chart_data],
    output_schema=BillExtractionResult,
)

root_agent = bill_agent  # required by `adk web` CLI discovery
# ── Session service ──────────────────────────────────────────────────────────
session_service = InMemorySessionService()


# ── Main entry point (called from Streamlit or CLI) ──────────────────────────
async def run_extraction(pdf_path: str) -> tuple[BillExtractionResult, list[bytes]]:
    """
    Run the full bill extraction pipeline via the agent.
    The agent calls process_pdf_document, identify_usage_charts, and extract_chart_data.
    Returns (BillExtractionResult, confirmed_chart_images).
    """
    import uuid
    session_id = str(uuid.uuid4())

    await session_service.create_session(
        app_name=ADK_APP_NAME,
        user_id=ADK_USER_ID,
        session_id=session_id,
        state={},
    )

    runner = Runner(
        agent=bill_agent,
        app_name=ADK_APP_NAME,
        session_service=session_service,
    )

    from google.genai.types import Content, Part
    user_message = Content(
        role="user",
        parts=[Part(text=f"Extract usage data from this utility bill PDF: {pdf_path}")]
    )

    final_response = None
    async for event in runner.run_async(
        user_id=ADK_USER_ID,
        session_id=session_id,
        new_message=user_message,
    ):
        if event.is_final_response():
            if event.content and event.content.parts:
                final_response = event.content.parts[0].text
            else:
                print(f"[agent] final response event had no content: {event}")
        # no break — let the generator exhaust naturally to avoid cancelling ADK's root task

    if not final_response:
        raise RuntimeError(
            "Agent produced no structured response. "
            "A tool likely failed — check earlier output for error details."
        )

    result = BillExtractionResult.model_validate_json(final_response)

    session = await session_service.get_session(
        app_name=ADK_APP_NAME,
        user_id=ADK_USER_ID,
        session_id=session_id,
    )
    import base64
    confirmed_charts = [
        base64.b64decode(s) for s in session.state.get("confirmed_chart_images", [])
    ]

    return result, confirmed_charts