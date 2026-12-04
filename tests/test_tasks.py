import os
import unittest
from pathlib import Path
from tempfile import mkdtemp
from unittest import mock

from followthemoney import EntityProxy, StatementEntity, model, registry
from followthemoney.namespace import Namespace
from ftm_lakehouse import ensure_dataset, get_documents, get_entities, get_lakehouse
from ftm_lakehouse.core.conventions import tag
from ftm_lakehouse.operation import export
from ftm_lakehouse.repository.factories import get_tags
from ftm_lakehouse.storage.parquet import ParquetStore, make_source
from openaleph_procrastinate import defer
from openaleph_procrastinate.repository import get_archive
from openaleph_procrastinate.tasks import unpack_entities
from openaleph_procrastinate.util import make_file_entity

from ingestors.lakehouse import UNINGESTED, get_crawl_documents
from ingestors.manager import Manager
from ingestors.settings import OP_INGEST, TENANT, Settings
from ingestors.tasks import (
    LAKEHOUSE_TASK,
    SKIP_ANALYSIS,
    app,
    ingest_path,
    queue_lakehouse,
    should_analyze,
)
from tests.support import TEST_DATASET, TestCase

FOREIGN_ID = "my_foreign_id"
# `dataset_name_check` requires slugified, underscore separated names
INVALID_FOREIGN_IDS = ["my-foreign-id", "My_Foreign_Id", "my foreign id", "my.foreign"]


