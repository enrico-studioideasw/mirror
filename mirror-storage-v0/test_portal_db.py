import secrets
import unittest

from portal_db import (
    MICRO_M, TRIAL_CREDIT_M, authenticate, balance, charge, connect, create_session,
    register, session_user, transactions,
)


class PortalDatabaseIntegrationTests(unittest.TestCase):
    config = None

    def test_registration_authentication_and_single_credit(self):
        username = "test-" + secrets.token_hex(8)
        password = "prova-mirror-123"
        created = register(self.config, username, password)
        try:
            self.assertEqual(created["balance_um"], TRIAL_CREDIT_M * MICRO_M)
            self.assertEqual(balance(self.config, created["user_id"]), 1000 * MICRO_M)
            self.assertEqual(authenticate(self.config, username, password)["user_id"], created["user_id"])
            self.assertIsNone(authenticate(self.config, username, "password-sbagliata"))
            session_id = create_session(self.config, created["user_id"])
            self.assertEqual(session_user(self.config, session_id)["username"], username)
            self.assertEqual(transactions(self.config, created["user_id"])[0]["reason"], "trial_credit")
            charged = charge(self.config, created["user_id"], 7, "test-allocation")
            self.assertEqual(charged, 7)
            self.assertEqual(charge(self.config, created["user_id"], 7, "test-allocation"), 7)
            self.assertEqual(balance(self.config, created["user_id"]), 1000 * MICRO_M - 7)
            with self.assertRaises(ValueError):
                register(self.config, username, password)
            self.assertEqual(balance(self.config, created["user_id"]), 1000 * MICRO_M - 7)
        finally:
            db = connect(self.config)
            with db.cursor() as cursor:
                cursor.execute("DELETE FROM sessions WHERE user_id = %s", (created["user_id"],))
                cursor.execute("DELETE FROM ledger WHERE user_id = %s", (created["user_id"],))
                cursor.execute("DELETE FROM accounts WHERE user_id = %s", (created["user_id"],))
                cursor.execute("DELETE FROM users WHERE user_id = %s", (created["user_id"],))
            db.commit()
            db.close()


if __name__ == "__main__":
    unittest.main()
