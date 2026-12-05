from pathlib import Path
from xml.etree import ElementTree as Xml
from zipfile import ZipFile

import pytest

from analysis.industry import (
    RELATIONSHIP,
    SHEET_NAME,
    SHEET_TITLE,
    SPREADSHEET,
    Product,
    TradeTable,
    Transaction,
    column_name,
    load_trade_table,
    trade_paths,
)


def write_workbook(path: Path, title: str) -> None:
    sheet = Xml.Element(f"{SPREADSHEET}worksheet")
    data = Xml.SubElement(sheet, f"{SPREADSHEET}sheetData")
    rows: dict[int, Xml.Element] = {}

    def add_cell(reference: str, value: str | int) -> None:
        row_number = int(reference.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        if row_number not in rows:
            rows[row_number] = Xml.Element(f"{SPREADSHEET}row", {"r": str(row_number)})
        row = rows[row_number]
        if isinstance(value, int):
            cell = Xml.SubElement(row, f"{SPREADSHEET}c", {"r": reference})
            Xml.SubElement(cell, f"{SPREADSHEET}v").text = str(value)
        else:
            cell = Xml.SubElement(row, f"{SPREADSHEET}c", {"r": reference, "t": "inlineStr"})
            inline = Xml.SubElement(cell, f"{SPREADSHEET}is")
            Xml.SubElement(inline, f"{SPREADSHEET}t").text = value

    for row, label in enumerate((title, "2020년", "생산자가격", "단위 : 백만원"), 1):
        add_cell(f"A{row}", label)

    for index in range(33):
        code, name = f"X{index:02}", f"상품 {index:02}"
        row, column = index + 7, column_name(index + 3)
        add_cell(f"A{row}", code)
        add_cell(f"B{row}", name)
        add_cell(f"{column}5", code)
        add_cell(f"{column}6", name)

    for row in range(7, 40):
        for column_number in range(3, 36):
            cell = f"{column_name(column_number)}{row}"
            add_cell(cell, {"C7": -12, "D7": 42}.get(cell, 0))

    add_cell("AJ7", 999)
    add_cell("C40", 999)
    data.extend(rows[number] for number in sorted(rows))
    with ZipFile(path, "w") as workbook:
        workbook.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{SPREADSHEET[1:-1]}" xmlns:r="{RELATIONSHIP[1:-1]}">'
            f'<sheets><sheet name="{SHEET_NAME}" r:id="rId1"/></sheets></workbook>',
        )
        workbook.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        workbook.writestr("xl/sharedStrings.xml", f'<sst xmlns="{SPREADSHEET[1:-1]}"/>')
        workbook.writestr("xl/worksheets/sheet1.xml", Xml.tostring(sheet))


def test_load_preserves_signed_cells_and_excludes_aggregates(tmp_path: Path) -> None:
    workbook = tmp_path / "national.xlsx"
    write_workbook(workbook, SHEET_TITLE)

    table = load_trade_table(workbook)

    assert len(table.products) == 33
    assert len(table.transactions) == 33 * 33
    assert table.transactions[:2] == (
        Transaction("X00", "X00", -12, "C7"),
        Transaction("X00", "X01", 42, "D7"),
    )
    assert table.transactions[-1].cell == "AI39"
    assert len(table.source_sha256) == 64


def test_rejects_regional_trade_table(tmp_path: Path) -> None:
    workbook = tmp_path / "regional.xlsx"
    write_workbook(workbook, "지역산업연관표_투입산출표(2020년 가격)")

    with pytest.raises(ValueError, match="national 2020"):
        load_trade_table(workbook)


def test_paths_omit_zeroes_and_two_hop_cycles_without_adjusting_amounts() -> None:
    self_trade = Transaction("A", "A", 10, "C7")
    first = Transaction("A", "B", -3, "D7")
    second = Transaction("B", "C", 8, "E8")
    table = TradeTable(
        "fixture",
        (Product("A", "농림수산품"), Product("B", "광산품"), Product("C", "음식료품")),
        (
            self_trade, first, second, Transaction("A", "C", 0, "E7"),
            Transaction("B", "A", 4, "C8"), Transaction("B", "B", 7, "D8"),
        ),
    )

    assert list(trade_paths(table, "A", 1)) == [(self_trade,), (first,)]
    assert list(trade_paths(table, "A", 2)) == [(self_trade,), (first,), (first, second)]
    with pytest.raises(ValueError, match="Unknown BOK product code"):
        list(trade_paths(table, "missing"))
