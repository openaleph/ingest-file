import csv
from pathlib import Path
from typing import Iterator

from followthemoney import EntityProxy
from ftm_lakehouse import get_documents, get_entities
from ftm_lakehouse.core.conventions import path as lake_path
from ftm_lakehouse.core.conventions import tag
from ftm_lakehouse.model.file import Document
from ftm_lakehouse.repository.artifacts import DiffOp, DocumentsArtifact
from ftm_lakehouse.repository.factories import get_artifacts, get_tags
from ftmq.query import C, M, P, Query
from ftmq.types import StatementEntities

from ingestors.settings import TENANT

# unprocessed crawled documents
UNINGESTED = Query().where(
    M(schemata="Document"),
    P(contentHash__null=False),
    C(origin=tag.CRAWL_ORIGIN),
    P(processingStatus__null=True),
)


def get_crawled(dataset: str, base: Path) -> set[str]:
    """Local paths of the files a previous crawl of `base` recorded, read from
    the lakehouse documents export scoped to the crawl origin. It lists each
    file by its folder path below the crawl root and its name, so it only
    matches up when crawling from the same relative root again."""
    documents = get_documents(dataset)
    return {
        base.joinpath(document.relative_path).as_posix()
        for document in documents.stream(tag.CRAWL_ORIGIN)
    }


def get_crawl_documents(dataset: str) -> DocumentsArtifact:
    """The lakehouse documents crawl export of a dataset, and its diff series"""
    return get_artifacts(dataset).documents[tag.CRAWL_ORIGIN]


def read_document_entities(dataset: str, key: str) -> Iterator[EntityProxy]:
    """The documents a crawl export csv adds: every row of the full export,
    the `ADD` rows of a diff file. A `MOD` is mostly ingest-file's own output
    landing on the document, queueing it would re-ingest it on every export."""
    with get_crawl_documents(dataset).open(key, "r") as fh:
        for row in csv.DictReader(fh):
            if row.get("op", DiffOp.ADD) == DiffOp.ADD:
                yield Document(**row).to_entity()


def query_uningested(dataset: str) -> StatementEntities:
    """The crawled documents of a dataset without ingest output. Flushes the
    journal first, so recently ingested documents don't come back."""
    yield from get_entities(dataset).query(UNINGESTED, flush_first=True)


def get_lakehouse_jobs(dataset: str) -> Iterator[tuple[str, str | None, dict]]:
    """The crawl export csvs not queued yet, as `(tag key, batch, payload)`:
    the full export while it isn't (it covers the diff files there are), then
    every diff file not tagged yet"""
    artifact = get_crawl_documents(dataset)
    if not artifact.exists():
        return
    # listed before the job reads the full export, so it covers all of them
    diffs = artifact.list_diffs()
    tags = get_tags(dataset, tenant=TENANT)
    if not tags.exists(str(artifact.tag)):
        state = artifact.get_state()
        yield (
            str(artifact.tag),
            state[0].strftime(lake_path.TS_FORMAT) if state else None,
            {
                "key": str(artifact.key),
                "tag": str(artifact.tag),
                "covers": [str(artifact.series(ts)) for ts, _ in diffs],
            },
        )
        return
    for ts, key in diffs:
        tag_key = str(artifact.series(ts))
        if not tags.exists(tag_key):
            batch = ts.strftime(lake_path.TS_FORMAT)
            yield tag_key, batch, {"key": str(key), "tag": tag_key}
