"""导出渲染器的产物级用例（issue #17）。

验的是"文件拿到手能不能用"：CSV 的 BOM 与公式注入、XLSX 的包结构与单元格类型。
XLSX 用标准库解包读回（不引第二个 Excel 依赖）——读的是产物本身，不是渲染器的自述。
"""

from __future__ import annotations

import csv
import io
import zipfile
from decimal import Decimal
from xml.etree import ElementTree

import pytest

from app.modules.grades.exporters import (
    CSV_CONTENT_TYPE,
    XLSX_CONTENT_TYPE,
    ExportDataset,
    render_csv,
    render_xlsx,
)

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _dataset() -> ExportDataset:
    return ExportDataset(
        sheet_name="成绩",
        headers=["学号", "姓名", "总分", "得分率"],
        rows=[
            ["S00001", "张三", 90.0, 0.9],
            ["S00002", "李四", 60.0, None],
        ],
        meta=[("实验任务", "1 RC 电路"), ("行数", "2")],
    )


def _csv_rows(body: bytes) -> list[list[str]]:
    text = body.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline="")))


def _xlsx_cells(body: bytes, part: str) -> dict[str, str]:
    """按单元格地址读回文本（共享字符串已解引用），空单元格不出现在字典里。"""
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [
                "".join(node.text or "" for node in item.iter(f"{NS}t"))
                for item in root.findall(f"{NS}si")
            ]
        sheet = ElementTree.fromstring(archive.read(part))
        cells: dict[str, str] = {}
        for cell in sheet.iter(f"{NS}c"):
            ref = cell.get("r") or ""
            kind = cell.get("t")
            if kind == "inlineStr":
                inline = cell.find(f"{NS}is")
                text = (
                    "".join(node.text or "" for node in inline.iter(f"{NS}t"))
                    if inline is not None
                    else ""
                )
            else:
                value = cell.find(f"{NS}v")
                text = value.text or "" if value is not None else ""
                if kind == "s":
                    text = shared[int(text)]
            cells[ref] = text
        return cells


def _sheet_parts(body: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            rel.get("Id"): rel.get("Target") or ""
            for rel in rels.iter(
                "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
            )
        }
        out: dict[str, str] = {}
        for sheet in workbook.iter(f"{NS}sheet"):
            rid = sheet.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            )
            target = targets.get(rid or "", "")
            out[sheet.get("name") or ""] = "xl/" + target.lstrip("/")
        return out


# ------------------------------------------------------------------ CSV


def test_csv_starts_with_bom_and_roundtrips_chinese() -> None:
    body = render_csv(_dataset())
    assert body.startswith(b"\xef\xbb\xbf")
    assert CSV_CONTENT_TYPE == "text/csv; charset=utf-8"
    rows = _csv_rows(body)
    assert rows[0] == ["学号", "姓名", "总分", "得分率"]
    assert rows[1] == ["S00001", "张三", "90.0", "0.9"]
    assert rows[2] == ["S00002", "李四", "60.0", ""]  # None → 空单元格，不是 "None"
    assert body.decode("utf-8-sig").count("\n") == 3


def test_csv_quotes_separators_and_newlines_inside_cells() -> None:
    dataset = ExportDataset(
        sheet_name="成绩",
        headers=["批语"],
        rows=[['含逗号, 与引号" 的批语\n第二行']],
    )
    assert _csv_rows(render_csv(dataset))[1] == ['含逗号, 与引号" 的批语\n第二行']


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_csv_neutralises_formula_injection(prefix: str) -> None:
    dataset = ExportDataset(
        sheet_name="成绩",
        headers=[f"{prefix}cmd|' /C calc'!A0"],
        rows=[[f'{prefix}HYPERLINK("http://evil","x")']],
    )
    rows = _csv_rows(render_csv(dataset))
    assert rows[0][0].startswith("'")
    assert rows[1][0].startswith("'")
    assert rows[1][0] == "'" + f'{prefix}HYPERLINK("http://evil","x")'


def test_csv_leaves_numbers_numeric() -> None:
    """数值单元格不加前缀：加了就把分数变成文本，Excel 里没法再算。"""
    dataset = ExportDataset(sheet_name="成绩", headers=["总分"], rows=[[80.0], [0], [None]])
    rows = _csv_rows(render_csv(dataset))
    assert [row[0] for row in rows[1:]] == ["80.0", "0", ""]


def test_csv_is_deterministic() -> None:
    assert render_csv(_dataset()) == render_csv(_dataset())


# ------------------------------------------------------------------ XLSX


def test_xlsx_is_a_readable_workbook_with_expected_cells() -> None:
    body = render_xlsx(_dataset())
    assert XLSX_CONTENT_TYPE.endswith("spreadsheetml.sheet")
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
    assert {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml"} <= names

    parts = _sheet_parts(body)
    assert list(parts) == ["成绩", "统计口径"]
    cells = _xlsx_cells(body, parts["成绩"])
    assert cells["A1"] == "学号"
    assert cells["B2"] == "张三"
    assert cells["C2"] == "90"
    assert cells["D2"] == "0.9"
    assert "D3" not in cells  # None 不写单元格，而不是写 0


def test_xlsx_keeps_numbers_as_numbers_and_guards_strings() -> None:
    dataset = ExportDataset(
        sheet_name="成绩",
        headers=["姓名", "=维度"],
        rows=[["=cmd", 12.5], [Decimal("30.00"), -1]],
    )
    body = render_xlsx(dataset)
    part = _sheet_parts(body)["成绩"]
    cells = _xlsx_cells(body, part)
    assert cells["A2"] == "'=cmd"
    assert cells["B1"] == "'=维度"
    assert cells["B2"] == "12.5"
    assert cells["A3"] == "30.00"  # Decimal 走字符串分支，保留两位小数原值
    assert cells["B3"] == "-1"  # 数值即使为负也不加前缀

    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        sheet = ElementTree.fromstring(archive.read(part))
    kinds = {cell.get("r"): cell.get("t") for cell in sheet.iter(f"{NS}c")}
    assert kinds["B2"] is None  # 无 t 属性即数值单元格
    assert kinds["A2"] == "s"


def test_xlsx_second_sheet_carries_the_definitions() -> None:
    body = render_xlsx(_dataset())
    cells = _xlsx_cells(body, _sheet_parts(body)["统计口径"])
    assert cells["A1"] == "项" and cells["B1"] == "口径"
    assert cells["A2"] == "实验任务" and cells["B2"] == "1 RC 电路"
    assert cells["A3"] == "行数" and cells["B3"] == "2"


def test_xlsx_freezes_the_header_row() -> None:
    body = render_xlsx(_dataset())
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        sheet = ElementTree.fromstring(archive.read(_sheet_parts(body)["成绩"]))
    pane = sheet.find(f"{NS}sheetViews/{NS}sheetView/{NS}pane")
    assert pane is not None
    assert pane.get("ySplit") == "1"
    assert pane.get("state") == "frozen"


def test_xlsx_without_meta_has_a_single_sheet() -> None:
    dataset = ExportDataset(sheet_name="成绩", headers=["学号"], rows=[["S00001"]])
    assert list(_sheet_parts(render_xlsx(dataset))) == ["成绩"]
