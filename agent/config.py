# agent/config.py
import os
from dotenv import load_dotenv

load_dotenv()

# Model
GEMINI_MODEL = "gemini-2.5-flash"

# Gemini API — ADK and google-genai both expect GOOGLE_API_KEY
GEMINI_API_KEY = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")

# PDF Processing
MIN_PICTURE_WIDTH = 100   # px - stage 1 size filter
MIN_PICTURE_HEIGHT = 100  # px - stage 1 size filter
PDF_RENDER_SCALE = 3.0    # PyMuPDF render scale for chart crops

# ADK Agent
ADK_APP_NAME = "bill_usage_extractor"
ADK_USER_ID = "demo_user"
ADK_SESSION_ID = "demo_session"

# Docling — local model cache path (avoids HuggingFace download on every cold start)
DOCLING_MODELS_PATH = os.getenv(
    "DOCLING_MODELS_PATH",
    os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
)