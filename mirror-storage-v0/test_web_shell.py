import unittest
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from web_shell import (
    PAGE, announced_resources, execute, parse_amount, remember_node, usage_charge,
)


class WebShellTests(unittest.TestCase):
    def test_page_has_valid_newline_escape(self):
        self.assertIn("+ '\\n';", PAGE)

    def test_page_uses_shell_layout(self):
        self.assertIn("height:calc(100% - 3em)", PAGE)
        self.assertIn("overflow-y:auto", PAGE)
        self.assertIn("border:0", PAGE)
        self.assertIn("font:inherit", PAGE)
        self.assertNotIn(">Invio</button>", PAGE)
        self.assertIn("out.scrollTop = out.scrollHeight", PAGE)
        self.assertIn("form.scrollIntoView({block:'end'})", PAGE)
        self.assertIn("requestAnimationFrame(move)", PAGE)

    def test_empty_query_keeps_root_path(self):
        self.assertEqual(urlsplit("/?").path, "/")

    def test_help(self):
        result = execute("help", {})
        self.assertIn("resources", result["commands"])

    def test_resources_returns_structured_catalog_result(self):
        expected = {"resources": [{"resource_id": "test/disk"}]}
        with tempfile.TemporaryDirectory() as directory:
            result = execute(
                "resources", {"state": directory + "/state.sqlite"},
                lambda _config: expected,
            )
            self.assertEqual(result, expected)

    def test_unknown_command_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "comando sconosciuto"):
            execute("domina mondo", {})

    @patch("web_shell.ask_codex")
    def test_dot_command_is_sent_to_codex(self, ask_codex):
        ask_codex.return_value = {"codex": "bau"}
        user = {"user_id": 7, "username": "enrico"}
        result = execute(".ciao specchio", {}, user=user)
        self.assertEqual(result, {"codex": "bau"})
        ask_codex.assert_called_once_with(
            "ciao specchio", {}, user, console_context=None,
        )

    @patch("web_shell.ask_codex")
    def test_safem_is_not_a_user_message(self, ask_codex):
        ask_codex.return_value = {"codex": "__SILENZIO__"}
        user = {"user_id": 7, "username": "enrico"}
        result = execute(".safem", {}, user=user)
        self.assertEqual(result, {"codex": "__SILENZIO__"})
        ask_codex.assert_called_once_with(
            "", {}, user, safem=True, console_context=None,
        )

    def test_amount_suffixes(self):
        self.assertEqual(parse_amount("4K"), 4096)
        self.assertEqual(parse_amount("2M"), 2 * 1024 * 1024)

    def test_usage_charge_has_one_micro_m_minimum(self):
        details = {
            "billing": {
                "started_at": __import__("time").time_ns() // 1_000_000_000,
                "resources": [{
                    "allocated_bytes": 4096,
                    "price_um_per_mib_second": 1000,
                }],
            }
        }
        self.assertEqual(usage_charge(details), 4)

    def test_alloc_block_is_remembered(self):
        resource = {
            "resource_id": "test/disk", "type": "block",
            "catalog_status": "online", "properties": {},
            "connector": {"host": "x", "port": 1},
        }
        calls = []

        def fake_call(_config, _resource, method, params):
            calls.append((method, params))
            if method == "quote":
                return {"quote_id": "q1"}
            return {"allocation_id": "a1", "allocated_bytes": 4096}

        with tempfile.TemporaryDirectory() as directory:
            config = {"state": directory + "/state.sqlite"}
            result = execute(
                "alloc block 4K", config,
                lambda _config: {"resources": [resource]}, fake_call,
            )
            self.assertEqual(result["allocation_id"], "a1")
            remembered = execute("allocations", config)
            self.assertEqual(remembered["allocations"][0]["kind"], "block")
            self.assertEqual([item[0] for item in calls], ["quote", "alloc"])

    def test_announced_agent_resources_join_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"state": directory + "/state.sqlite"}
            remember_node(
                config,
                {
                    "node_id": "windows-1",
                    "platform": "windows",
                    "resources": [
                        {
                            "resource_id": "windows-1/disk",
                            "type": "block",
                            "visibility": "private",
                            "properties": {"offer_bytes": 100},
                        }
                    ],
                },
            )
            resources = announced_resources(config)
            self.assertEqual(resources[0]["resource_id"], "windows-1/disk")
            self.assertEqual(resources[0]["source"], "agent")
            self.assertEqual(resources[0]["catalog_status"], "online")

    def test_alloc_safe_uses_distinct_nodes_and_replicates_write(self):
        resources = [
            {"resource_id": "node-a/block", "node_id": "node-a", "type": "block",
             "catalog_status": "online", "connector": {}},
            {"resource_id": "node-b/block", "node_id": "node-b", "type": "block",
             "catalog_status": "online", "connector": {}},
        ]
        calls = []

        def fake_call(_config, resource, method, params):
            calls.append((resource["resource_id"], method, params))
            if method == "quote":
                return {"quote_id": "q-" + resource["node_id"]}
            if method == "alloc":
                return {
                    "allocation_id": "a-" + resource["node_id"],
                    "allocated_bytes": 4096,
                }
            if method == "write":
                return {"written_bytes": 4}

        with tempfile.TemporaryDirectory() as directory:
            config = {"state": directory + "/state.sqlite"}
            result = execute(
                "alloc_safe block 4K", config,
                lambda _config: {"resources": resources}, fake_call,
            )
            self.assertEqual(result["state"], "healthy")
            self.assertEqual(len(result["replicas"]), 2)
            execute(
                "write " + result["allocation_id"] + " covo", config,
                lambda _config: {"resources": resources}, fake_call,
            )
            writes = [item for item in calls if item[1] == "write"]
            self.assertEqual([item[0] for item in writes], ["node-a/block", "node-b/block"])


if __name__ == "__main__":
    unittest.main()
