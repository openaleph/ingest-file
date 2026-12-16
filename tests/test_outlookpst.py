# -*- coding: utf-8 -*-
from pprint import pprint  # noqa

from .support import TestCase


class OutlookPSTTest(TestCase):
    def test_match(self):
        fixture_path, entity = self.fixture("testPST.pst")
        self.manager.ingest(fixture_path, entity)
        self.assertEqual(entity.first("processingStatus"), self.manager.STATUS_SUCCESS)
        self.assertEqual(entity.schema.name, "Package")

    def test_no_parallel_jobs(self):
        # readpst's parallel jobs drop messages at random and can leave a
        # process behind, see https://github.com/pst-format/libpst/issues/7
        from unittest import mock

        from ingestors.email.outlookpst import OutlookPSTIngestor

        fixture_path, entity = self.fixture("testPST.pst")
        with mock.patch.object(
            OutlookPSTIngestor, "exec_command", autospec=True
        ) as exec_command:
            self.manager.ingest(fixture_path, entity)
        args = exec_command.call_args.args[1:]
        self.assertEqual(args[0], "readpst")
        self.assertEqual(args[args.index("-j") + 1], "0")
