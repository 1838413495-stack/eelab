"""成绩导出文件的纯渲染（issue #17）。

数据集 → 字节。两个渲染器都是确定性函数：同一份输入永远产出同一内容，
导出可复核这条验收靠它和 stats 的口径定义共同成立。

CSV 的两个坑都在这层处理：

- **BOM**：Excel（Windows 记事本同理）对无 BOM 的 UTF-8 CSV 会按本地代码页猜，
  中文直接乱码。验收要点"导出格式可用"最先撞的就是它。
- **公式注入**：姓名、批语都是用户输入，以 ``= + - @`` 或制表符开头的单元格会被
  Excel 当公式执行。字符串单元格与表头（维度名同样是教师输入）统一过 ``_guard``，
  注入面在产物层封死。
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any

import xlsxwriter

CSV_CONTENT_TYPE = "text/csv; charset=utf-8"
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_CSV_BOM = b"\xef\xbb\xbf"
_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True, slots=True)
class ExportDataset:
    sheet_name: str
    headers: list[str]
    rows: list[list[Any]]
    #: XLSX 第二页的口径说明；CSV 保持纯净（首行即表头），口径通过导出记录接口回查。
    meta: list[tuple[str, str]] = field(default_factory=list)


def _guard(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(_INJECTION_PREFIXES):
        return "'" + value
    return value


def _cell(value: Any) -> str:
    return "" if value is None else str(value)


def render_csv(dataset: ExportDataset) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow([_guard(header) for header in dataset.headers])
    for row in dataset.rows:
        writer.writerow([_guard(cell) for cell in row])
    return _CSV_BOM + buffer.getvalue().encode("utf-8")


def render_xlsx(dataset: ExportDataset) -> bytes:
    stream = io.BytesIO()
    workbook = xlsxwriter.Workbook(stream, {"in_memory": True, "default_date_format": "yyyy-mm-dd"})
    try:
        header_format = workbook.add_format({"bold": True, "valign": "vcenter"})
        sheet = workbook.add_worksheet(dataset.sheet_name[:31] or "grades")
        sheet.freeze_panes(1, 0)
        for column, header in enumerate(dataset.headers):
            sheet.write(0, column, _guard(header), header_format)
        for row_index, row in enumerate(dataset.rows, start=1):
            for column, value in enumerate(row):
                if value is None:
                    continue
                if isinstance(value, bool):
                    sheet.write_boolean(row_index, column, value)
                elif isinstance(value, int | float):
                    sheet.write_number(row_index, column, value)
                else:
                    sheet.write_string(row_index, column, str(_guard(value)))
        if dataset.meta:
            meta_sheet = workbook.add_worksheet("统计口径")
            meta_sheet.set_column(0, 0, 24)
            meta_sheet.set_column(1, 1, 110)
            meta_sheet.write(0, 0, "项", header_format)
            meta_sheet.write(0, 1, "口径", header_format)
            for index, (key, value) in enumerate(dataset.meta, start=1):
                meta_sheet.write_string(index, 0, key)
                meta_sheet.write_string(index, 1, value)
    finally:
        workbook.close()
    return stream.getvalue()
