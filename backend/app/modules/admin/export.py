"""CSV answers. Limited to EXPORT_LIMIT rows; the filters of the list apply, so a larger set can be exported in parts."""

import csv
import io
from collections.abc import Iterable

from fastapi.responses import Response

EXPORT_LIMIT = 10_000


def _cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text  # spreadsheets run these as formulas


def csv_response(name: str, header: list[str], rows: Iterable[Iterable]) -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows([_cell(v) for v in row] for row in rows)
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"', "Cache-Control": "no-store"},
    )
