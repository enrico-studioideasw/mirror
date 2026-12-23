import json
import os
import secrets
import unittest

from knowledge_db import remember, render
from portal_db import connect, register


class KnowledgeDatabaseIntegrationTests(unittest.TestCase):
    config = None

    @classmethod
    def setUpClass(cls):
        path = os.environ.get("MIRROR_PORTAL_DB_CONFIG")
        if not path:
            raise unittest.SkipTest("MIRROR_PORTAL_DB_CONFIG non configurato")
        with open(path, encoding="utf-8") as source:
            cls.config = json.load(source)

    def test_private_leaf_overrides_global_only_for_its_owner(self):
        suffix = secrets.token_hex(8)
        first = register(self.config, "knowledge-a-" + suffix, "prova-mirror-123")
        second = register(self.config, "knowledge-b-" + suffix, "prova-mirror-123")
        try:
            original = render(self.config, first["user_id"])
            self.assertIn("M: M e' credito interno", original)

            remember(
                self.config, first["user_id"], ["M"],
                "Per questo utente M significa memoria personale.",
            )

            private = render(self.config, first["user_id"])
            other = render(self.config, second["user_id"])
            self.assertIn("M: Per questo utente M significa memoria personale.", private)
            self.assertNotIn("M: M e' credito interno", private)
            self.assertIn("M: M e' credito interno", other)
            self.assertNotIn("memoria personale", other)
        finally:
            db = connect(self.config)
            with db.cursor() as cursor:
                for user_id in (first["user_id"], second["user_id"]):
                    cursor.execute(
                        "DELETE e FROM knowledge_edges e "
                        "JOIN knowledge_nodes n ON n.node_id = e.parent_node_id "
                        "WHERE n.owner_user_id = %s", (user_id,),
                    )
                    cursor.execute(
                        "DELETE FROM knowledge_roots WHERE owner_user_id = %s",
                        (user_id,),
                    )
                    cursor.execute(
                        "DELETE FROM knowledge_nodes WHERE owner_user_id = %s",
                        (user_id,),
                    )
                    cursor.execute("DELETE FROM ledger WHERE user_id = %s", (user_id,))
                    cursor.execute("DELETE FROM accounts WHERE user_id = %s", (user_id,))
                    cursor.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
            db.commit()
            db.close()


if __name__ == "__main__":
    unittest.main()
