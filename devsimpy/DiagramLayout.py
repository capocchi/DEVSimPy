"""Automatic layout helpers for DEVS diagrams."""

import networkx as nx


def compute_autolayout(blocks, connections, margin=50, horizontal_gap=100, vertical_gap=50):
	"""Return non-overlapping top-left positions arranged by connection flow.

	``blocks`` contains ``(x, y, width, height)`` tuples. ``connections``
	contains directed pairs of block indexes, from source to target.
	"""
	if not blocks:
		return []

	graph = nx.DiGraph()
	graph.add_nodes_from(range(len(blocks)))
	graph.add_edges_from(connections)

	components = list(nx.strongly_connected_components(graph))
	layered_graph = nx.condensation(graph, components)
	layers = {component: 0 for component in layered_graph}

	for component in nx.topological_sort(layered_graph):
		for successor in layered_graph.successors(component):
			layers[successor] = max(layers[successor], layers[component] + 1)

	block_layers = {}
	for component, layer in layers.items():
		for index in layered_graph.nodes[component]["members"]:
			block_layers[index] = layer

	layer_indexes = {}
	for index, layer in block_layers.items():
		layer_indexes.setdefault(layer, []).append(index)

	for indexes in layer_indexes.values():
		indexes.sort(key=lambda index: (blocks[index][1], blocks[index][0], index))

	layer_widths = {
		layer: max(blocks[index][2] for index in indexes)
		for layer, indexes in layer_indexes.items()
	}
	layer_x = {}
	x = margin
	for layer in sorted(layer_indexes):
		layer_x[layer] = x
		x += layer_widths[layer] + horizontal_gap

	positions = [None] * len(blocks)
	for layer, indexes in layer_indexes.items():
		y = margin
		for index in indexes:
			positions[index] = (layer_x[layer], y)
			y += blocks[index][3] + vertical_gap

	return positions
