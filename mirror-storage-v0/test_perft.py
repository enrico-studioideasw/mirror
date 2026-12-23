import unittest

import chess

from mirror_perft import count_nodes


class PerftTests(unittest.TestCase):
    def test_starting_position_reference_counts(self):
        expected = [1, 20, 400, 8902, 197281]
        for depth, nodes in enumerate(expected):
            self.assertEqual(count_nodes(chess.Board(), depth), nodes)


if __name__ == "__main__":
    unittest.main()
