import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from mirror_node import announce_to_portal, portal_payload


class Handler(BaseHTTPRequestHandler):
    received = None

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        Handler.received = {
            "path": self.path,
            "content_type": self.headers["Content-Type"],
            "body": json.loads(self.rfile.read(length)),
        }
        self.send_response(204)
        self.end_headers()

    def log_message(self, _format, *_args):
        pass


class PortalTests(unittest.TestCase):
    def test_announcement_contains_only_public_catalog_coordinates(self):
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        config = {
            "node_id": "test-node",
            "MIRROR_PORTAL": "http://127.0.0.1:{}/announce".format(
                server.server_port
            ),
            "catalog": {
                "host": "127.0.0.1",
                "public_host": "mirror.example.net",
                "port": 7443,
                "auth_token": "NON-DEVE-USCIRE",
            },
        }
        try:
            announce_to_portal(config)
            thread.join(timeout=2)
        finally:
            server.server_close()
        self.assertEqual(Handler.received["path"], "/announce")
        self.assertEqual(Handler.received["content_type"], "application/json")
        self.assertEqual(Handler.received["body"], portal_payload(config))
        self.assertNotIn("auth_token", json.dumps(Handler.received["body"]))


if __name__ == "__main__":
    unittest.main()