class IngestPathTest(TestCase):
    """`ingest_path` is only reached through the cli, so it needs its own
    coverage: a wrong signature or a missing `namespace` context key raises
    before any ingestor runs."""

    def make_tree(self) -> Path:
        """A nested directory: `crawl` emits the sub folder right away and
        queues the file inside it for a worker."""
        self.dataset.delete()
        root = Path(mkdtemp(dir=self.tmp_dir))
        sub = root.joinpath("sub")
        sub.mkdir()
        sub.joinpath("hello.txt").write_text("hello")
        return root

    def assertNamespace(self, entities, name: str) -> None:
        # the lakehouse backend strips namespace signatures on write
        if Settings().lakehouse:
            return
        self.assertTrue(all(Namespace(name).verify(e.id) for e in entities))
        if name != TEST_DATASET:
            self.assertFalse(
                any(Namespace(TEST_DATASET).verify(e.id) for e in entities)
            )

    def test_ingest_path(self):
        ingest_path(TEST_DATASET, self.make_tree())

        entities = list(self.dataset.iterate())
        self.assertTrue(entities)
        # without a foreign id the namespace falls back to the dataset
        self.assertNamespace(entities, TEST_DATASET)

    def test_ingest_path_foreign_id(self):
        # the cli passes all four arguments positionally
        ingest_path(TEST_DATASET, self.make_tree(), [], FOREIGN_ID)

        entities = list(self.dataset.iterate())
        self.assertTrue(entities)
        self.assertNamespace(entities, FOREIGN_ID)

    def test_ingest_path_invalid_foreign_id(self):
        """An invalid foreign id must be rejected rather than silently becoming
        a namespace nothing else can reproduce."""
        tree = self.make_tree()
        for foreign_id in INVALID_FOREIGN_IDS:
            with self.subTest(foreign_id=foreign_id):
                with self.assertRaises(ValueError):
                    ingest_path(TEST_DATASET, tree, [], foreign_id)

        # validation happens before anything is stored
        self.assertEqual(list(self.dataset.iterate()), [])

    def test_ingest_path_resume(self):
        """Files the documents crawl export lists are neither stored nor queued
        again. They are matched by their path below the crawl root, so a file
        of the same name in another folder is still new."""
        root = self.make_tree()
        root.joinpath("top.txt").write_text("top")
        if not Settings().lakehouse:
            with self.assertRaises(ValueError):
                ingest_path(TEST_DATASET, root, resume=True)
            self.assertEqual(list(self.dataset.iterate()), [])
            return

        ingest_path(TEST_DATASET, root)
        repo = get_entities(TEST_DATASET)
        repo.flush()
        export(TEST_DATASET, repo.uri)
        crawled = {
            document.relative_path: document.id
            for document in get_documents(TEST_DATASET).stream(tag.CRAWL_ORIGIN)
        }
        self.assertEqual(set(crawled), {"sub/hello.txt", "top.txt"})
        root.joinpath("sub", "new.txt").write_text("new")
        root.joinpath("other").mkdir()
        root.joinpath("other", "hello.txt").write_text("hello again")

        with (
            mock.patch.object(
                Manager, "store", autospec=True, side_effect=Manager.store
            ) as store,
            mock.patch.object(
                Manager, "queue_entity", autospec=True, side_effect=Manager.queue_entity
            ) as queue,
        ):
            ingest_path(TEST_DATASET, root, resume=True)
            # a single file is looked up against its parent directory
            ingest_path(TEST_DATASET, root.joinpath("top.txt"), resume=True)

        # the crawled files are still in the dataset, but not crawled again:
        # neither queued for ingest nor stored, only the new files are
        present = {entity.id for entity in self.dataset.iterate()}
        self.assertLessEqual(set(crawled.values()), present)
        queued = {call.args[1].id for call in queue.call_args_list}
        self.assertTrue(queued.isdisjoint(crawled.values()))
        stored = {call.args[1] for call in store.call_args_list}
        self.assertEqual(
            stored,
            {root.joinpath("sub", "new.txt"), root.joinpath("other", "hello.txt")},
        )

    def test_ingest_path_threaded(self):
        """With `INGESTORS_CRAWL_THREADS` > 1 the files are hashed and stored
        in a thread pool while the folders are emitted and the files queued on
        the calling thread."""
        self.dataset.delete()
        root = Path(mkdtemp(dir=self.tmp_dir))
        expected = {"dup.txt": "same content"}
        for folder in ("a", "b", "c"):
            root.joinpath(folder).mkdir()
            root.joinpath(folder, "dup.txt").write_text("same content")
            root.joinpath(folder, f"{folder}.txt").write_text(folder)
            expected[f"{folder}.txt"] = folder

        with (
            mock.patch.dict(os.environ, {"INGESTORS_CRAWL_THREADS": "4"}),
            mock.patch.object(
                Manager, "queue_entity", autospec=True, side_effect=Manager.queue_entity
            ) as queue,
        ):
            ingest_path(TEST_DATASET, root)

        queued = [call.args[1] for call in queue.call_args_list]
        self.assertEqual(
            sorted(e.first("fileName") for e in queued),
            ["a.txt", "b.txt", "c.txt", "dup.txt", "dup.txt", "dup.txt"],
        )
        # the legacy store keeps the namespace signature, the queued children
        # refer to their folders by the raw id
        folders = {
            Namespace.strip(e.id)
            for e in self.dataset.iterate()
            if e.schema.is_a("Folder")
        }
        self.assertEqual(len(folders), 3)
        self.assertEqual({e.first("parent") for e in queued}, folders)
        archive = get_archive(TEST_DATASET)
        for entity in queued:
            with archive.open(entity.first("contentHash")) as fh:
                self.assertEqual(fh.read(), expected[entity.first("fileName")].encode())

    def test_duplicate_file_keeps_all_parents(self):
        """Identical files in several folders are one entity, emitted once per
        folder by separate jobs. Each placement is a fragment of its own, so no
        emission supersedes the parent of another – while the file properties
        still are superseded (one `processedAt`, not one per job)."""
        self.dataset.delete()
        root = Path(mkdtemp(dir=self.tmp_dir))
        for folder in ("a", "b", "c"):
            root.joinpath(folder).mkdir()
            root.joinpath(folder, "dup.txt").write_text("same content")

        ingest_path(TEST_DATASET, root)
        app.run_worker(queues=[OP_INGEST], wait=False)
        if Settings().lakehouse:
            # supersession is applied on merge only
            entities = get_entities(TEST_DATASET)
            entities.flush()
            entities.merge(force=True)

        folders = {e.id for e in self.dataset.iterate() if e.schema.is_a("Folder")}
        self.assertEqual(len(folders), 3)
        (dup,) = [e for e in self.dataset.iterate() if e.first("fileName") == "dup.txt"]
        self.assertEqual(set(dup.get("parent")), folders)
        self.assertEqual(set(dup.get("ancestors")), folders)
        self.assertEqual(len(dup.get("processedAt")), 1)


