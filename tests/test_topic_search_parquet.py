import pytest


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession

    session = (SparkSession.builder.master("local[2]").appName("f01-parquet-readback-test")
               .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "2").getOrCreate())
    try:
        yield session
    finally:
        session.stop()


def test_verified_parquet_uses_content_and_multiplicity(spark, tmp_path):
    from jobs.batch.topic_search_snapshot import validate_parquet

    def check(name, source, expected_count=2):
        path = tmp_path / name
        source.write.parquet(str(path))
        validate_parquet(expected, spark.read.parquet(str(path)), "topics", expected_count)

    expected = spark.createDataFrame([("a", [1.0, 0.0]), ("b", [0.0, 1.0])],
                                     "topic_id string, vector array<double>")
    check("valid", expected.orderBy("topic_id", ascending=False))
    for name, source in (
        ("missing", expected.where("topic_id = 'a'")),
        ("duplicates", expected.where("topic_id = 'a'").union(expected.where("topic_id = 'a'"))),
        ("changed", expected.selectExpr("topic_id", "array(1D, 0D) AS vector")),
        ("same_incomplete", expected.where("topic_id = 'a'")),
    ):
        with pytest.raises(ValueError, match="pinned population"):
            check(name, source)
    incomplete = expected.where("topic_id = 'a'")
    with pytest.raises(ValueError, match="pinned population"):
        validate_parquet(incomplete, incomplete, "topics", 2)
