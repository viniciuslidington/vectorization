"""Inspect an uploaded document within the editor's artifact budget."""

from ..core import Config
from ..ingestion import MemoryArtifactStore
from ..pipeline import baseline_pipeline
from .application.document_state import Inspected

_STORE_BUDGET = 48 * 1024**2


def inspect_document(data: bytes, config: Config) -> Inspected:
    store = MemoryArtifactStore(max_resident_bytes=_STORE_BUDGET)
    source = store.add_source(data, config=config)
    document, results = baseline_pipeline(store).inspect(source, config)
    return Inspected(document, results, store)