class ShouldAnalyzeTest(unittest.TestCase):
    """`should_analyze` decides whether the `ingest` task defers to
    `ftm-analyze`. It gets whatever `Manager.get_emitted` returns, which with
    the default `procrastinate_dehydrate_entities=True` is a stub, so it has to
    decide on the schema alone."""

    def make_entity(self, schema: str) -> EntityProxy:
        entity = model.make_entity(schema)
        entity.id = f"analyze-{schema.lower()}"
        return entity

    def dehydrate(self, entity: EntityProxy) -> StatementEntity:
        """Reduce to id, schema, contentHash, fileName, parent and ancestors,
        the way `Manager.emit_entity` does. The stub carries no text."""
        stub = make_file_entity(entity, StatementEntity, quiet=True)
        self.assertEqual(list(stub.get_type_values(registry.text)), [])
        return stub

    def test_analyze_dehydrated_document(self):
        entity = self.make_entity("PlainText")
        entity.add("fileName", "memo.txt")
        entity.add("contentHash", "da39a3ee5e6b4b0d3255bfef95601890afd80709")
        entity.add("bodyText", "Kenneth Lay met Jeff Skilling in Houston.")
        self.assertTrue(should_analyze(entity))
        self.assertTrue(should_analyze(self.dehydrate(entity)))

    def test_analyze_email(self):
        entity = self.make_entity("Email")
        entity.add("bodyText", "Kenneth Lay met Jeff Skilling in Houston.")
        # `Email` extends `Folder`, so it must not be matched with `is_a`
        self.assertTrue(entity.schema.is_a("Folder"))
        self.assertTrue(should_analyze(entity))
        self.assertTrue(should_analyze(self.dehydrate(entity)))

    def test_skip_containers(self):
        """Containers carry no text of their own, their children are emitted
        (and analyzed) separately."""
        for schema in SKIP_ANALYSIS:
            with self.subTest(schema=schema):
                entity = self.make_entity(schema)
                self.assertTrue(entity.schema.is_a("Analyzable"))
                self.assertFalse(should_analyze(entity))

    def test_skip_not_analyzable(self):
        self.assertFalse(should_analyze(self.make_entity("Person")))


class AnalyzeDeferTest(TestCase):
    """The checks above pin `should_analyze` itself, this one pins the chain it
    sits in: running the `ingest` task has to leave a job on the analyze queue.
    Both stages defer into the `InMemoryConnector`, where the jobs sit until it
    is reset per test."""

    def ingest_fixture(self, name: str) -> None:
        path = Path(__file__).parent / "fixtures" / name
        ingest_path(TEST_DATASET, path)
        # the task defers analyze and index jobs, they stay on their queues
        app.run_worker(queues=[OP_INGEST], wait=False)
        self.assertTrue(list(self.dataset.iterate()), "nothing was ingested")

    def test_defer_analyze_document(self):
        self.ingest_fixture("utf.txt")
        analyze = self.deferred_schemata(defer.tasks.analyze.queue)
        self.assertEqual(analyze, {"PlainText"})
        # the two stages are deferred from the same emitted entities, analysis
        # is the subset that `should_analyze` accepts
        self.assertTrue(analyze <= self.deferred_schemata(defer.tasks.index.queue))

    def test_defer_analyze_email(self):
        self.ingest_fixture("testThunderbirdEml.eml")
        self.assertIn("Email", self.deferred_schemata(defer.tasks.analyze.queue))

    def test_defer_analyze_skips_workbook(self):
        self.ingest_fixture("file.xlsx")
        indexed = self.deferred_schemata(defer.tasks.index.queue)
        self.assertIn("Workbook", indexed)
        self.assertNotIn("Workbook", self.deferred_schemata(defer.tasks.analyze.queue))


