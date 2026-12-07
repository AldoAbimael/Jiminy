"""
Módulo central de lógica y procesamiento de datos para EnglishFlow.
"""

from core.pdf_parser import (
    init_default_data,
    load_vocabulary,
    load_verbs,
    parse_vocabulary_pdf,
    parse_verbs_pdf,
    scan_and_sync_all_pdfs,
    assign_grammatical_category,
    generate_context_sentence,
    get_book_for_lesson,
    get_lesson_range,
    PDFS_DIR,
    VOCABULARY_JSON,
)

__all__ = [
    "init_default_data",
    "load_vocabulary",
    "load_verbs",
    "parse_vocabulary_pdf",
    "parse_verbs_pdf",
    "scan_and_sync_all_pdfs",
    "assign_grammatical_category",
    "generate_context_sentence",
    "get_book_for_lesson",
    "get_lesson_range",
    "PDFS_DIR",
    "VOCABULARY_JSON",
]

