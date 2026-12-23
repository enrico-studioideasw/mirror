import tempfile
import unittest

from mirror_agent import DiskConnector, build_descriptor, load_identity


class AgentTests(unittest.TestCase):
    def test_identity_is_persistent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = directory + "/state.json"
            first = load_identity(path)
            second = load_identity(path)
            self.assertEqual(first, second)

    def test_private_resources_are_capped_by_availability(self):
        config = {
            "resources": {
                "disk": {
                    "enabled": True, "visibility": "private",
                    "export_percent": 25,
                },
                "ram": {
                    "enabled": True, "visibility": "private",
                    "export_percent": 10,
                },
                "vcpu": {
                    "enabled": True, "visibility": "private", "slots": 8,
                },
            }
        }
        metrics = {
            "disk": {"total": 1000, "available": 100},
            "ram": {"total": 1000, "available": 500},
            "vcpu": {"total": 4},
        }
        result = build_descriptor(config, metrics, "node-test")
        blocks = [item for item in result["resources"] if item["type"] == "block"]
        vcpu = next(item for item in result["resources"] if item["type"] == "vcpu")
        self.assertEqual(len(blocks), 2)
        self.assertEqual([item["properties"]["offer_bytes"] for item in blocks], [100, 100])
        self.assertEqual(vcpu["properties"]["slots"], 4)
        self.assertTrue(all(item["visibility"] == "private" for item in result["resources"]))

    def test_disk_connector_allocates_and_releases_a_file(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "connector": {"storage_root": directory},
                    "resources": {
                        "disk": {"path": directory},
                        "vcpu": {"slots": 1},
                    },
            }
            connector = DiskConnector(config, "windows-test")
            quote = connector.dispatch("quote", {"requested_bytes": 4096})
            allocation = connector.dispatch("alloc", {"quote_id": quote["quote_id"]})
            self.assertEqual(allocation["allocated_bytes"], 4096)
            self.assertTrue(__import__("pathlib").Path(allocation["path"]).exists())
            written = connector.dispatch(
                "write",
                {
                    "allocation_id": allocation["allocation_id"],
                    "data": "Y292bw==",
                },
            )
            self.assertEqual(written["written_bytes"], 4)
            read = connector.dispatch(
                "read",
                {"allocation_id": allocation["allocation_id"], "length": 4},
            )
            self.assertEqual(read["data"], "Y292bw==")
            released = connector.dispatch(
                "release", {"allocation_id": allocation["allocation_id"]}
            )
            self.assertEqual(released["state"], "released")
            self.assertFalse(__import__("pathlib").Path(allocation["path"]).exists())

    def test_disk_program_runs_on_a_local_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "connector": {"storage_root": directory},
                "resources": {
                    "disk": {"path": directory}, "vcpu": {"slots": 1},
                },
            }
            connector = DiskConnector(config, "windows-test")
            quote = connector.dispatch("quote", {"requested_bytes": 4096})
            allocation = connector.dispatch("alloc", {"quote_id": quote["quote_id"]})
            connector.dispatch(
                "write",
                {
                    "allocation_id": allocation["allocation_id"],
                    "data": "cHJpbnQoJ21pcnJvciB2aXZlJykK",
                },
            )
            result = connector.dispatch(
                "run", {"allocation_id": allocation["allocation_id"]}
            )
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(result["stdout"], "mirror vive\n")


if __name__ == "__main__":
    unittest.main()
