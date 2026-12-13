import base64
import csv
import io
import zipfile

from fastapi import HTTPException
from openpyxl import load_workbook


def read_rows(text, xlsx, limit, delimiter="\t"):
    if not xlsx:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        if len(rows) > limit + 1:
            raise HTTPException(422, "Слишком много строк")
        return rows
    try:
        raw = base64.b64decode(xlsx, validate=True)
        if len(raw) > 2_000_000:
            raise ValueError()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(f.file_size for f in z.infolist()) > 16_000_000 or any(
                "vbaproject" in f.filename.lower() for f in z.infolist()
            ):
                raise ValueError()
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        sheet = wb.active
        if sheet.max_column and sheet.max_column > 10:
            raise ValueError()
        out = []
        for i, row in enumerate(sheet.iter_rows(max_col=sheet.max_column or 10)):
            if i > limit:
                raise ValueError()
            values = [str(c.value) if c.value is not None else "" for c in row]
            while values and values[-1] == "":
                values.pop()
            out.append(values)
        wb.close()
        return out
    except Exception:
        raise HTTPException(422, "Не удалось прочитать XLSX. Проверьте формат и ограничения объёма")
