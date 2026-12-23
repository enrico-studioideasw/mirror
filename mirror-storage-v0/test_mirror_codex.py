import os
import tempfile
import unittest
from types import SimpleNamespace

from knowledge_db import extract_updates
from mirror_codex import (
    _codex_charge_um, _codex_usage, ask_codex, remember_console_event,
)


class MirrorCodexTests(unittest.TestCase):
    def test_usage_is_parsed_and_converted_to_m(self):
        output = (
            '{"type":"turn.completed","usage":{'
            '"input_tokens":14052,"cached_input_tokens":10240,'
            '"cache_write_input_tokens":0,"output_tokens":5}}\n'
        )
        usage = _codex_usage(output)
        amount, rates = _codex_charge_um(usage, {})
        self.assertEqual(rates["input"], 700)
        self.assertEqual(amount, 3402700)

    def test_memory_directive_is_removed_and_parsed(self):
        visible, updates = extract_updates(
            'Ricevuto.\n__MIRROR_REMEMBER__: {"path":["preferenze"],'
            '"text":"Risposte brevi"}'
        )
        self.assertEqual(visible, "Ricevuto.")
        self.assertEqual(updates, [(["preferenze"], "Risposte brevi")])

    def test_first_message_creates_private_seed_and_remembers_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "state": os.path.join(directory, "state.sqlite"),
                "codex_users_root": os.path.join(directory, "users"),
            }
            user = {"user_id": 3, "username": "prova"}
            first_commands = []

            def runner(command, **_kwargs):
                first_commands.append(command)
                output_path = command[command.index("-o") + 1]
                with open(output_path, "w", encoding="utf-8") as output:
                    output.write("Bau allo specchio.")
                return SimpleNamespace(
                    returncode=0,
                    stdout='{"type":"thread.started","thread_id":"thread-3"}\n',
                    stderr="",
                )

            result = ask_codex("ciao", config, user, runner=runner)
            workspace = os.path.join(config["codex_users_root"], "3")
            self.assertEqual(result, {"codex": "Bau allo specchio."})
            self.assertTrue(os.path.isfile(os.path.join(workspace, "AGENTS.md")))
            self.assertTrue(os.path.islink(os.path.join(workspace, "MIRROR")))
            self.assertIn("read-only", first_commands[0])

            commands = []

            def resume_runner(command, **_kwargs):
                commands.append(command)
                output_path = command[command.index("-o") + 1]
                with open(output_path, "w", encoding="utf-8") as output:
                    output.write("Ancora bau.")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            ask_codex("ancora", config, user, runner=resume_runner)
            self.assertIn("resume", commands[0])
            self.assertIn("thread-3", commands[0])
            self.assertIn("read-only", commands[0])

    def test_empty_message_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "serve una frase"):
            ask_codex("  ", {"state": ":memory:"}, {"user_id": 1, "username": "x"})

    def test_live_console_context_is_in_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "state": os.path.join(directory, "state.sqlite"),
                "codex_users_root": os.path.join(directory, "users"),
            }
            prompts = []

            def runner(command, **_kwargs):
                prompts.append(command[-1])
                output_path = command[command.index("-o") + 1]
                with open(output_path, "w", encoding="utf-8") as output:
                    output.write("Vedo il disco.")
                return SimpleNamespace(
                    returncode=0,
                    stdout='{"type":"thread.started","thread_id":"thread-live"}\n',
                    stderr="",
                )

            ask_codex(
                "quali risorse?", config,
                {"user_id": 8, "username": "prova"}, runner=runner,
                console_context={"resources": [{"resource_id": "covo/disk"}]},
            )
            self.assertIn("covo/disk", prompts[0])
            self.assertIn("senza chiedere all'utente", prompts[0])
            workspace = os.path.join(config["codex_users_root"], "8")
            self.assertTrue(os.path.islink(os.path.join(workspace, "MIRROR")))

    def test_pending_commands_are_delivered_once(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "state": os.path.join(directory, "state.sqlite"),
                "codex_users_root": os.path.join(directory, "users"),
            }
            user = {"user_id": 4, "username": "prova"}
            remember_console_event(
                config, user["user_id"], "help", "riuscito",
                {"commands": ["help"]},
            )
            prompts = []

            def runner(command, **_kwargs):
                prompts.append(command[-1])
                output_path = command[command.index("-o") + 1]
                with open(output_path, "w", encoding="utf-8") as output:
                    output.write("Bau.")
                return SimpleNamespace(
                    returncode=0,
                    stdout='{"type":"thread.started","thread_id":"thread-4"}\n',
                    stderr="",
                )

            ask_codex("ciao", config, user, runner=runner)
            ask_codex("ancora", config, user, runner=runner)
            self.assertIn('ha eseguito: "help"', prompts[0])
            self.assertNotIn('ha eseguito: "help"', prompts[1])


if __name__ == "__main__":
    unittest.main()
