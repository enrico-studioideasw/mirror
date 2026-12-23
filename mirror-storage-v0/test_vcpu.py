import asyncio
import tempfile
import unittest
from pathlib import Path

from vcpu_service import Worker


class VcpuTests(unittest.TestCase):
    def test_descriptor_and_execution(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            worker = Worker(
                {
                    "node_id": "test-node",
                    "resource_id": "test/vcpu",
                    "slots": 1,
                    "auth_token": "test",
                    "job_root": directory,
                    "chroot_root": "/",
                    "python": "/usr/bin/python3",
                    "uid": 65534,
                    "gid": 65534,
                    "max_seconds": 5,
                }
            )
            self.assertEqual(worker.descriptor()["properties"]["available_slots"], 1)
            result = asyncio.run(
                worker.run(
                    {
                        "source": "import sys\nprint('mirror', sys.argv[1])\n",
                        "args": ["vive"],
                        "timeout": 5,
                    }
                )
            )
            self.assertEqual(result["state"], "finished")
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(result["stdout"], "mirror vive\n")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_timeout_limit(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            worker = Worker(
                {
                    "node_id": "test-node",
                    "resource_id": "test/vcpu",
                    "slots": 1,
                    "auth_token": "test",
                    "job_root": directory,
                    "chroot_root": "/",
                    "python": "/usr/bin/python3",
                    "uid": 65534,
                    "gid": 65534,
                    "max_seconds": 1,
                }
            )
            with self.assertRaises(ValueError):
                asyncio.run(worker.run({"source": "pass\n", "timeout": 2}))

    def test_allocate_and_release_slots(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            worker = Worker(
                {
                    "node_id": "test-node", "resource_id": "test/vcpu",
                    "slots": 2, "auth_token": "test", "job_root": directory,
                    "chroot_root": "/", "python": "/usr/bin/python3",
                    "uid": 65534, "gid": 65534, "max_seconds": 5,
                }
            )
            allocation = worker.allocate(2)
            self.assertEqual(worker.descriptor()["properties"]["available_slots"], 0)
            with self.assertRaises(RuntimeError):
                worker.allocate(1)
            worker.release(allocation["allocation_id"])
            self.assertEqual(worker.descriptor()["properties"]["available_slots"], 2)


if __name__ == "__main__":
    unittest.main()
