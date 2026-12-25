# -*- coding: utf-8 -*- # noqa: UP009

"""Pure tests for connection curve routing around model blocks.

Run with:
    python tests/test_connectioncurve.py
"""

import builtins
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")
if PACKAGE_DIR not in sys.path:
	sys.path.insert(0, PACKAGE_DIR)

import config

builtins.__dict__.update(config.GLOBAL_SETTINGS)
builtins.__dict__.update(config.USER_SETTINGS)
builtins.GUI_FLAG = False

import Container as C


def _block(label, x=0, y=0, inputs=1, outputs=1):
	"""Create a block moved to ``(x, y)``."""
	block = C.Block(label, inputs, outputs)
	block.move(x, y)
	return block


def _diagram(*shapes):
	"""Create a diagram containing ``shapes``."""
	diagram = C.Diagram()
	for shape in shapes:
		diagram.AddShape(shape)
	return diagram


def _connection(diagram, source, target):
	"""Create a connection from ``source`` output 0 to ``target`` input 0."""
	connection = C.ConnectionShape()
	connection.setInput(source, 0)
	connection.setOutput(target, 0)
	connection.x[0], connection.y[0] = source.getPortXY("output", 0)
	connection.x[-1], connection.y[-1] = target.getPortXY("input", 0)
	diagram.AddShape(connection)
	connection._drawing_diagram = diagram
	return connection


def _curve(connection):
	"""Return curve points for the connection's stored endpoints."""
	return connection.get_bezier_curve_points(list(zip(connection.x, connection.y)))


def _bounds(*shapes):
	"""Return raw rectangular bounds for ``shapes``."""
	return [C._shape_bounds_rect(shape) for shape in shapes]


def test_curve_routes_around_intervening_block():
	source = _block("Source")
	middle = _block("Middle", 150, 0)
	target = _block("Target", 300, 0)
	diagram = _diagram(source, middle, target)
	connection = _connection(diagram, source, target)
	points = _curve(connection)
	rects = _bounds(source, middle, target)

	start = connection.x[0], connection.y[0]
	end = connection.x[-1], connection.y[-1]

	assert points[0] == start
	assert points[-1] == end
	assert len(points) > 2
	assert C._segment_intersects_rect(start, end, rects[1])
	assert C._path_avoids_rects(points, rects)
	assert _curve(connection) == points


def test_curve_without_obstacles_avoids_host_blocks():
	source = _block("Source", 0, 0, outputs=1, inputs=0)
	target = _block("Target", 300, 150, inputs=1, outputs=0)
	diagram = _diagram(source, target)
	connection = _connection(diagram, source, target)
	points = _curve(connection)
	rects = _bounds(source, target)

	assert points[0] == (connection.x[0], connection.y[0])
	assert points[-1] == (connection.x[-1], connection.y[-1])
	assert len(points) > 2
	assert C._path_avoids_rects(points, rects)


def test_manual_waypoints_are_preserved_and_smoothed():
	connection = C.ConnectionShape()
	waypoints = [(0.0, 0.0), (100.0, 80.0), (200.0, 0.0)]
	points = connection.get_bezier_curve_points(waypoints)

	assert points[0] == waypoints[0]
	assert points[-1] == waypoints[-1]
	assert len(points) > len(waypoints)
	assert any(
		point[1] > 60.0 for point in points[1:-1]
	), "smoothed curve should pass near the manual waypoint"


if __name__ == "__main__":
	test_curve_routes_around_intervening_block()
	test_curve_without_obstacles_avoids_host_blocks()
	test_manual_waypoints_are_preserved_and_smoothed()
	print("All connection curve tests passed!")
