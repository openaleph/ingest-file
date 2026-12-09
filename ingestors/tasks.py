import gc
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from anystore.logging import get_logger
from anystore.util import clean_dict
from followthemoney.dataset.util import dataset_name_check
from followthemoney.proxy import EntityProxy
from ftm_lakehouse import get_entities, get_lakehouse
from ftm_lakehouse.core.conventions import path as lake_path
from ftm_lakehouse.core.conventions import tag
from ftm_lakehouse.repository.factories import get_tags
from openaleph_procrastinate import defer
from openaleph_procrastinate.app import App, make_app
from openaleph_procrastinate.model import DatasetJob
from openaleph_procrastinate.settings import MAX_PRIORITY, OpenAlephSettings
from openaleph_procrastinate.tasks import task
from procrastinate import RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from prometheus_client import Info
from servicelayer.archive.util import ensure_path

from ingestors import __version__
from ingestors.directory import DirectoryIngestor
from ingestors.lakehouse import (
    get_crawled,
    get_lakehouse_jobs,
    query_uningested,
    read_document_entities,
)
from ingestors.manager import Manager
from ingestors.settings import OP_INGEST, TENANT
from ingestors.support.ocr import init_ocr

SYSTEM = Info("ingestfile_system", "ingest-file system information")
SYSTEM.info({"ingestfile_version": __version__})

# tasks run in a worker thread, this has to happen here on the main thread
init_ocr()

app = make_app(__loader__.name)
sync_app = make_app(__loader__.name, sync=True)
settings = OpenAlephSettings()

# Exponential backoff between ingest attempts: `RETRY_WAIT ** (attempts + 1)`
# seconds, so 3, 9, 27, 81, 243.
RETRY_WAIT = 3

# container schemata that carry no text of their own.
SKIP_ANALYSIS = ("Workbook", "Package", "Folder")

LAKEHOUSE_TASK = "ingestors.tasks.ingest_lakehouse"


def get_retry() -> RetryStrategy | bool:
    """Retry a failed ingest job with a backoff: the configured number of
    attempts alone retries immediately, repeating a conversion and the
    ingestor's fan-out back to back."""
    retries = defer.tasks.ingest.retries
    if not retries:  # `OPENALEPH_INGEST_MAX_RETRIES=0`
        return False
    return RetryStrategy(
        # `True` is unlimited, which `RetryStrategy` spells `None`; as an int
        # it would mean "no attempt at all"
        max_attempts=None if retries is True else retries,
        exponential_wait=RETRY_WAIT,
    )


def should_analyze(e: EntityProxy) -> bool:
    """Whether an emitted entity should be handed to `ftm-analyze`. This runs on
    whatever `Manager.get_emitted` returns (most likely stub entities without
    full payload)"""
    if e.schema.is_a("Analyzable"):
        return e.schema.name not in SKIP_ANALYSIS
    return False


@task(app=app, retry=get_retry(), tracer_uri=settings.redis_url)
def ingest(job: DatasetJob) -> None:
    to_analyze: list[EntityProxy] = []
    to_index: list[EntityProxy] = []
    # child jobs (archive members, attachments) stay in the job's batch
    manager = Manager(sync_app, job.dataset, {**job.context, "batch": job.batch})

    try:
        for entity in job.get_entities():
            job.log.debug(
                f"Ingesting `{entity.first("contentHash")}`", entity=entity.to_dict()
            )
            manager.ingest_entity(entity)
    finally:
        manager.close()

    emitted = manager.get_emitted()
    if not len(emitted):
        job.log.error("No entities to be emitted!")

    for entity in emitted:
        if should_analyze(entity):
            to_analyze.append(entity)

        to_index.append(entity)

    job.log.info(
        f"Emitted {len(emitted)} entities.",
        emitted=[e.id for e in emitted],
    )
    if to_analyze and job.context.get("analyze", True):  # opt-out per job
        defer.analyze(app, job.dataset, to_analyze, batch=job.batch, **job.context)
    if to_index:
        defer.index(app, job.dataset, to_index, batch=job.batch, **job.context)

    # FIXME
    gc.collect()


class CrawlManager(Manager):
    """The cli producer's manager for crawling a whole directory tree"""

    def __init__(self, app: App, dataset: str, context: dict[str, Any]):
        super().__init__(app, dataset, context, collect=False)
        self.emitted_count = 0

    def emit_entity(self, entity: EntityProxy, fragment=None, origin=OP_INGEST):
        super().emit_entity(entity, fragment, origin)
        self.emitted_count += 1
        if self.emitted_count % self.settings.lakehouse_flush_size == 0:
            self.flush_journal()

    def flush_journal(self) -> None:
        if self.settings.lakehouse:
            self.writer.flush()
            get_entities(self.dataset).flush()

    def close(self) -> None:
        super().close()
        self.flush_journal()


