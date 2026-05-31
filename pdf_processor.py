# pdf_processor.py
import fitz
from pathlib import Path
from docling.document_converter import DocumentConverter
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.base_models import InputFormat
from docling.document_converter import PdfFormatOption
from docling_core.types.doc import PictureItem

from agent.config import MIN_PICTURE_WIDTH, MIN_PICTURE_HEIGHT, PDF_RENDER_SCALE
import os
from dotenv import load_dotenv
load_dotenv()
print("GOOGLE_API_KEY loaded:", os.getenv("GOOGLE_API_KEY", "NOT FOUND")[:10], "...")
print("GEMINI_API_KEY loaded:", os.getenv("GEMINI_API_KEY", "NOT FOUND")[:10], "...")

def _get_docling_converter() -> DocumentConverter:
    """Lightweight Docling converter — layout detection only, no OCR, no VLM."""
    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.do_table_structure = False
    pipeline_options.generate_picture_images = False

    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
        }
    )


def _extract_pictures(doc_result) -> list[dict]:
    """Extract picture bboxes and page numbers from Docling result."""
    pictures = []
    for item, _ in doc_result.document.iterate_items():
        if isinstance(item, PictureItem):
            prov = item.prov[0]
            pictures.append({
                "page": prov.page_no,
                "bbox": prov.bbox,
            })
    return pictures


def _size_filter(pictures: list[dict], pdf: fitz.Document) -> list[dict]:
    """Stage 1: drop anything that cannot possibly be a usage chart."""
    candidates = []
    for pic in pictures:
        page = pdf[pic["page"] - 1]
        h = page.rect.height
        b = pic["bbox"]

        # convert Docling BOTTOMLEFT origin → PyMuPDF TOPLEFT origin
        rect = fitz.Rect(b.l, h - b.t, b.r, h - b.b)
        w_px = (rect.width) * PDF_RENDER_SCALE
        h_px = (rect.height) * PDF_RENDER_SCALE

        if w_px >= MIN_PICTURE_WIDTH and h_px >= MIN_PICTURE_HEIGHT:
            pic["rect"] = rect
            candidates.append(pic)

    return candidates


def _crop_to_bytes(pdf: fitz.Document, candidates: list[dict]) -> list[bytes]:
    """Render each candidate region to PNG bytes in memory."""
    mat = fitz.Matrix(PDF_RENDER_SCALE, PDF_RENDER_SCALE)
    result = []
    for pic in candidates:
        page = pdf[pic["page"] - 1]
        pix = page.get_pixmap(matrix=mat, clip=pic["rect"])
        result.append(pix.tobytes("png"))
    return result


def process_pdf(pdf_path: str) -> tuple[str, list[bytes]]:
    """
    Main entry point. Takes a PDF path, returns:
    - markdown: full bill text extracted by Docling
    - candidate_images: list of PNG bytes that pass size filter
    """
    pdf_path = Path(pdf_path)

    # Docling pass — layout detection + markdown extraction
    converter = _get_docling_converter()
    doc_result = converter.convert(str(pdf_path))

    # markdown for root agent (account number, billing date, usage tables)
    markdown = doc_result.document.export_to_markdown()

    # picture bboxes
    pictures = _extract_pictures(doc_result)

    # PyMuPDF for cropping
    pdf = fitz.open(str(pdf_path))

    # stage 1 size filter
    candidates = _size_filter(pictures, pdf)

    # render to bytes — no disk writes
    candidate_images = _crop_to_bytes(pdf, candidates)

    pdf.close()

    return markdown, candidate_images