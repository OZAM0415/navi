"""Read the BOK 2020 producer-price table and trace published trade links."""

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from hashlib import file_digest
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

SHEET_NAME = "A표_총거래표(생산자)"
SHEET_TITLE = "투입산출표_총거래표(2020년 가격)"
SOURCE_URL = (
    "https://stat.kosis.kr/nsibsHtmlSvc/fileView/FileStbl/fileStblView.do"
    "?conn_path=E1&in_org_id=301&in_tbl_id=DT_301010_FILE2020&tab_yn=N"
)
DATA_ROWS = range(7, 40)
DATA_COLUMNS = range(3, 36)
SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELATIONSHIP = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


@dataclass(frozen=True)
class Product:
    code: str
    name: str


@dataclass(frozen=True)
class Transaction:
    supplier_code: str
    using_code: str
    amount_million_krw: int
    cell: str


@dataclass(frozen=True)
class TradeTable:
    source_sha256: str
    products: tuple[Product, ...]
    transactions: tuple[Transaction, ...]


def read_xml(archive: ZipFile, member: str) -> ElementTree.Element:
    if archive.getinfo(member).file_size > 4 * 1024 * 1024:
        raise ValueError(f"Unexpected XML size for {member}")
    data = archive.read(member)
    if b"<!DOCTYPE" in data.upper():
        raise ValueError(f"Unexpected XML doctype in {member}")
    return ElementTree.fromstring(data)


def trade_sheet(archive: ZipFile) -> ElementTree.Element:
    workbook = read_xml(archive, "xl/workbook.xml")
    sheet = workbook.find(f"{SPREADSHEET}sheets/{SPREADSHEET}sheet[@name='{SHEET_NAME}']")
    if sheet is None:
        raise ValueError(f"Expected the sheet {SHEET_NAME}")

    relationship_id = sheet.attrib[f"{RELATIONSHIP}id"]
    relations = read_xml(archive, "xl/_rels/workbook.xml.rels")
    relation = relations.find(f"{{*}}Relationship[@Id='{relationship_id}']")
    if relation is None:
        raise ValueError("The workbook does not identify the trade sheet file")
    target = relation.attrib["Target"]
    member = PurePosixPath(target.lstrip("/")) if target.startswith("/") else PurePosixPath("xl") / target
    if member.parts[:2] != ("xl", "worksheets") or ".." in member.parts:
        raise ValueError("Unexpected trade sheet path")
    return read_xml(archive, str(member))


def column_name(number: int) -> str:
    name = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def cell_text(cell: ElementTree.Element, shared_strings: list[str]) -> str:
    value = cell.findtext(f"{SPREADSHEET}v", default="")
    if cell.get("t") == "s":
        index = int(value)
        if not 0 <= index < len(shared_strings):
            raise ValueError("Invalid shared string reference")
        return shared_strings[index]
    if cell.get("t") == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(f"{SPREADSHEET}t"))
    return value


def transaction_amount(cell: ElementTree.Element) -> int:
    reference = cell.attrib["r"]
    if cell.get("t") not in (None, "n") or cell.find(f"{SPREADSHEET}f") is not None:
        raise ValueError(f"Expected a published numeric amount at {reference}")
    try:
        amount = Decimal(cell.findtext(f"{SPREADSHEET}v", default=""))
    except InvalidOperation as error:
        raise ValueError(f"Invalid transaction amount at {reference}") from error
    if not amount.is_finite() or amount != amount.to_integral_value() or not -(2**63) <= amount < 2**63:
        raise ValueError(f"Expected a signed 64-bit integer in million KRW at {reference}")
    return int(amount)


def load_trade_table(path: Path) -> TradeTable:
    with path.open("rb") as source:
        checksum = file_digest(source, "sha256").hexdigest()
        source.seek(0)
        with ZipFile(source) as archive:
            shared_strings = [
                "".join(text.text or "" for text in item.iter(f"{SPREADSHEET}t"))
                for item in read_xml(archive, "xl/sharedStrings.xml")
            ]
            sheet = trade_sheet(archive)

    cells = {cell.attrib["r"]: cell for cell in sheet.iter(f"{SPREADSHEET}c")}
    title, year, price_basis, unit = (cell_text(cells[f"A{row}"], shared_strings) for row in range(1, 5))
    if (title.strip(), year.strip(), price_basis.strip(), unit.replace(" ", "")) != (
        SHEET_TITLE,
        "2020년",
        "생산자가격",
        "단위:백만원",
    ):
        raise ValueError("Expected the national 2020 producer-price table in million KRW")

    columns = tuple(column_name(number) for number in DATA_COLUMNS)
    products = tuple(
        Product(
            cell_text(cells[f"A{row}"], shared_strings).strip(),
            cell_text(cells[f"B{row}"], shared_strings).strip(),
        )
        for row in DATA_ROWS
    )
    column_products = tuple(
        Product(
            cell_text(cells[f"{column}5"], shared_strings).strip(),
            cell_text(cells[f"{column}6"], shared_strings).strip(),
        )
        for column in columns
    )
    if (
        products != column_products
        or len({product.code for product in products}) != len(DATA_ROWS)
        or any(not product.code or not product.name for product in products)
    ):
        raise ValueError("The 33 supply and use product headers must match and be unique")

    transactions = []
    for row, supplier in zip(DATA_ROWS, products, strict=True):
        for column, user in zip(columns, products, strict=True):
            reference = f"{column}{row}"
            transactions.append(
                Transaction(supplier.code, user.code, transaction_amount(cells[reference]), reference)
            )
    return TradeTable(checksum, products, tuple(transactions))


def trade_paths(table: TradeTable, supplier_code: str, max_hops: int = 2) -> Iterator[tuple[Transaction, ...]]:
    """Return direct links and optionally two-link paths with distinct vertices."""
    if max_hops not in (1, 2):
        raise ValueError("max_hops must be 1 or 2")
    if supplier_code not in {product.code for product in table.products}:
        raise ValueError(f"Unknown BOK product code: {supplier_code}")

    outgoing: dict[str, list[Transaction]] = defaultdict(list)
    for transaction in table.transactions:
        if transaction.amount_million_krw != 0:
            outgoing[transaction.supplier_code].append(transaction)

    for first in outgoing[supplier_code]:
        yield (first,)
        if max_hops == 2 and first.using_code != supplier_code:
            for second in outgoing[first.using_code]:
                if second.using_code not in (supplier_code, first.using_code):
                    yield first, second


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--supplier-code", help="return paths for a BOK product code")
    parser.add_argument("--max-hops", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    try:
        table = load_trade_table(args.workbook)
        result: dict[str, object] = {
            "schema_version": 1,
            "source": {
                "publisher": "한국은행",
                "distributor": "KOSIS",
                "url": SOURCE_URL,
                "sha256": table.source_sha256,
                "reference_year": 2020,
                "price_basis": "producer_price",
                "unit": "million_KRW",
                "sheet": SHEET_NAME,
                "transaction_range": "C7:AI39",
            },
            "products": [asdict(product) for product in table.products],
        }
        if args.supplier_code is None:
            result["transactions"] = [asdict(item) for item in table.transactions]
        else:
            result["supplier_code"] = args.supplier_code
            result["max_hops"] = args.max_hops
            result["trade_paths"] = [
                [asdict(link) for link in route]
                for route in trade_paths(table, args.supplier_code, args.max_hops)
            ]
    except (OSError, BadZipFile, ElementTree.ParseError, KeyError, ValueError) as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
