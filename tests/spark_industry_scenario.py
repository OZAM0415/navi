"""Join synthetic event vectors with the real BOK workbook and pinned Gold."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from pyspark.sql import SparkSession

from analysis.industry import load_trade_table
from analysis.industry_mapping import CLASSIFICATION, UNIT
from jobs.batch.gold import read_current
from jobs.batch.industry_mapping import TABLES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold_fixture", type=Path)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    fixture = args.gold_fixture
    trend, = (fixture / "gold/v1").iterdir()
    properties = ("A", "C01", "C05")
    table = load_trade_table(args.workbook)
    labels = {product.code: product.name for product in table.products}
    profiles = args.output / "profiles.json"
    space = json.loads((fixture / "space.json").read_text())
    padding = [0.0] * (space["dimension"] - 3)
    profiles.write_text(json.dumps({
        "schema_version": 1, "classification": CLASSIFICATION, "space": space,
        "profiles": [{"code": code, "description": f"{labels[code]} 합성 설명", "description_ref": f"fixture:{code}", "vector": vec + padding}
                     for code, vec in zip(properties, ([1, 0, 0], [0.8, 0.6, 0], [0, 0, 1]), strict=True)],
    }, ensure_ascii=False))
    command = [
        sys.executable, "-B", "-m", "jobs.batch.industry_mapping", "--gold-root", str(trend),
        "--catalog-root", str(fixture / "catalog"), "--output-root", str(args.output / "industry"),
        "--workbook", str(args.workbook), "--profiles", str(profiles), "--space", str(fixture / "space.json"),
        "--event-policy", str(fixture / "policy.json"), "--min-score", "0.8", "--max-matches", "3", "--explain",
    ]
    results = []
    for index in range(2):
        process = subprocess.run(command, capture_output=True, text=True)
        if process.returncode:
            print(process.stderr, file=sys.stderr)
            process.check_returncode()
        (args.output / f"spark-plan-{index}.log").write_text(process.stdout)
        results.append(next(json.loads(line) for line in process.stdout.splitlines() if line.startswith("{")))
    first, replay = results
    assert first["promoted"] and replay["reused"] and first["generation"] == replay["generation"]
    gold = read_current(trend)
    output_root = Path(first["gold_path"])
    industry = read_current(output_root, tables=TABLES)
    assert industry["identity"]["gold_generation"] == gold["generation"]
    assert industry["identity"]["catalog_generation"] == gold["identity"]["catalog_generation"]

    spark = SparkSession.builder.appName("verify-industry-gold").getOrCreate()
    try:
        root = output_root / "generations" / first["generation"]
        mappings = spark.read.parquet(str(root / TABLES[0]))
        paths = spark.read.parquet(str(root / TABLES[1]))
        edges = spark.read.parquet(str(root / TABLES[2]))
        nodes = spark.read.parquet(str(root / TABLES[3]))
        assert {row.industry_code for row in mappings.select("industry_code").collect()} == {"A", "C01"}
        observed = edges.select("cell", "amount_million_krw", "supplier_code", "using_code", "unit").collect()
        cells = {row.cell: row for row in observed}
        assert len(observed) == len(cells)
        source = {row.cell: row for row in table.transactions}
        for cell, row in cells.items():
            original = source[cell]
            assert (row.amount_million_krw, row.supplier_code, row.using_code, row.unit) == (
                original.amount_million_krw, original.supplier_code, original.using_code, UNIT,
            )
        assert cells["E7"].supplier_code == "A" and cells["E7"].using_code == "C01"
        assert cells["I9"].supplier_code == "C01" and cells["I9"].using_code == "C05"
        linked = paths.where("anchor_industry_code = 'A' AND path_codes = array('A', 'C01', 'C05')").first()
        assert linked.direction == "supply_downstream" and linked.hop_count == 2
        assert [link.cell for link in linked.links] == ["E7", "I9"]
        print(json.dumps({
            "matched_products": ["A", "C01"], "gold_generation": gold["generation"],
            "analysis_generation": first["generation"], "paths": paths.count(),
            "edges": len(observed), "nodes": nodes.count(),
            "negative_edges": sum(row.amount_million_krw < 0 for row in observed),
            "E7": cells["E7"].amount_million_krw, "I9": cells["I9"].amount_million_krw,
            "unit": UNIT, "rerun": "reused",
        }, sort_keys=True))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
