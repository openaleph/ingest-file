import logging
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from timeit import default_timer
from typing import Any, Generator

import magic
from banal import ensure_list
from followthemoney import EntityProxy, StatementEntity, model
from followthemoney.helpers import entity_filename
from followthemoney.namespace import Namespace
from ftmq.store.fragments.loader import DEFAULT_FRAGMENT
from ftmq.store.fragments.utils import safe_fragment
from ftmq.store.memory import MemoryStore
from ftmq.util import ensure_entity
from normality import stringify
from openaleph_procrastinate import defer
from openaleph_procrastinate.app import App
from openaleph_procrastinate.repository import get_archive, get_entity_store
from openaleph_procrastinate.util import make_file_entity
from prometheus_client import Counter, Histogram
from rigour.mime import normalize_mimetype
from servicelayer.archive.util import ensure_path
from servicelayer.extensions import get_extensions

from ingestors import __version__
from ingestors.directory import DirectoryIngestor
from ingestors.email.olm import MIME as OPF_MESSAGE_MIME
from ingestors.exc import EMPTY_MSG, ENCRYPTED_MSG, ProcessingException
from ingestors.ingestor import Ingestor
from ingestors.misc.tika import TikaIngestor
from ingestors.settings import OP_INGEST, Settings
from ingestors.util import filter_text, remove_directory

log = logging.getLogger(__name__)

# Marker types ingest-file puts on children of its own to route them to a
# specific ingestor. libmagic cannot produce them – an OLM message is just an
# xml file, and the child carries no file name to match on either – so they are
# the one kind of declared mimeType `Manager.auction` must not overrule.
ROUTING_MIME_TYPES = frozenset([OPF_MESSAGE_MIME])

# Where a file sits. Identical files in several folders are one entity, emitted
# once per folder, so these must not share the fragment of the file properties.
PLACEMENT_PROPS = ("parent", "ancestors")


def split_placement(
    entity: EntityProxy, fragment: str
) -> Generator[tuple[EntityProxy, str], None, None]:
    """Split an emission into the entity without its placement, written under
    `fragment`, and its parent/ancestors, written under a fragment of their own
    per distinct placement. Both backends supersede per fragment, so a copy in
    another folder adds its parent instead of replacing the previous one, while
    re-emitting the same copy still replaces its own."""
    placement = sorted(
        {v for prop in PLACEMENT_PROPS for v in entity.get(prop, quiet=True)}
    )
    if not placement:
        yield entity, fragment
        return
    main = entity.clone()
    stub = entity.clone()
    for prop in list(entity.properties):
        (main if prop in PLACEMENT_PROPS else stub).pop(prop)
    yield main, fragment
    yield stub, safe_fragment(" ".join(placement))


INGESTIONS_SUCCEEDED = Counter(
    "ingestfile_ingestions_succeeded_total",
    "Successful ingestions",
    ["ingestor"],
)
INGESTIONS_FAILED = Counter(
    "ingestfile_ingestions_failed_total",
    "Failed ingestions",
    ["ingestor"],
)
INGESTION_DURATION = Histogram(
    "ingestfile_ingestion_duration_seconds",
    "Ingest duration by ingestor",
    ["ingestor"],
    # The bucket sizes are a rough guess right now, we might want to adjust
    # them later based on observed durations
    buckets=[
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.5,
        1,
        5,
        15,
        60,
        5 * 60,
        15 * 60,
    ],
)
INGESTED_BYTES = Counter(
    "ingestfile_ingested_bytes_total",
    "Total number of bytes ingested",
    ["ingestor"],
)


