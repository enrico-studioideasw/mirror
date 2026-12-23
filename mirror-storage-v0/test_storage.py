#!/usr/bin/env python3

import tempfile
import unittest
from pathlib import Path

import storage_service as service
import mirrord
import mirror_node


class StorageServiceTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "allocations"
        self.root.mkdir()
        self.config = {
            "node_id": "test-node",
            "resource_id": "test/disk",
            "storage_root": str(self.root),
            "offer_bytes": 4 * 1024 * 1024,
            "reserve_fraction": 0,
            "quote_seconds": 60,
            "auth_token": "test",
            "nbd_public_host": "127.0.0.1",
            "nbd_port": 10809,
        }
        self.db = service.open_database(":memory:")

    def tearDown(self):
        self.db.close()
        self.temporary.cleanup()

    def test_allocate_retry_release(self):
        quote = service.make_quote(self.config, self.db, 1024 * 1024)
        first = service.allocate(self.config, self.db, quote["quote_id"], "same")
        retry = service.allocate(self.config, self.db, quote["quote_id"], "same")
        self.assertEqual(first["allocation_id"], retry["allocation_id"])
        path = self.root / first["endpoint"]["export_name"]
        self.assertTrue(path.exists())
        self.assertEqual(path.stat().st_size, 1024 * 1024)
        released = service.release(self.config, self.db, first["allocation_id"])
        self.assertEqual(released["state"], "released")
        self.assertFalse(path.exists())

    def test_capacity_and_alignment(self):
        before = service.descriptor(self.config, self.db)
        quote = service.make_quote(self.config, self.db, 2 * 1024 * 1024)
        service.allocate(self.config, self.db, quote["quote_id"], "one")
        after = service.descriptor(self.config, self.db)
        self.assertEqual(
            before["properties"]["available_bytes"]
            - after["properties"]["available_bytes"],
            2 * 1024 * 1024,
        )
        with self.assertRaises(ValueError):
            service.make_quote(self.config, self.db, 7)

    def test_control_plane_can_read_and_write_an_allocated_block(self):
        quote = service.make_quote(self.config, self.db, 4096)
        allocation = service.allocate(self.config, self.db, quote["quote_id"], "rw")
        result = service.write_block(
            self.config, self.db, allocation["allocation_id"], 0, "Y292bw=="
        )
        self.assertEqual(result["written_bytes"], 4)
        result = service.read_block(
            self.config, self.db, allocation["allocation_id"], 0, 4
        )
        self.assertEqual(result["data"], "Y292bw==")

    def test_idempotency_key_cannot_change_quote(self):
        one = service.make_quote(self.config, self.db, 1024 * 1024)
        two = service.make_quote(self.config, self.db, 1024 * 1024)
        service.allocate(self.config, self.db, one["quote_id"], "fixed")
        with self.assertRaises(RuntimeError):
            service.allocate(self.config, self.db, two["quote_id"], "fixed")

    def test_catalog_adds_only_public_connector_coordinates(self):
        live = service.descriptor(self.config, self.db)
        resource = {
            "resource_id": "test/disk",
            "public_host": "mirror.example",
            "public_port": 7444,
            "connector": {
                "host": "127.0.0.1",
                "port": 7444,
                "ca": "secret-ca.pem",
                "token": "secret",
            },
        }
        published = mirrord.public_descriptor(resource, live)
        self.assertEqual(published["connector"]["host"], "mirror.example")
        self.assertEqual(published["connector"]["port"], 7444)
        self.assertNotIn("token", published["connector"])
        self.assertNotIn("ca", published["connector"])

    def test_export_percentage_is_capped_by_real_availability(self):
        resource = {
            "kind": "disk",
            "storage_root": str(self.root),
            "export_percent": 1,
        }
        offered = mirror_node.offered_bytes(resource)
        filesystem = __import__("shutil").disk_usage(self.root)
        self.assertLessEqual(offered, filesystem.total // 100)
        self.assertLessEqual(offered, filesystem.free)
        self.assertEqual(offered % service.BLOCK_BYTES, 0)


if __name__ == "__main__":
    unittest.main()