def ingest_path(
    dataset: str,
    path: Path,
    languages: list[str] | None = None,
    foreign_id: str | None = None,
    resume: bool = False,
    batch: str | None = None,
    analyze: bool = True,
    file_name: str | None = None,
):
    if foreign_id:
        foreign_id = dataset_name_check(foreign_id)
    if resume and not settings.lakehouse:
        raise ValueError("Resuming an ingest requires `OPENALEPH_LAKEHOUSE=1`")
    context = {"languages": languages or [], "namespace": foreign_id or dataset}
    if batch:
        context["batch"] = batch
    if not analyze:
        context["analyze"] = False
    manager = CrawlManager(sync_app, dataset, context)
    path = ensure_path(path)
    log = get_logger(__name__, dataset=dataset, context=context, path=path)
    if path is not None:
        crawled: set[str] = set()
        if resume:
            crawled = get_crawled(dataset, path if path.is_dir() else path.parent)
            log.info(f"Resume: {len(crawled)} files already crawled.")
        if path.is_file() and path.as_posix() in crawled:
            log.info(f"Skip already crawled: `{path.name}`")
        elif path.is_file():
            entity = manager.make_entity("Document")
            checksum = manager.store(path)
            entity.set("contentHash", checksum)
            entity.make_id(checksum)
            name = file_name or path.name
            entity.set("fileName", name)
            log.info(f"Queue: `{name}` ({checksum})", entity=entity.to_dict())
            manager.emit_entity(entity, origin=tag.CRAWL_ORIGIN)
            manager.queue_entity(entity)
        if path.is_dir():
            DirectoryIngestor.crawl(
                manager,
                path,
                origin=tag.CRAWL_ORIGIN,
                skip=crawled,
                threads=manager.settings.crawl_threads,
            )
    manager.close()
    log.info(f"Emitted {manager.emitted_count} entities.")


def ingest_entity(
    dataset: str,
    entity: EntityProxy,
    languages: list[str] | None = None,
    foreign_id: str | None = None,
):
    if foreign_id:
        foreign_id = dataset_name_check(foreign_id)
    context = {"languages": languages or [], "namespace": foreign_id or dataset}
    manager = Manager(sync_app, dataset, context)
    log = get_logger(__name__, dataset=dataset, context=context, entity_id=entity.id)
    if not entity.schema.is_a("Document") or not entity.has("contentHash"):
        log.warn("Skip ingest, not of schema `Document` or missing `contentHash`")
        return
    log.info(f"Queue: `{entity.first('fileName')}` ({entity.first('contentHash')})")
    manager.queue_entity(entity)
    manager.close()


@task(app=app, retry=defer.tasks.ingest.retries)
def ingest_lakehouse(job: DatasetJob) -> None:
    """Queue the crawled documents of one crawl export csv, then tag it (and
    the diff files it covers) as queued. Or, without a csv, the documents
    `query_uningested` finds."""
    tags = get_tags(job.dataset, tenant=TENANT)
    tag_keys: tuple[str, ...] = ()
    if job.payload.get("query"):
        entities: Iterator[EntityProxy] = query_uningested(job.dataset)
    else:
        if tags.exists(job.payload["tag"]):
            job.log.info("Already queued", key=job.payload["key"])
            return
        entities = read_document_entities(job.dataset, job.payload["key"])
        tag_keys = (job.payload["tag"], *job.payload.get("covers", []))
    queued = 0
    for entity in entities:
        defer.ingest(app, job.dataset, [entity], batch=job.batch, **job.context)
        queued += 1
    for key in tag_keys:
        tags.set(key)
    job.log.info(f"Queued {queued} crawled documents.", key=job.payload.get("key"))


def defer_lakehouse(
    dataset: str, unit: str, batch: str | None, payload: dict[str, Any]
) -> bool:
    """Defer an `ingest_lakehouse` job for `unit` (a csv, or the query). Its
    lock refuses a second job for the unit while one waits, and keeps two
    from running at once. Top priority: it is quick, and runs ahead of the
    ingest backlog on the same queue."""
    job = DatasetJob(
        dataset=dataset,
        queue=defer.tasks.ingest.queue,
        task=LAKEHOUSE_TASK,
        batch=batch,
        payload=payload,
    )
    lock = f"{LAKEHOUSE_TASK}:{dataset}:{unit}"
    try:
        sync_app.configure_task(
            name=job.task,
            queue=job.queue,
            priority=MAX_PRIORITY,
            lock=lock,
            queueing_lock=lock,
        ).defer(**clean_dict(job.model_dump(mode="json")))
    except AlreadyEnqueued:
        job.log.info("Already waiting, not deferring again", lock=lock)
        return False
    return True


def queue_lakehouse(
    dataset: str | None = None,
    languages: list[str] | None = None,
    from_entities: bool = False,
) -> int:
    """Defer `ingest_lakehouse` jobs for the crawled documents of a dataset,
    or of every lakehouse dataset: one per crawl export csv not queued yet,
    or with `from_entities` one for the `query_uningested` documents. Returns the
    number of jobs deferred."""
    if not settings.lakehouse:
        raise ValueError("Queueing from the lakehouse requires `OPENALEPH_LAKEHOUSE=1`")
    datasets = [dataset] if dataset else list(get_lakehouse().list_datasets())
    deferred = 0
    with sync_app.open():
        for name in datasets:
            context = {"languages": languages or [], "namespace": name}
            if from_entities:
                batch = datetime.now(timezone.utc).strftime(lake_path.TS_FORMAT)
                jobs = iter([("query", batch, {"query": True})])
            else:
                jobs = get_lakehouse_jobs(name)
            count = 0
            for unit, batch, payload in jobs:
                payload = {**payload, "context": context}
                count += defer_lakehouse(name, unit, batch, payload)
            get_logger(__name__, dataset=name).info(f"Deferred {count} jobs.")
            deferred += count
    return deferred
