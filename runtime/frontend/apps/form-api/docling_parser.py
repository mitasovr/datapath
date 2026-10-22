#!/usr/bin/env python3
"""Extract tables from one local PDF and print the normalized JSON payload."""

from __future__ import annotations

import json
import math
import os
import sys
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat


def json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, datetime | date):
        return value.isoformat()
    if hasattr(value, "item"):
        return json_value(value.item())
    return str(value)


def table_name(table: Any, index: int) -> str:
    captions = getattr(table, "captions", None) or []
    if captions:
        text = getattr(captions[0], "text", None)
        if text:
            return str(text)
    provenance = getattr(table, "prov", None) or []
    if provenance:
        page_number = getattr(provenance[0], "page_no", None)
        if page_number is not None:
            return f"Page {page_number} table {index}"
    return f"Table {index}"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: docling_parser.py <pdf-path>")

    options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=True,
        ocr_options=RapidOcrOptions(backend="onnxruntime"),
    )
    artifacts_path = os.environ.get("DOCLING_ARTIFACTS_PATH")
    if artifacts_path:
        options.artifacts_path = Path(artifacts_path)
    # Keep stdout machine-readable even when OCR dependencies print diagnostics.
    with redirect_stdout(sys.stderr):
        converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )
        document = converter.convert(Path(sys.argv[1])).document
    result = []
    for index, table in enumerate(document.tables, start=1):
        frame = table.export_to_dataframe(doc=document)
        columns = [
            " / ".join(str(part) for part in column if str(part))
            if isinstance(column, tuple)
            else str(column)
            for column in frame.columns
        ]
        rows = [[json_value(value) for value in row] for row in frame.itertuples(index=False, name=None)]
        result.append({"name": table_name(table, index), "columns": columns, "rows": rows})
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