class IngestLakehouseTest(TestCase):
    """`ingest-lakehouse` queues the documents a crawler wrote to the
    lakehouse: from the crawl export csvs, or from a query for the crawled
    documents without ingest output."""

    def setUp(self):
        super().setUp()
        get_lakehouse.cache_clear()
        if not Settings().lakehouse:
            return
        self.folder = model.make_entity("Folder")
        self.folder.id = "folder-docs"
        self.folder.add("fileName", "docs")
        self.manager.emit_entity(self.folder, origin=tag.CRAWL_ORIGIN)

    def crawl(self, name: str) -> EntityProxy:
        """A document as a crawler writes it: the file archived, the entity
        under the crawl origin"""
        path = Path(self.tmp_dir).joinpath(f"{name}.txt")
        path.write_text(f"crawled {name}")
        entity = model.make_entity("PlainText")
        entity.id = f"file-{name}"
        entity.add("contentHash", self.manager.store(path))
        entity.add("fileName", path.name)
        entity.add("parent", self.folder.id)
        self.manager.emit_entity(entity, origin=tag.CRAWL_ORIGIN)
        return entity

    def make(self, export_: bool = True) -> None:
        """What `ftm-lakehouse make` does for the feed: flush, then export"""
        self.manager.writer.flush()
        repo = get_entities(TEST_DATASET)
        repo.flush()
        if export_:
            export(TEST_DATASET, repo.uri)

    def run_queue(self) -> None:
        """The feed jobs, and the ingest jobs they defer"""
        app.run_worker(queues=[OP_INGEST], wait=False)
        # the worker's listener is bound to the loop it closed (see `setUp` in
        # `tests/support.py`), drop it to defer again but keep the jobs
        app.connector.on_notification = None

    def queued(self) -> list[str]:
        """Ids of the documents deferred to ingest so far"""
        return sorted(
            entity["id"]
            for job in app.connector.jobs.values()
            if job["task_name"] == defer.tasks.ingest.task
            for entity in unpack_entities(job["args"]["payload"]["entities"])
        )

    def feed_jobs(self) -> int:
        return sum(
            job["task_name"] == LAKEHOUSE_TASK for job in app.connector.jobs.values()
        )

    def test_requires_lakehouse(self):
        if Settings().lakehouse:
            self.skipTest("the legacy backend has no crawl exports")
        with self.assertRaises(ValueError):
            queue_lakehouse(TEST_DATASET)

    def test_bootstrap(self):
        """The first run reads the full crawl export, which covers the diff
        files written so far: they are tagged, not read again."""
        if not Settings().lakehouse:
            self.skipTest("lakehouse only")
        a = self.crawl("a")
        self.make()
        b = self.crawl("b")
        self.make()
        artifact = get_crawl_documents(TEST_DATASET)
        self.assertEqual(len(artifact.list_diffs()), 1)

        self.assertEqual(queue_lakehouse(TEST_DATASET), 1)
        # still waiting
        self.assertEqual(queue_lakehouse(TEST_DATASET), 0)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id, b.id])

        tags = get_tags(TEST_DATASET, tenant=TENANT)
        self.assertTrue(tags.exists(str(artifact.tag)))
        (ts, _), *_ = artifact.list_diffs()
        self.assertTrue(tags.exists(str(artifact.series(ts))))
        self.assertEqual(queue_lakehouse(TEST_DATASET), 0)

    def test_diffs(self):
        """Diff files queue their `ADD` rows only: the ingest output makes an
        ingested document a `MOD` in the next one."""
        if not Settings().lakehouse:
            self.skipTest("lakehouse only")
        a = self.crawl("a")
        self.make()
        queue_lakehouse(TEST_DATASET)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id])

        # adds b, modifies a (its ingest output)
        b = self.crawl("b")
        self.make()
        self.assertEqual(queue_lakehouse(TEST_DATASET), 1)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id, b.id])

        # modifies b
        self.make()
        artifact = get_crawl_documents(TEST_DATASET)
        self.assertEqual(len(artifact.list_diffs()), 2)
        self.assertEqual(queue_lakehouse(TEST_DATASET), 1)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id, b.id])
        self.assertEqual(queue_lakehouse(TEST_DATASET), 0)
        self.assertEqual(self.feed_jobs(), 3)

    def test_from_entities(self):
        """Queries the crawled documents without ingest output, no csv
        involved. The journal is flushed first, so the ingest output of the
        first run is seen by the second."""
        if not Settings().lakehouse:
            self.skipTest("lakehouse only")
        a = self.crawl("a")
        b = self.crawl("b")
        self.make(export_=False)

        self.assertEqual(queue_lakehouse(TEST_DATASET, from_entities=True), 1)
        # still waiting
        self.assertEqual(queue_lakehouse(TEST_DATASET, from_entities=True), 0)
        self.run_queue()
        # not the folder
        self.assertEqual(self.queued(), [a.id, b.id])

        self.assertEqual(queue_lakehouse(TEST_DATASET, from_entities=True), 1)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id, b.id])

    def test_from_entities_pruned(self):
        """The query only reads the document bucket: a negation anywhere in it
        would make the lakehouse read every partition."""
        prune = ParquetStore._prune_values(UNINGESTED, make_source(0))
        self.assertEqual(prune, {"bucket": {"document"}})

    def test_all_datasets(self):
        if not Settings().lakehouse:
            self.skipTest("lakehouse only")
        a = self.crawl("a")
        self.make(export_=False)
        ensure_dataset(TEST_DATASET)

        self.assertEqual(queue_lakehouse(from_entities=True), 1)
        self.run_queue()
        self.assertEqual(self.queued(), [a.id])
