"""Pure tests for automatic diagram block layout.

Run with:
    python tests/test_diagramlayout.py
"""

import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")
if PACKAGE_DIR not in sys.path:
	sys.path.append(PACKAGE_DIR)

from DiagramLayout import compute_autolayout


def test_layout_follows_connections_and_avoids_overlaps():
	blocks = [
		(0, 0, 100, 50),
		(0, 0, 120, 60),
		(0, 0, 80, 40),
		(0, 0, 90, 45),
	]
	positions = compute_autolayout(blocks, [(0, 1), (1, 2)])

	assert positions[0][0] < positions[1][0] < positions[2][0]
	assert positions[3][0] == positions[0][0]

	for first in range(len(blocks)):
		for second in range(first + 1, len(blocks)):
			x1, y1 = positions[first]
			x2, y2 = positions[second]
			w1, h1 = blocks[first][2:]
			w2, h2 = blocks[second][2:]
			assert (
				x1 + w1 <= x2
				or x2 + w2 <= x1
				or y1 + h1 <= y2
				or y2 + h2 <= y1
			)


def test_layout_keeps_cycles_in_one_column():
	blocks = [(0, 0, 100, 50) for _ in range(3)]
	positions = compute_autolayout(blocks, [(0, 1), (1, 2), (2, 1)])

	assert positions[0][0] < positions[1][0]
	assert positions[1][0] == positions[2][0]


def test_layout_handles_empty_diagrams():
	assert compute_autolayout([], []) == []


if __name__ == "__main__":
	test_layout_follows_connections_and_avoids_overlaps()
	test_layout_keeps_cycles_in_one_column()
	test_layout_handles_empty_diagrams()
	print("All diagram layout tests passed!")
