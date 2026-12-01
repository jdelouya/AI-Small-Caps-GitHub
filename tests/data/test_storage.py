from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.data.conftest import BarsFactory
from trading.data.quality import DataQualityError
from trading.data.schema import SchemaError, Timeframe, validate_schema
from trading.data.storage import ParquetStore, Provenance

PROV = Provenance(
    source="synthetic",
    license="test-only",
    url=None,
    downloaded_at_utc=datetime(2024, 6, 1, 12, 0, tzinfo=UTC),
)


def test_roundtrip_preserves_values_and_dtypes(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    df = make_bars(n=10)
    store.write(df, PROV)
    out = store.read("ABCD", Timeframe.DAILY)
    validate_schema(out)
    assert str(out["ts_utc"].dtype) == "datetime64[ns, UTC]"
    pd.testing.assert_frame_equal(
        out.reset_index(drop=True),
        df.astype({"ts_utc": out["ts_utc"].dtype, "ingested_at_utc": out["ts_utc"].dtype}),
        check_dtype=False,
    )
    assert out["adjusted"].dtype == bool


def test_partition_layout(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    df = pd.concat(
        [make_bars(start="2023-12-28", n=4), make_bars(timeframe="1m", n=3)],
        ignore_index=True,
    )
    result = store.write(df, PROV)
    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.parquet"))
    assert files == [
        "timeframe=1d/symbol=ABCD/year=2023/part.parquet",
        "timeframe=1d/symbol=ABCD/year=2024/part.parquet",
        "timeframe=1m/symbol=ABCD/year=2024/part.parquet",
    ]
    assert result.rows_written == 7
    assert len(result.partitions) == 3


def test_provenance_recorded_per_partition(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    store.write(make_bars(n=3), PROV)
    store.write(make_bars(start="2024-02-01", n=2), PROV)
    records = store.read_provenance("ABCD", Timeframe.DAILY)
    assert len(records) == 2
    first = records[0]
    assert first["source"] == "synthetic"
    assert first["license"] == "test-only"
    assert first["downloaded_at_utc"] == "2024-06-01T12:00:00+00:00"
    assert first["rows"] == 3
    assert first["written_at_utc"].endswith("+00:00")
    # the file itself is plain JSON next to the data
    raw = tmp_path / "timeframe=1d/symbol=ABCD/year=2024/_provenance.json"
    assert len(json.loads(raw.read_text())) == 2


def test_quality_errors_block_write(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    df = make_bars()
    df.loc[0, "close"] = np.nan
    with pytest.raises(DataQualityError) as exc:
        store.write(df, PROV)
    assert not exc.value.report.ok
    assert list(tmp_path.rglob("*")) == []  # nothing written (fail-closed)


def test_quality_warnings_do_not_block_write(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    df = make_bars()
    df.loc[0, "volume"] = 0.0
    result = store.write(df, PROV)
    assert result.rows_written == 5
    assert result.report.counts() == {"zero_volume": 1}


def test_schema_errors_block_write(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    with pytest.raises(SchemaError):
        store.write(make_bars().drop(columns=["source"]), PROV)
    assert list(tmp_path.rglob("*")) == []


def test_source_must_match_provenance(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    with pytest.raises(ValueError, match="source"):
        store.write(make_bars(source="other"), PROV)


def test_overlapping_write_replaces_and_counts(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    store.write(make_bars(n=5), PROV)
    newer = make_bars(start="2024-01-04", n=4)  # overlaps 3 bars, adds 1
    newer[["open", "high", "low", "close"]] += 1.0
    newer["ingested_at_utc"] = pd.Timestamp("2024-07-01", tz="UTC")
    result = store.write(newer, PROV)
    assert result.duplicates_replaced == 3
    out = store.read("ABCD", Timeframe.DAILY)
    assert len(out) == 6
    assert out["ts_utc"].is_monotonic_increasing
    assert not out.duplicated(["symbol", "timeframe", "ts_utc"]).any()
    replaced = out[out["ts_utc"] == pd.Timestamp("2024-01-04", tz="UTC")].iloc[0]
    assert replaced["close"] == pytest.approx(newer.loc[0, "close"])
    assert replaced["ingested_at_utc"] == pd.Timestamp("2024-07-01", tz="UTC")


def test_read_with_interval(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    store.write(make_bars(start="2023-12-28", n=6), PROV)
    out = store.read(
        "ABCD",
        Timeframe.DAILY,
        start_utc=datetime(2023, 12, 29, tzinfo=UTC),
        end_utc=datetime(2024, 1, 3, tzinfo=UTC),
    )
    assert list(out["ts_utc"]) == [
        pd.Timestamp("2023-12-29", tz="UTC"),
        pd.Timestamp("2024-01-01", tz="UTC"),
        pd.Timestamp("2024-01-02", tz="UTC"),
    ]


def test_read_rejects_naive_bounds(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="timezone"):
        ParquetStore(tmp_path).read("ABCD", Timeframe.DAILY, start_utc=datetime(2024, 1, 1))


def test_read_unknown_symbol_returns_empty(tmp_path: Path) -> None:
    out = ParquetStore(tmp_path).read("NONE", Timeframe.MINUTE)
    assert len(out) == 0
    validate_schema(out)


def test_no_temporary_files_left(tmp_path: Path, make_bars: BarsFactory) -> None:
    store = ParquetStore(tmp_path)
    store.write(make_bars(), PROV)
    store.write(make_bars(), PROV)
    assert [p for p in tmp_path.rglob("*") if p.name.endswith(".tmp")] == []


@pytest.mark.parametrize("bad", ["../evil", "A/B", ".hidden", ""])
def test_unsafe_symbol_rejected(tmp_path: Path, make_bars: BarsFactory, bad: str) -> None:
    store = ParquetStore(tmp_path)
    with pytest.raises(ValueError, match="symbol"):
        store.write(make_bars(symbol=bad), PROV)
    with pytest.raises(ValueError, match="symbol"):
        store.read(bad, Timeframe.DAILY)


def test_provenance_requires_aware_datetime() -> None:
    with pytest.raises(ValueError, match="timezone"):
        Provenance(source="s", license="l", url=None, downloaded_at_utc=datetime(2024, 1, 1))
