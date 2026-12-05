"""Overlap tests between hitboxes, hurtboxes and nullboxes, worked out from their collision shapes.

Godot's own overlap results only refresh once per physics step, so they cannot be used while a
rollback re-runs several frames within one step.

A shape is ("circle", x, y, radius) or ("polygon", points) with points a tuple of (x, y).
Polygons must be convex.
"""
import math


def read_shapes(area) -> list:
	"""The shapes of an Area2D's CollisionShape2D and CollisionPolygon2D children, in the area's coordinates.

	Circle and rectangle shapes and convex polygons are supported. The collision nodes may be
	moved and rotated inside the area, but not scaled.
	"""
	shapes = []
	for index in range(area.get_child_count()):
		child = area.get_child(index)
		kind = child.get_class()
		if kind == "CollisionPolygon2D":
			points = [(point.x, point.y) for point in child.polygon]
		elif kind == "CollisionShape2D" and child.shape is not None:
			shape = child.shape
			shape_kind = shape.get_class()
			if shape_kind == "CircleShape2D":
				position = child.position
				shapes.append(("circle", position.x, position.y, shape.radius))
				continue
			if shape_kind != "RectangleShape2D":
				raise ValueError(f"{area.get_name()}: {shape_kind} is not supported for hit detection")
			half = shape.size * 0.5
			points = [(-half.x, -half.y), (half.x, -half.y), (half.x, half.y), (-half.x, half.y)]
		else:
			continue
		if len(points) >= 3:
			position = child.position
			shapes.append(_place_shape(("polygon", tuple(points)), position.x, position.y, child.rotation))
	return shapes


def world_shapes(area, shapes: list) -> list:
	"""`shapes` from read_shapes(area), moved to where the area is in the world right now."""
	position = area.global_position
	return [_place_shape(shape, position.x, position.y, area.global_rotation) for shape in shapes]


def overlaps(shapes_a: list, shapes_b: list) -> bool:
	"""True if any shape of one list touches any shape of the other."""
	return any(_shapes_overlap(a, b) for a in shapes_a for b in shapes_b)


def _place_shape(shape: tuple, x: float, y: float, rotation: float) -> tuple:
	cos, sin = math.cos(rotation), math.sin(rotation)
	if shape[0] == "circle":
		_, center_x, center_y, radius = shape
		return ("circle", x + center_x * cos - center_y * sin, y + center_x * sin + center_y * cos, radius)
	return ("polygon", tuple((x + px * cos - py * sin, y + px * sin + py * cos) for px, py in shape[1]))


def _shapes_overlap(a: tuple, b: tuple) -> bool:
	if a[0] == "circle" and b[0] == "circle":
		reach = a[3] + b[3]
		return (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2 <= reach * reach
	if a[0] == "circle":
		return _polygon_touches_circle(b[1], a[1], a[2], a[3])
	if b[0] == "circle":
		return _polygon_touches_circle(a[1], b[1], b[2], b[3])
	return _polygons_overlap(a[1], b[1])


def _edges(points: tuple):
	return zip(points, points[1:] + points[:1])


def _polygon_touches_circle(points: tuple, center_x: float, center_y: float, radius: float) -> bool:
	sides = set()  # which side of each edge the center is on; all the same means it is inside
	for (ax, ay), (bx, by) in _edges(points):
		edge_x, edge_y = bx - ax, by - ay
		to_center_x, to_center_y = center_x - ax, center_y - ay
		length_squared = edge_x * edge_x + edge_y * edge_y
		# Closest point of the edge to the center, as a fraction of the way from a to b.
		along = 0.0
		if length_squared > 0.0:
			along = max(0.0, min(1.0, (to_center_x * edge_x + to_center_y * edge_y) / length_squared))
		gap_x, gap_y = to_center_x - edge_x * along, to_center_y - edge_y * along
		if gap_x * gap_x + gap_y * gap_y <= radius * radius:
			return True
		sides.add(edge_x * to_center_y - edge_y * to_center_x > 0.0)
	return len(sides) == 1


def _polygons_overlap(points_a: tuple, points_b: tuple) -> bool:
	# Separating axis test: convex polygons are apart exactly when some edge normal separates them.
	for (ax, ay), (bx, by) in (*_edges(points_a), *_edges(points_b)):
		normal_x, normal_y = by - ay, ax - bx
		spans = []
		for points in (points_a, points_b):
			distances = [px * normal_x + py * normal_y for px, py in points]
			spans.append((min(distances), max(distances)))
		if spans[0][1] < spans[1][0] or spans[1][1] < spans[0][0]:
			return False
	return True
