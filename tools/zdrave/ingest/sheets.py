"""The sheets of a workbook as lists of rows: .xlsx with openpyxl, the older .xls with xlrd. Empty cells are None."""
import io

import openpyxl
import xlrd

from .pipeline import ShapeError


def sheets(data):
    """[(name, [row, ...])]; a cut or foreign file is a ShapeError."""
    try:
        if data.startswith(b'PK'):
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in book.worksheets]
        if data.startswith(b'\xd0\xcf\x11\xe0'):
            book = xlrd.open_workbook(file_contents=data)
            return [(s.name, [[None if v == '' else v for v in s.row_values(i)] for i in range(s.nrows)])
                    for s in book.sheets()]
    except Exception as e:
        raise ShapeError(f'файлът не се чете: {type(e).__name__}: {e}') from e
    raise ShapeError('не е Excel файл')


def text(value):
    return '' if value is None else ' '.join(str(value).split())
