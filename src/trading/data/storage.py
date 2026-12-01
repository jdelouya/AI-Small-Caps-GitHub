"""Partitioned Parquet storage for canonical bars.

Layout (Hive-style partitions)::

    <root>/timeframe=<tf>/symbol=<SYM>/year=<YYYY>/part.parquet
    <root>/timeframe=<tf>/symbol=<SYM>/year=<YYYY>/_provenance.json

Single-writer assumption: no locking. Each file is replaced atomically, but a
multi-partition write is not a transaction (a crash may leave some partitions updated).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator

from trading.data.quality import DataQualityError, QualityConfig, QualityReport, check_bars
from trading.data.schema import (
    KEY_COLUMNS,
    Timeframe,
    empty_bars,
    normalize_bars,
    validate_schema,
    validate_symbol,
)

logger = logging.getLogger(__name__)

DATA_FILE = "part.parquet"
PROVENANCE_FILE = "_provenance.json"


class Provenance(BaseModel):
    """Where a batch of data comes from (skill market-data-sources: always recorded)."""

    model_config = ConfigDict(frozen=True)

    source: str
    license: str
    url: str | None
    downloaded_at_utc: datetime

    @field_validator("downloaded_at_utc")
    @classmethod
    def _check_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("downloaded_at_utc must be timezone-aware")
        return value.astimezone(UTC)


@dataclass
class WriteResult:
    rows_written: int
    duplicates_replaced: int
    report: QualityReport
    partitions: list[Path] = field(default_factory=list)


def _aware_utc(value: datetime | None, name: str) -> pd.Timestamp | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return pd.Timestamp(value).tz_convert("UTC")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class ParquetStore:
    def __init__(self, root: Path, quality_config: QualityConfig | None = None) -> None:
        self.root = Path(root)
        self.quality_config = quality_config or QualityConfig()

    # --- paths ------------------------------------------------------------------

    def _series_dir(self, symbol: str, timeframe: Timeframe) -> Path:
        return self.root / f"timeframe={timeframe.value}" / f"symbol={validate_symbol(symbol)}"

    # --- write ------------------------------------------------------------------

    def write(self, df: pd.DataFrame, provenance: Provenance) -> WriteResult:
        """Validate, quality-check (fail-closed on ERROR), then upsert by key.

        On key collision the newly written row replaces the stored one (counted, logged).
        """
        validate_schema(df)
        for symbol in df["symbol"].unique():
            validate_symbol(str(symbol))
        sources = set(df["source"])
        if sources and sources != {provenance.source}:
            raise ValueError(
                f"column 'source' {sorted(sources)} does not match provenance {provenance.source!r}"
            )

        report = check_bars(df, self.quality_config)
        if not report.ok:
            logger.error("write refused: %s", report.summary())
            raise DataQualityError(report)

        bars = normalize_bars(df)
        result = WriteResult(rows_written=len(bars), duplicates_replaced=0, report=report)
        if bars.empty:
            return result

        written_at = datetime.now(UTC).isoformat()
        years = bars["ts_utc"].dt.year
        for (timeframe, symbol, year), new in bars.groupby(
            [bars["timeframe"], bars["symbol"], years], sort=True
        ):
            part_dir = self._series_dir(str(symbol), Timeframe(str(timeframe))) / f"year={year}"
            part_dir.mkdir(parents=True, exist_ok=True)
            data_path = part_dir / DATA_FILE

            merged = new
            if data_path.exists():
                merged = pd.concat([self._read_file(data_path), new], ignore_index=True)
            before = len(merged)
            merged = merged.drop_duplicates(list(KEY_COLUMNS), keep="last")
            replaced = before - len(merged)
            merged = merged.sort_values("ts_utc", kind="stable").reset_index(drop=True)

            _atomic_write_bytes(data_path, merged.to_parquet(engine="pyarrow", index=False))
            self._append_provenance(part_dir, provenance, rows=len(new), written_at=written_at)

            result.duplicates_replaced += replaced
            result.partitions.append(data_path)
            logger.info(
                "stored %d rows (%d replaced) in %s",
                len(new),
                replaced,
                data_path,
                extra={"rows": len(new), "replaced": replaced, "source": provenance.source},
            )
        return result

    def _append_provenance(
        self, part_dir: Path, provenance: Provenance, *, rows: int, written_at: str
    ) -> None:
        path = part_dir / PROVENANCE_FILE
        records: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []
        record = provenance.model_dump(mode="json")
        record["downloaded_at_utc"] = provenance.downloaded_at_utc.isoformat()
        record["rows"] = rows
        record["written_at_utc"] = written_at
        records.append(record)
        _atomic_write_bytes(path, json.dumps(records, indent=2).encode("utf-8"))

    # --- read -------------------------------------------------------------------

    @staticmethod
    def _read_file(path: Path) -> pd.DataFrame:
        return normalize_bars(pd.read_parquet(path, engine="pyarrow"))

    def read(
        self,
        symbol: str,
        timeframe: Timeframe | str,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
    ) -> pd.DataFrame:
        """Bars with ``start_utc <= ts_utc < end_utc`` (bounds optional), sorted."""
        tf = Timeframe(timeframe)
        start = _aware_utc(start_utc, "start_utc")
        end = _aware_utc(end_utc, "end_utc")
        series_dir = self._series_dir(symbol, tf)

        frames: list[pd.DataFrame] = []
        for path in sorted(series_dir.glob(f"year=*/{DATA_FILE}")):
            year = int(path.parent.name.removeprefix("year="))
            if start is not None and year < start.year:
                continue
            if end is not None and year > end.year:
                continue
            frames.append(self._read_file(path))
        if not frames:
            return empty_bars()

        bars = pd.concat(frames, ignore_index=True)
        mask = pd.Series(True, index=bars.index)
        if start is not None:
            mask &= bars["ts_utc"] >= start
        if end is not None:
            mask &= bars["ts_utc"] < end
        out = bars.loc[mask].sort_values("ts_utc", kind="stable").reset_index(drop=True)
        return out if not out.empty else empty_bars()

    def read_provenance(self, symbol: str, timeframe: Timeframe | str) -> list[dict[str, Any]]:
        series_dir = self._series_dir(symbol, Timeframe(timeframe))
        records: list[dict[str, Any]] = []
        for path in sorted(series_dir.glob(f"year=*/{PROVENANCE_FILE}")):
            records.extend(json.loads(path.read_text()))
        return records
