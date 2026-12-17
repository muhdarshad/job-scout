"""Excel workbooks from scraped rows, written so scraped text can never run as a formula."""
import io

CELL_LIMIT = 32767  # Excel's maximum characters per cell


def safe_workbook(rows, columns, sheet_title='Jobs', long_column='description'):
    """Workbook bytes with one header row and one row per dict in `rows`.

    Every string is stored as plain text (never a formula), illegal XML characters are removed, and
    `long_column` is continued in extra columns when it exceeds Excel's cell limit.
    """
    import openpyxl
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = sheet_title
    columns = list(columns)
    rows = [dict(row) for row in rows]
    if long_column in columns:
        for row in rows:
            row[long_column] = ILLEGAL_CHARACTERS_RE.sub('', row.get(long_column) or '')
        # Excel cells hold at most 32,767 characters; retain long text in continuations.
        parts = max([1, *((len(row[long_column]) + CELL_LIMIT - 1) // CELL_LIMIT for row in rows)])
        columns += [f'{long_column}_continued_{part}' for part in range(2, parts + 1)]
        for row in rows:
            text = row[long_column]
            for part in range(1, parts + 1):
                name = long_column if part == 1 else f'{long_column}_continued_{part}'
                row[name] = text[(part - 1) * CELL_LIMIT:part * CELL_LIMIT]
    sheet.append(columns)
    for row in rows:
        values = [row.get(k, '') for k in columns]
        values = [ILLEGAL_CHARACTERS_RE.sub('', value) if isinstance(value, str) else value for value in values]
        sheet.append(values)
        # Scraped text must never become an executable spreadsheet formula.
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    data = io.BytesIO()
    workbook.save(data)
    return data.getvalue()