class Manager:
    """Handles the lifecycle of an ingestor. This can be subclassed to embed it
    into a larger processing framework."""

    #: Indicates that during the processing no errors or failures occurred.
    STATUS_SUCCESS = "success"
    #: Indicates occurrence of errors during the processing.
    STATUS_FAILURE = "failure"

    MAGIC = magic.Magic(mime=True)

    def __init__(
        self, app: App, dataset: str, context: dict[str, Any], collect: bool = True
    ):
        self.settings = Settings()
        self.app = app
        self.dataset = dataset
        self.writer = get_entity_store(self.dataset)
        self.context = context
        self.ns = Namespace(self.context["namespace"])
        self.work_path = ensure_path(mkdtemp(prefix="ingestor-"))
        self.collect = collect
        self.emitted = MemoryStore()
        self.archive = get_archive(self.dataset)
        self._root_id: str | None = None
        self._texts: list[str] = []
        self._pages_stored = False

    def make_entity(self, schema, parent=None):
        schema = model.get(schema)
        if schema is None:
            raise ProcessingException("Invalid schema")
        entity = model.make_entity(schema, key_prefix=self.dataset)
        self.make_child(parent, entity)
        return entity

    def make_child(self, parent, child):
        """Derive entity properties by knowing it's parent folder."""
        if parent is not None and child is not None:
            # Folder hierarchy:
            child.add("parent", parent.id)
            child.add("ancestors", parent.get("ancestors"))
            child.add("ancestors", parent.id)
            self.apply_context(child, parent)

    def apply_context(self, entity, source):
        # Aleph-specific context data:
        entity.context = {
            "created_at": source.context.get("created_at"),
            "updated_at": source.context.get("updated_at"),
            "role_id": source.context.get("role_id"),
            "mutable": False,
        }

    def emit_entity(
        self,
        entity: EntityProxy,
        fragment: str | None = None,
        origin: str = OP_INGEST,
    ):
        entity = self.ns.apply(entity)
        # the repositories hand the fragment through to the backend as-is, so
        # non-string keys (e.g. a row or component index) have to be coerced
        # here – the lakehouse writes it into a string arrow column
        fragment = stringify(fragment) or DEFAULT_FRAGMENT
        for part, part_fragment in split_placement(entity, fragment):
            self.writer.put(part, part_fragment, origin=origin)
        if not self.collect:
            return
        with self.emitted.writer() as bulk:
            if self.settings.procrastinate_dehydrate_entities:
                bulk.add_entity(make_file_entity(entity, StatementEntity, quiet=True))
            else:
                # the memory store needs a StatementEntity, not an EntityProxy
                bulk.add_entity(ensure_entity(entity, StatementEntity))

    def emit_text_fragment(self, entity, texts, fragment):
        texts = [t for t in ensure_list(texts) if filter_text(t)]
        # a table's text is the file itself, page texts go to `store_pages`
        if entity.id == self._root_id and entity.schema.name not in ("Table", "Pages"):
            self._texts.extend(texts)
        if len(texts):
            doc = self.make_entity(entity.schema)
            doc.id = entity.id
            doc.add("indexText", texts)
            self.emit_entity(doc, fragment=safe_fragment(fragment))

    def auction(self, file_path, entity) -> type[Ingestor]:
        if file_path.is_dir():
            entity.set("mimeType", DirectoryIngestor.MIME_TYPE)
            return DirectoryIngestor

        # The ingestor that wins decides the entity's schema, so it has to be a
        # function of the file instead of the `mimeType` prop. Therefore sniff
        # the bytes and let it overrule what a mail header or a crawler claimed.
        if not ROUTING_MIME_TYPES.intersection(entity.get("mimeType")):
            entity.set("mimeType", self.MAGIC.from_file(file_path.as_posix()))

        if "application/encrypted" in entity.get("mimeType"):
            raise ProcessingException(ENCRYPTED_MSG)

        best_score, best_cls = 0, None
        for cls in get_extensions("ingestors"):
            score = cls.match(file_path, entity)
            if score > best_score:
                best_score = score
                best_cls = cls
        if best_cls is None:
            best_cls = TikaIngestor
        return best_cls

    def queue_entity(self, entity: EntityProxy) -> None:
        """Defer an ingest job for `entity`. `defer.ingest` collapses it with an
        identical job that is still waiting, and the placement of this
        occurrence then has to be emitted here: the dropped payload held its
        only `parent`/`ancestors`."""
        with self.app.open():
            # a release without deduplication returns `None`, which leaves the
            # placement to the job it did defer
            if defer.ingest(self.app, self.dataset, [entity], **self.context) is False:
                log.info("Not queued, emitting placement only: %r", entity)
                self.emit_entity(entity)

    def store(self, file_path: Path, mime_type: str | None = None):
        file_path = ensure_path(file_path)
        mime_type = normalize_mimetype(mime_type)
        if file_path is not None and file_path.is_file():
            return self.archive.archive_file(file_path, mime_type=mime_type)

    def store_pages(self, entity: EntityProxy, pages: list[str]) -> None:
        """Store the page texts of a paged file next to its blob, readable as a
        whole and page by page. The legacy archive drops them."""
        content_hash = entity.first("contentHash", quiet=True)
        if content_hash is None:
            return
        self.archive.put_pages(content_hash, pages, origin=OP_INGEST)
        self._pages_stored = True

    def store_text(self, entity: EntityProxy) -> None:
        """Store the text extracted for a file next to its blob: its
        `bodyText`, `indexText` and text fragments. Not for tables, where the
        text is the file, nor for paged files, see `store_pages`."""
        content_hash = entity.first("contentHash", quiet=True)
        if content_hash is None or self._pages_stored or entity.schema.is_a("Table"):
            return
        texts = [
            *entity.get("bodyText", quiet=True),
            *entity.get("indexText", quiet=True),
            *self._texts,
        ]
        text = "\n\n".join(t for t in texts if filter_text(t))
        if text:
            self.archive.put_txt(content_hash, text, origin=OP_INGEST)

    def load(self, content_hash, file_name=None):
        # log.info("Local archive name: %s", file_name)
        return self.archive.load_file(
            content_hash, file_name=file_name, temp_path=self.work_path
        )

    def ingest_entity(self, entity):
        for content_hash in entity.get("contentHash", quiet=True):
            file_name = entity_filename(entity)
            file_path = self.load(content_hash, file_name=file_name)
            if file_path is None or not file_path.exists():
                log.error(
                    f"Couldn't find file named {file_name} at path {file_path}."
                    "Skipping ingestion."
                )
                continue
            self.ingest(file_path, entity)
            return
        # don't emit this entity if we didn't find a file to ingest and its not
        # a folder
        self.finalize(entity, emit=entity.schema.is_a("Folder"))

    def ingest(self, file_path, entity, **kwargs):
        """Main execution step of an ingestor."""
        file_path = ensure_path(file_path)
        file_size = None

        if file_path.is_file():
            file_size = file_path.stat().st_size  # size in bytes

        if file_size is not None and not entity.has("fileSize"):
            entity.add("fileSize", file_size)

        now = datetime.now()
        now_string = now.strftime("%Y-%m-%dT%H:%M:%S.%f")

        entity.set("processingStatus", self.STATUS_FAILURE)
        entity.set("processingAgent", __version__)
        entity.set("processedAt", now_string)

        ingestor_class = None
        ingestor_name = None

        self._root_id = entity.id
        self._texts = []
        self._pages_stored = False

        try:
            # Handle zero-byte files before auction. Resolve mimeType
            # then raise so the emitted entity keeps its file properties.
            if file_size == 0:
                if not entity.has("mimeType"):
                    entity.add("mimeType", self.MAGIC.from_file(file_path.as_posix()))
                raise ProcessingException(EMPTY_MSG)

            ingestor_class = self.auction(file_path, entity)
            ingestor_name = ingestor_class.__name__
            log.info(f"Ingestor [{repr(entity)}]: {ingestor_name}")

            start_time = default_timer()
            self.delegate(ingestor_class, file_path, entity)
            self.store_text(entity)
            duration = max(0, default_timer() - start_time)

            INGESTIONS_SUCCEEDED.labels(ingestor=ingestor_name).inc()
            INGESTION_DURATION.labels(ingestor=ingestor_name).observe(duration)

            if file_size is not None:
                INGESTED_BYTES.labels(ingestor=ingestor_name).inc(file_size)

            entity.set("processingStatus", self.STATUS_SUCCESS)
        except ProcessingException as pexc:
            log.exception(f"[{repr(entity)}] Failed to process: {pexc}")
            INGESTIONS_FAILED.labels(ingestor=ingestor_name).inc()
            entity.set("processingError", stringify(pexc))
        finally:
            self.finalize(entity)

    def finalize(self, entity, emit: bool | None = True):
        if emit:
            self.emit_entity(entity)
        self.writer.flush()
        remove_directory(self.work_path)

    def delegate(self, ingestor_class, file_path, entity):
        ingestor_class(self).ingest(file_path, entity)

    def close(self):
        self.writer.flush()
        self.writer.close()
        remove_directory(self.work_path)

    def get_emitted(self) -> list[StatementEntity]:
        return list(self.emitted.iterate())
