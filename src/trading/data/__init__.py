"""Market data: schema, provider interface, quality checks, Parquet storage."""

from trading.data.provider import DataProvider, DataRequest, InMemoryProvider
from trading.data.quality import (
    DataQualityError,
    Issue,
    QualityConfig,
    QualityReport,
    Severity,
    check_bars,
)
from trading.data.schema import (
    BAR_COLUMNS,
    KEY_COLUMNS,
    SchemaError,
    Timeframe,
    empty_bars,
    normalize_bars,
    validate_schema,
    validate_symbol,
)
from trading.data.storage import ParquetStore, Provenance, WriteResult

__all__ = [
    "BAR_COLUMNS",
    "KEY_COLUMNS",
    "DataProvider",
    "DataQualityError",
    "DataRequest",
    "InMemoryProvider",
    "Issue",
    "ParquetStore",
    "Provenance",
    "QualityConfig",
    "QualityReport",
    "SchemaError",
    "Severity",
    "Timeframe",
    "WriteResult",
    "check_bars",
    "empty_bars",
    "normalize_bars",
    "validate_schema",
    "validate_symbol",
]
