"""
build123d imports

name: test_shape_list.py
by:   Gumyr
date: January 22, 2025

desc:
    This python module contains tests for the build123d project.

license:

    Copyright 2025 Gumyr

    Licensed under the Apache License, Version 2.0 (the "License");
    you may not use this file except in compliance with the License.
    You may obtain a copy of the License at

        http://www.apache.org/licenses/LICENSE-2.0

    Unless required by applicable law or agreed to in writing, software
    distributed on an "AS IS" BASIS,
    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
    See the License for the specific language governing permissions and
    limitations under the License.

"""

# Always equal to any other object, to test that __eq__ cooperation is working
import copy
import io
import math
import re
import unittest

from IPython.lib import pretty
from build123d.build_common import GridLocations, PolarLocations
from build123d.build_enums import Convexity, GeomType, SortBy
from build123d.build_part import BuildPart
from build123d.geometry import Axis, Plane, Pos, Vector
from build123d.objects_part import Box, Cylinder
from build123d.objects_sketch import Circle, RegularPolygon
from build123d.operations_generic import fillet
from build123d.topology import (
    Compound,
    Edge,
    Face,
    ShapeList,
    Shell,
    Solid,
    topo_distance_to,
    Vertex,
    Wire,
)


class AlwaysEqual:
    def __eq__(self, other):
        return True


class TestShapeList(unittest.TestCase):
    """Test ShapeList functionality"""

    def assertDunderStrEqual(self, actual: str, expected_lines: list[str]):
        actual_lines = actual.splitlines()
        self.assertEqual(len(actual_lines), len(expected_lines))
        for actual_line, expected_line in zip(actual_lines, expected_lines):
            start, end = re.split(
                r"at 0x[0-9a-f]+", expected_line, maxsplit=2, flags=re.I
            )
            self.assertTrue(actual_line.startswith(start))
            self.assertTrue(actual_line.endswith(end))

    def assertDunderReprEqual(self, actual: str, expected: str):
        splitter = r"at 0x[0-9a-f]+"
        actual_split_list = re.split(splitter, actual, maxsplit=0, flags=re.I)
        expected_split_list = re.split(splitter, expected, maxsplit=0, flags=re.I)
        for actual_split, expected_split in zip(actual_split_list, expected_split_list):
            self.assertEqual(actual_split, expected_split)

    def test_sort_by(self):
        faces = Solid.make_box(1, 2, 3).faces() < Face.area
        self.assertAlmostEqual(faces[-1].area, 2, 5)

    def test_sort_by_lambda(self):
        c = Solid.make_cone(2, 1, 2)
        flat_faces = c.faces().filter_by(GeomType.PLANE)
        sorted_flat_faces = flat_faces.sort_by(lambda f: f.area)
        smallest = sorted_flat_faces[0]
        largest = sorted_flat_faces[-1]

        self.assertAlmostEqual(smallest.area, math.pi * 1**2, 5)
        self.assertAlmostEqual(largest.area, math.pi * 2**2, 5)

    def test_sort_by_property(self):
        box1 = Box(1, 1, 1)
        box2 = Box(2, 2, 2)
        box3 = Box(3, 3, 3)
        unsorted_boxes = ShapeList([box2, box3, box1])
        assert unsorted_boxes.sort_by(Solid.volume) == [box1, box2, box3]
        assert unsorted_boxes.sort_by(Solid.volume, reverse=True) == [box3, box2, box1]

    def test_sort_by_invalid(self):
        with self.assertRaises(ValueError):
            Solid.make_box(1, 1, 1).faces().sort_by(">Z")

    def test_filter_by_geomtype(self):
        non_planar_faces = (
            Solid.make_cylinder(1, 1).faces().filter_by(GeomType.PLANE, reverse=True)
        )
        self.assertEqual(len(non_planar_faces), 1)
        self.assertAlmostEqual(non_planar_faces[0].area, 2 * math.pi, 5)

        with self.assertRaises(ValueError):
            Solid.make_box(1, 1, 1).faces().filter_by("True")

    def test_filter_by_axis(self):
        box = Solid.make_box(1, 1, 1)
        self.assertEqual(len(box.faces().filter_by(Axis.X)), 2)
        self.assertEqual(len(box.edges().filter_by(Axis.X)), 4)
        self.assertEqual(len(box.vertices().filter_by(Axis.X)), 0)

    def test_filter_by_axis_cylinder(self):
        faces = Solid.make_cylinder(1, 2, Plane.YZ).faces()  # axis along X
        along = faces.filter_by(Axis.X)
        self.assertEqual(len(along), 3)  # the two caps and the cylinder
        self.assertEqual(len(along.filter_by(GeomType.CYLINDER)), 1)
        self.assertEqual(len(faces.filter_by(Axis.Z)), 0)
        self.assertEqual(len(faces.filter_by(Axis.X, reverse=True)), 0)
        # anti-parallel and offset axes match too
        self.assertEqual(len(faces.filter_by(Axis((5, 5, 5), (-1, 0, 0)))), 3)

    def test_filter_by_axis_of_rotation(self):
        spline = Edge.make_spline([(1, 0, 0), (2, 0, 1), (1, 0, 2)])
        for name, shape in {
            "cone": Solid.make_cone(2, 1, 2, Plane.YZ),
            "sphere": Solid.make_sphere(1, Plane.YZ),
            "torus": Solid.make_torus(3, 1, Plane.YZ),
            "revolution": Plane.YZ * Face.revolve(spline, 360, Axis.Z),
        }.items():
            with self.subTest(surface=name):
                curved = shape.faces().filter_by(GeomType.PLANE, reverse=True)
                self.assertEqual(len(curved), 1)
                self.assertEqual(len(curved.filter_by(Axis.X)), 1)
                self.assertEqual(len(curved.filter_by(Axis.Z)), 0)
        # a face with no axis of rotation is never matched
        freeform = Face.make_surface_from_array_of_points(
            [[(0, 0, 0), (0, 1, 1)], [(1, 0, 1), (1, 1, 0)]]
        )
        for axis in (Axis.X, Axis.Y, Axis.Z):
            self.assertEqual(len(ShapeList([freeform]).filter_by(axis)), 0)

    def test_filter_by_plane(self):
        c1 = Cylinder(1, 3)
        c2 = Cylinder(1, 3, rotation=(90, 0, 0))

        sel1 = c1.faces().filter_by(Plane.XY)
        sel2 = c1.edges().filter_by(Plane.XY)
        sel3 = c2.faces().filter_by(Plane.XZ)
        sel4 = c2.edges().filter_by(Plane.XZ)
        sel5 = c1.wires().filter_by(Plane.XY)
        sel6 = c2.wires().filter_by(Plane.XZ)

        self.assertEqual(len(sel1), 2)
        self.assertEqual(len(sel2), 2)
        self.assertEqual(len(sel3), 2)
        self.assertEqual(len(sel4), 2)
        self.assertEqual(len(sel5), 2)
        self.assertEqual(len(sel6), 2)

    def test_filter_by_callable_predicate(self):
        boxes = [Solid.make_box(1, 1, 1) for _ in range(3)]
        boxes[0].label = "A"
        boxes[1].label = "A"
        boxes[2].label = "B"
        shapelist = ShapeList(boxes)

        self.assertEqual(len(shapelist.filter_by(lambda s: s.label == "A")), 2)
        self.assertEqual(len(shapelist.filter_by(lambda s: s.label == "B")), 1)

    def test_filter_by_property(self):
        box1 = Box(2, 2, 2)
        box2 = Box(2, 2, 2).translate((1, 1, 1))
        assert len((box1 + box2).edges().filter_by(Edge.is_interior)) == 6
        assert len((box1 - box2).edges().filter_by(Edge.is_interior)) == 3

    def test_filter_by_value_exact_geometry(self):
        box = Box(10, 20, 30)
        edges = box.edges().filter_by_value(Edge.length, 30)
        self.assertIsInstance(edges, ShapeList)
        self.assertEqual(len(edges), 4)
        self.assertTrue(all(abs(e.length - 30) < 1e-9 for e in edges))
        self.assertEqual(len(box.faces().filter_by_value(Face.area, 600)), 2)
        self.assertEqual(len(box.edges().filter_by_value(Edge.length, 25)), 0)
        rest = box.edges().filter_by_value(Edge.length, 30, reverse=True)
        self.assertEqual(sorted(round(e.length) for e in rest), [10] * 4 + [20] * 4)

    def test_filter_by_value_rounding_neighbours(self):
        # both are within 1e-6 of 30 but round to different group_by keys
        below = Edge.make_line((0, 0), (29.9999994, 0))
        above = Edge.make_line((0, 1), (30.0000004, 1))
        other = Edge.make_line((0, 2), (31, 2))
        shapes = ShapeList([below, above, other])
        self.assertEqual(len(shapes.group_by(Edge.length)), 3)
        self.assertEqual(shapes.filter_by_value(Edge.length, 30), [below, above])

    def test_filter_by_value_tolerance(self):
        edges = Box(10, 20, 30.001).edges()
        self.assertEqual(len(edges.filter_by_value(Edge.length, 30)), 0)
        self.assertEqual(len(edges.filter_by_value(Edge.length, 30, tolerance=1e-4)), 0)
        self.assertEqual(len(edges.filter_by_value(Edge.length, 30, tolerance=1e-2)), 4)
        edge = edges[:1]
        # inclusive, and computed on the numbers as given rather than as floats
        self.assertEqual(edge.filter_by_value(lambda _: 1.125, 1, 0.125), edge)
        self.assertEqual(edge.filter_by_value(lambda _: 2**53 + 1, 2**53, 0), [])

    def test_filter_by_value_callable(self):
        top = Box(10, 20, 30).faces().filter_by_value(lambda f: f.center().Z, 15)
        self.assertEqual(len(top), 1)
        self.assertAlmostEqual(top[0].center().Z, 15, 5)
        self.assertAlmostEqual(top[0].area, 200, 5)

    def test_filter_by_value_non_numeric(self):
        faces = Cylinder(1, 3).faces()
        self.assertEqual(len(faces.filter_by_value(Face.geom_type, GeomType.PLANE)), 2)
        self.assertEqual(
            len(faces.filter_by_value(Face.geom_type, GeomType.CYLINDER)), 1
        )
        pocket = Box(20, 20, 10) - Pos(Z=5) * Box(10, 10, 10)
        concave = pocket.edges().filter_by_value(Edge.convexity, Convexity.CONCAVE)
        self.assertEqual(len(concave), 8)

    def test_filter_by_value_radius_over_mixed_faces(self):
        box = Box(20, 20, 10)
        part = fillet(box.edges().filter_by(Axis.Z), 2) - Cylinder(3, 10)
        faces = part.faces()
        fillets = faces.filter_by_value(Face.radius, 2)
        self.assertEqual(len(fillets), 4)
        self.assertTrue(all(f.geom_type == GeomType.CYLINDER for f in fillets))
        self.assertEqual(len(faces.filter_by_value(Face.radius, 3)), 1)
        # a planar face has no radius, so it is never a match and always in the rest
        rest = faces.filter_by_value(Face.radius, 2, reverse=True)
        self.assertEqual(len(rest), len(faces) - 4)
        self.assertEqual(len(rest.filter_by(GeomType.PLANE)), len(rest) - 1)
        self.assertEqual(faces.filter_by_value(Face.radius, None), [])
        self.assertEqual(faces.filter_by_value(Face.radius, None, reverse=True), faces)

    def test_filter_by_value_empty_list(self):
        self.assertEqual(ShapeList().filter_by_value(Edge.length, 30), [])

    def test_first_last(self):
        vertices = (
            Solid.make_box(1, 1, 1).vertices().sort_by(Axis((0, 0, 0), (1, 1, 1)))
        )
        self.assertAlmostEqual(Vector(vertices.last), (1, 1, 1), 5)
        self.assertAlmostEqual(Vector(vertices.first), (0, 0, 0), 5)

    def test_group_by(self):
        vertices = Solid.make_box(1, 1, 1).vertices().group_by(Axis.Z)
        self.assertEqual(len(vertices[0]), 4)

        edges = Solid.make_box(1, 1, 1).edges().group_by(Edge.length)
        self.assertEqual(len(edges[0]), 12)

        edges = (
            Solid.make_cone(2, 1, 2)
            .edges()
            .filter_by(GeomType.CIRCLE)
            .group_by(Edge.radius)
        )
        self.assertEqual(len(edges[0]), 1)

        edges = (Solid.make_cone(2, 1, 2).edges() | GeomType.CIRCLE) << Edge.radius
        self.assertAlmostEqual(edges[0].length, 2 * math.pi, 5)

        vertices = (
            Solid.make_box(1, 1, 1).vertices().group_by(Vertex(0, 0, 0).distance_to)
        )
        self.assertAlmostEqual(Vector(vertices[-1][0]), (1, 1, 1), 5)

        box = Solid.make_box(1, 1, 2)
        self.assertEqual(len(box.faces().group_by(Face.area)[0]), 2)
        self.assertEqual(len(box.faces().group_by(Face.area)[1]), 4)

        line = Edge.make_line((0, 0, 0), (1, 1, 2))
        vertices_by_line = box.vertices().group_by(line)
        self.assertEqual(len(vertices_by_line[0]), 1)
        self.assertEqual(len(vertices_by_line[1]), 2)
        self.assertEqual(len(vertices_by_line[2]), 1)
        self.assertEqual(len(vertices_by_line[3]), 1)
        self.assertEqual(len(vertices_by_line[4]), 2)
        self.assertEqual(len(vertices_by_line[5]), 1)
        self.assertAlmostEqual(Vector(vertices_by_line[0][0]), (0, 0, 0), 5)
        self.assertAlmostEqual(Vector(vertices_by_line[-1][0]), (1, 1, 2), 5)

        with BuildPart() as boxes:
            with GridLocations(10, 10, 3, 3):
                Box(1, 1, 1)
            with PolarLocations(100, 10):
                Box(1, 1, 2)
        self.assertEqual(len(boxes.solids().group_by(Solid.volume)[-1]), 10)
        self.assertEqual(len((boxes.solids()) << Solid.volume), 9)

        with self.assertRaises(ValueError):
            boxes.solids().group_by("AREA")

    def test_group_by_callable_predicate(self):
        boxesA = [Solid.make_box(1, 1, 1) for _ in range(3)]
        boxesB = [Solid.make_box(1, 1, 1) for _ in range(2)]
        for box in boxesA:
            box.label = "A"
        for box in boxesB:
            box.label = "B"
        boxNoLabel = Solid.make_box(1, 1, 1)

        shapelist = ShapeList(boxesA + boxesB + [boxNoLabel])
        result = shapelist.group_by(lambda shape: shape.label)

        self.assertEqual([len(group) for group in result], [1, 3, 2])

    def test_group_by_property(self):
        box1 = Box(2, 2, 2)
        box2 = Box(2, 2, 2).translate((1, 1, 1))
        g1 = (box1 + box2).edges().group_by(Edge.is_interior)
        assert len(g1.group(True)) == 6
        assert len(g1.group(False)) == 24

        g2 = (box1 - box2).edges().group_by(Edge.is_interior)
        assert len(g2.group(True)) == 3
        assert len(g2.group(False)) == 18

    def test_group_by_retrieve_groups(self):
        boxesA = [Solid.make_box(1, 1, 1) for _ in range(3)]
        boxesB = [Solid.make_box(1, 1, 1) for _ in range(2)]
        for box in boxesA:
            box.label = "A"
        for box in boxesB:
            box.label = "B"
        boxNoLabel = Solid.make_box(1, 1, 1)

        shapelist = ShapeList(boxesA + boxesB + [boxNoLabel])
        result = shapelist.group_by(lambda shape: shape.label)

        self.assertEqual(len(result.group("")), 1)
        self.assertEqual(len(result.group("A")), 3)
        self.assertEqual(len(result.group("B")), 2)
        self.assertEqual(result.group(""), result[0])
        self.assertEqual(result.group("A"), result[1])
        self.assertEqual(result.group("B"), result[2])
        self.assertEqual(result.group_for(boxesA[0]), result.group_for(boxesA[0]))
        self.assertNotEqual(result.group_for(boxesA[0]), result.group_for(boxesB[0]))
        with self.assertRaises(KeyError):
            result.group("C")

    def test_group_by_str_repr(self):
        nonagon = RegularPolygon(5, 9)

        expected = [
            "[[<build123d.topology.one_d.Edge at 0x1277f6e1cd0>],",
            " [<build123d.topology.one_d.Edge at 0x1277f6e1c10>,",
            "  <build123d.topology.one_d.Edge at 0x1277fd8a090>],",
            " [<build123d.topology.one_d.Edge at 0x1277f75d690>,",
            "  <build123d.topology.one_d.Edge at 0x127760d9310>],",
            " [<build123d.topology.one_d.Edge at 0x12777261f90>,",
            "  <build123d.topology.one_d.Edge at 0x1277f6bd2d0>],",
            " [<build123d.topology.one_d.Edge at 0x1276fbb0590>,",
            "  <build123d.topology.one_d.Edge at 0x1277fec6d90>]]",
        ]
        self.assertDunderStrEqual(str(nonagon.edges().group_by(Axis.X)), expected)

        expected_repr = (
            "[[<build123d.topology.one_d.Edge object at 0x000001277FEC6D90>],"
            " [<build123d.topology.one_d.Edge object at 0x000001277F6BCC10>,"
            " <build123d.topology.one_d.Edge object at 0x000001277EC3D5D0>],"
            " [<build123d.topology.one_d.Edge object at 0x000001277F6BEA90>,"
            " <build123d.topology.one_d.Edge object at 0x000001276FCB2310>],"
            " [<build123d.topology.one_d.Edge object at 0x000001277F6D10D0>,"
            " <build123d.topology.one_d.Edge object at 0x000001276FBAAD10>],"
            " [<build123d.topology.one_d.Edge object at 0x000001277FC86F90>,"
            " <build123d.topology.one_d.Edge object at 0x000001277F6E1CD0>]]"
        )
        self.assertDunderReprEqual(
            repr(nonagon.edges().group_by(Axis.X)), expected_repr
        )

        f = io.StringIO()
        p = pretty.PrettyPrinter(f)
        nonagon.edges().group_by(Axis.X)._repr_pretty_(p, cycle=True)
        self.assertEqual(f.getvalue(), "(...)")

    def test_distance(self):
        with BuildPart() as box:
            Box(1, 2, 3)
        obj = (-0.2, 0.1, 0.5)
        edges = box.edges().sort_by_distance(obj)
        distances = [Vertex(*obj).distance_to(edge) for edge in edges]
        self.assertTrue(
            all([distances[i] >= distances[i - 1] for i in range(1, len(edges))])
        )

    def test_distance_reverse(self):
        with BuildPart() as box:
            Box(1, 2, 3)
        obj = (-0.2, 0.1, 0.5)
        edges = box.edges().sort_by_distance(obj, reverse=True)
        distances = [Vertex(*obj).distance_to(edge) for edge in edges]
        self.assertTrue(
            all([distances[i] <= distances[i - 1] for i in range(1, len(edges))])
        )

    def test_distance_equal(self):
        with BuildPart() as box:
            Box(1, 1, 1)
        self.assertEqual(len(box.edges().sort_by_distance((0, 0, 0))), 12)

    def test_topological_distance_faces(self):
        box = Solid.make_box(1, 1, 1)
        faces = box.faces()
        top_face = faces.sort_by(Axis.Z)[-1]
        bottom_face = faces.sort_by(Axis.Z)[0]

        face_groups = faces.group_by(topo_distance_to(top_face))

        self.assertEqual([len(group) for group in face_groups], [1, 4, 1])
        self.assertIn(top_face, face_groups[0])
        self.assertIn(bottom_face, face_groups[2])

    def test_topological_distance_edges(self):
        wire = Face.make_rect(2, 1).outer_wire()
        edges = wire.edges()
        top_edge = edges.sort_by(Axis.Y)[-1]
        bottom_edge = edges.sort_by(Axis.Y)[0]

        edge_groups = edges.group_by(topo_distance_to(top_edge))

        self.assertEqual([len(group) for group in edge_groups], [1, 2, 1])
        self.assertIn(top_edge, edge_groups[0])
        self.assertIn(bottom_edge, edge_groups[2])

    def test_topological_distance_vertices(self):
        box = Solid.make_box(1, 1, 1)
        vertices = box.vertices()
        reference_vertex = vertices.sort_by(Axis.Z)[-1]
        opposite_vertex = vertices.sort_by_distance(reference_vertex, reverse=True)[0]

        vertex_groups = vertices.group_by(topo_distance_to(reference_vertex))

        self.assertEqual([len(group) for group in vertex_groups], [1, 3, 3, 1])
        self.assertIn(reference_vertex, vertex_groups[0])
        self.assertIn(opposite_vertex, vertex_groups[3])

    def test_topological_distance_wires(self):
        face = Face.make_rect(1, 1) - Circle(0.2)
        wires = face.wires()

        wire_groups = wires.group_by(topo_distance_to(wires[0]))

        self.assertEqual([len(group) for group in wire_groups], [1, 1])
        self.assertEqual(topo_distance_to(wires[0])(wires[0]), 0)
        self.assertEqual(topo_distance_to(wires[0])(wires[1]), math.inf)

    def test_topological_distance_multiple_sources(self):
        box = Solid.make_box(1, 1, 1)
        faces = box.faces()
        top_face = faces.sort_by(Axis.Z)[-1]
        bottom_face = faces.sort_by(Axis.Z)[0]

        face_groups = faces.group_by(topo_distance_to([top_face, bottom_face]))

        self.assertEqual([len(group) for group in face_groups], [2, 4])

    def test_filter_by_convexity(self):
        box = Box(1, 1, 1)
        self.assertEqual(len(box.edges().filter_by(Convexity.CONVEX)), 12)
        self.assertEqual(len(box.edges().filter_by(Convexity.CONVEX, reverse=True)), 0)
        pocket = Box(20, 20, 10) - Pos(Z=5) * Box(10, 10, 10)
        self.assertEqual(len(pocket.edges().filter_by(Convexity.CONCAVE)), 8)
        self.assertEqual(len(pocket.faces().filter_by(Convexity.SMOOTH)), 11)
        self.assertEqual(len(pocket.vertices().filter_by(Convexity.SADDLE)), 4)

    def test_filter_by_convexity_needs_an_element(self):
        with self.assertRaisesRegex(ValueError, "has no convexity"):
            ShapeList([Box(1, 1, 1)]).filter_by(Convexity.CONVEX)

    def test_group_by_convexity(self):
        pocket = Box(20, 20, 10) - Pos(Z=5) * Box(10, 10, 10)
        groups = pocket.edges().group_by(Convexity)
        self.assertEqual([len(g) for g in groups], [16, 8])
        self.assertEqual(len(groups.group(Convexity.CONCAVE)), 8)
        self.assertEqual(len(groups.group(Convexity.CONVEX)), 16)
        # the enum is not orderable, so sorting by it is not a thing
        with self.assertRaises(TypeError):
            pocket.edges().sort_by(Edge.convexity)

    def test_topological_distance_moved_shape(self):
        # A moved copy keeps the unmoved container as topo_parent; peers are
        # matched by TShape so the graph is still reachable
        moved_box = Pos(X=10) * Box(1, 1, 1).solid()
        edges = moved_box.edges()
        edge_groups = edges.group_by(topo_distance_to(edges[0]))

        self.assertEqual([len(group) for group in edge_groups], [1, 4, 6, 1])

    def test_topological_distance_requires_topo_parent(self):
        faces = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])

        with self.assertRaises(ValueError):
            topo_distance_to(faces[0])

    def test_topological_distance_rejects_mixed_parent_and_orphan_sources(self):
        box = Solid.make_box(1, 1, 1)
        orphan = Face.make_rect(1, 1)

        with self.assertRaises(ValueError):
            topo_distance_to([box.faces()[0], orphan])

    def test_topological_distance_requires_uniform_shape_type(self):
        box = Solid.make_box(1, 1, 1)
        mixed = ShapeList([box.faces()[0], box.edges()[0]])

        with self.assertRaises(ValueError):
            topo_distance_to(mixed)

    def test_topological_distance_source_error_checking(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((2, 0, 0)))

        with self.assertRaisesRegex(ValueError, "empty object"):
            topo_distance_to([])

        with self.assertRaisesRegex(ValueError, "requires Shape objects"):
            topo_distance_to([1])

        with self.assertRaisesRegex(ValueError, "not supported"):
            topo_distance_to(Compound([box1, box2]))

        with self.assertRaisesRegex(ValueError, "shared topo_parent"):
            topo_distance_to([box1.faces()[0], box2.faces()[0]])

    def test_topological_distance_key_error_checking(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((2, 0, 0)))
        key = topo_distance_to(box1.faces()[0])

        with self.assertRaisesRegex(ValueError, "requires Shape objects"):
            key(1)

        with self.assertRaisesRegex(ValueError, "same type"):
            key(box1.edges()[0])

        with self.assertRaisesRegex(ValueError, "topo_parent"):
            key(Face.make_rect(1, 1))

        with self.assertRaisesRegex(ValueError, "shared topo_parent"):
            key(box2.faces()[0])

    def test_vertices(self):
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        self.assertEqual(len(sl.vertices()), 8)

    def test_vertex(self):
        sl = ShapeList([Edge.make_circle(1)])
        self.assertAlmostEqual(tuple(sl.vertex()), (1, 0, 0), 5)
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        with self.assertRaisesRegex(ValueError, "Expected exactly one vertex"):
            sl.vertex()
        self.assertEqual(len(Edge().vertices()), 0)

    def test_edges(self):
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        self.assertEqual(len(sl.edges()), 8)
        self.assertEqual(len(Edge().edges()), 0)

    def test_edge(self):
        sl = ShapeList([Edge.make_circle(1)])
        self.assertAlmostEqual(sl.edge().length, 2 * 1 * math.pi, 5)
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        with self.assertRaisesRegex(ValueError, "Expected exactly one edge"):
            sl.edge()

    def test_wires(self):
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        self.assertEqual(len(sl.wires()), 2)
        self.assertEqual(len(Wire().wires()), 0)

    def test_wire(self):
        sl = ShapeList([Wire.make_circle(1)])
        self.assertAlmostEqual(sl.wire().length, 2 * 1 * math.pi, 5)
        sl = ShapeList([Face.make_rect(1, 1), Face.make_rect(1, 1, Plane((4, 4)))])
        with self.assertRaisesRegex(ValueError, "Expected exactly one wire"):
            sl.wire()

    def test_faces(self):
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        self.assertEqual(len(sl.faces()), 9)
        self.assertEqual(len(Face().faces()), 0)

    def test_face(self):
        sl = ShapeList(
            [Vertex(1, 1, 1), Edge.make_line((0, 0), (1, 1)), Face.make_rect(2, 1)]
        )
        self.assertAlmostEqual(sl.face().area, 2 * 1, 5)
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        with self.assertRaisesRegex(ValueError, "Expected exactly one face"):
            sl.face()

    def test_shells(self):
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        self.assertEqual(len(sl.shells()), 2)
        self.assertEqual(len(Shell().shells()), 0)

    def test_shell(self):
        sl = ShapeList([Vertex(1, 1, 1), Solid.make_box(1, 1, 1)])
        self.assertAlmostEqual(sl.shell().area, 6 * 1 * 1, 5)
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        with self.assertRaisesRegex(ValueError, "Expected exactly one shell"):
            sl.shell()

    def test_solids(self):
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        self.assertEqual(len(sl.solids()), 2)
        self.assertEqual(len(Solid().solids()), 0)

    def test_solid(self):
        sl = ShapeList([Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)])
        with self.assertRaisesRegex(ValueError, "Expected exactly one solid"):
            sl.solid()
        sl = ShapeList([Solid.make_box(1, 2, 3), Vertex(1, 1, 1)])
        self.assertAlmostEqual(sl.solid().volume, 1 * 2 * 3, 5)

    def test_compounds(self):
        sl = ShapeList([Box(1, 1, 1), Cylinder(1, 1)])
        self.assertEqual(len(sl.compounds()), 2)
        self.assertEqual(len(Compound().compounds()), 0)

    def test_compound(self):
        sl = ShapeList([Box(1, 1, 1), Cylinder(1, 1)])
        with self.assertRaisesRegex(ValueError, "Expected exactly one compound"):
            sl.compound()
        sl = ShapeList([Box(1, 2, 3), Vertex(1, 1, 1)])
        self.assertAlmostEqual(sl.compound().volume, 1 * 2 * 3, 5)

    def test_equal(self):
        box = Box(1, 1, 1)
        cyl = Cylinder(1, 1)
        sl = ShapeList([box, cyl])
        same = ShapeList([cyl, box])
        self.assertEqual(sl, same)
        self.assertEqual(sl, AlwaysEqual())

    def test_not_equal(self):
        sl = ShapeList([Box(1, 1, 1), Cylinder(1, 1)])
        diff = ShapeList([Box(1, 1, 1), Box(1, 2, 3)])
        self.assertNotEqual(sl, diff)
        self.assertNotEqual(sl, object())

    def test_center(self):
        self.assertEqual(tuple(ShapeList().center()), (0, 0, 0))
        self.assertEqual(
            tuple(ShapeList(Vertex(i, 0, 0) for i in range(3)).center()), (1, 0, 0)
        )


class TestShapeListEmptyAxis(unittest.TestCase):
    """Axis.__init__ always builds a gp_Ax1, so an axis with no OCCT object can
    only be produced by clearing the private attribute."""

    @staticmethod
    def _empty_axis() -> Axis:
        axis = copy.copy(Axis.Z)
        axis._wrapped = None
        return axis

    def test_group_by_empty_axis(self):
        faces = Box(1, 1, 1).faces()
        with self.assertRaisesRegex(ValueError, "Cannot group by an empty axis"):
            faces.group_by(self._empty_axis())

    def test_sort_by_empty_axis(self):
        faces = Box(1, 1, 1).faces()
        with self.assertRaisesRegex(ValueError, "Cannot sort by an empty axis"):
            faces.sort_by(self._empty_axis())


class TestShapeListAddition(unittest.TestCase):
    def setUp(self):
        # Create distinct faces to test with
        self.face1 = Box(1, 1, 1).faces().sort_by(Axis.Z)[0]  # bottom face
        self.face2 = Box(1, 1, 1).faces().sort_by(Axis.Z)[-1]  # top face
        self.face3 = Box(1, 1, 1).faces().sort_by(Axis.X)[0]  # side face

    def test_add_single_shape(self):
        sl = ShapeList([self.face1])
        result = sl + self.face2
        self.assertIsInstance(result, ShapeList)
        self.assertEqual(len(result), 2)
        self.assertIn(self.face1, result)
        self.assertIn(self.face2, result)

    def test_add_shape_list(self):
        sl1 = ShapeList([self.face1])
        sl2 = ShapeList([self.face2, self.face3])
        result = sl1 + sl2
        self.assertIsInstance(result, ShapeList)
        self.assertEqual(len(result), 3)
        self.assertListEqual(result, [self.face1, self.face2, self.face3])

    def test_iadd_single_shape(self):
        sl = ShapeList([self.face1])
        sl_id_before = id(sl)
        sl += self.face2
        self.assertEqual(id(sl), sl_id_before)  # in-place mutation
        self.assertEqual(len(sl), 2)
        self.assertListEqual(sl, [self.face1, self.face2])

    def test_iadd_shape_list(self):
        sl = ShapeList([self.face1])
        sl += ShapeList([self.face2, self.face3])
        self.assertEqual(len(sl), 3)
        self.assertListEqual(sl, [self.face1, self.face2, self.face3])

    def test_add_vector(self):
        vector = Vector(1, 2, 3)
        sl = ShapeList([vector])
        sl += Vector(4, 5, 6)
        self.assertEqual(len(sl), 2)
        self.assertIsInstance(sl[0], Vector)
        self.assertIsInstance(sl[1], Vector)

    def test_add_invalid_type(self):
        sl = ShapeList([self.face1])
        with self.assertRaises(TypeError):
            _ = sl + 123  # type: ignore

        with self.assertRaises(TypeError):
            sl += "not a shape"  # type: ignore

    def test_set_operators_preserve_order(self):
        # & and - keep the order of the left operand and stay reproducible,
        # instead of following the memory-address order of a set (issue #1477).
        edges = Box(10, 20, 30).edges()
        self.assertEqual(len(edges), 12)

        vertical = edges.filter_by(Axis.Z)
        intersection = edges & vertical
        expected_and = [e for e in edges if e in set(vertical)]
        self.assertEqual(len(intersection), len(expected_and))
        self.assertTrue(all(a is b for a, b in zip(intersection, expected_and)))

        removed = ShapeList([edges[1], edges[4], edges[9]])
        difference = edges - removed
        expected_sub = [e for e in edges if e not in set(removed)]
        self.assertEqual(len(difference), len(expected_sub))
        self.assertTrue(all(a is b for a, b in zip(difference, expected_sub)))


class TestSortByDeprecation(unittest.TestCase):
    """SortBy still works but warns, naming the replacement for the shapes sorted"""

    def test_sort_by_still_sorts_and_names_the_property(self):
        edges = Solid.make_box(1, 2, 3).edges()
        with self.assertWarnsRegex(
            DeprecationWarning, r"use Edge\.length instead"
        ) as cm:
            by_length = edges.sort_by(SortBy.LENGTH)
        self.assertEqual(by_length, edges.sort_by(Edge.length))
        self.assertEqual(cm.filename, __file__)

    def test_group_by_names_the_property(self):
        faces = Solid.make_box(1, 1, 2).faces()
        with self.assertWarnsRegex(DeprecationWarning, r"use Face\.area instead"):
            self.assertEqual(len(faces.group_by(SortBy.AREA)[0]), 2)

    def test_the_class_comes_from_the_shapes(self):
        circles = Solid.make_cone(2, 1, 2).edges().filter_by(GeomType.CIRCLE)
        with self.assertWarnsRegex(DeprecationWarning, r"use Edge\.radius instead"):
            circles.sort_by(SortBy.RADIUS)
        with self.assertWarnsRegex(DeprecationWarning, r"use Wire\.length instead"):
            Solid.make_box(1, 2, 3).wires().sort_by(SortBy.LENGTH)
        with self.assertWarnsRegex(DeprecationWarning, r"use Solid\.volume instead"):
            Solid.make_box(1, 2, 3).solids().sort_by(SortBy.VOLUME)

    def test_an_empty_list_falls_back_to_the_usual_class(self):
        with self.assertWarnsRegex(DeprecationWarning, r"use Solid\.volume instead"):
            self.assertEqual(ShapeList().sort_by(SortBy.VOLUME), [])
        with self.assertWarnsRegex(DeprecationWarning, r"use Face\.area instead"):
            self.assertEqual(len(ShapeList().group_by(SortBy.AREA)), 0)

    def test_distance_points_at_the_method_or_the_key(self):
        vertices = Solid.make_box(1, 1, 1).vertices()
        with self.assertWarnsRegex(
            DeprecationWarning, r"sort_by_distance\(\(0, 0, 0\)\)"
        ):
            self.assertEqual(
                vertices.sort_by(SortBy.DISTANCE), vertices.sort_by_distance((0, 0, 0))
            )
        with self.assertWarnsRegex(
            DeprecationWarning, r"Vertex\(0, 0, 0\)\.distance_to"
        ) as cm:
            groups = vertices.group_by(SortBy.DISTANCE)
        self.assertAlmostEqual(Vector(groups[-1][0]), (1, 1, 1), 5)
        self.assertIn("lambda s: s.center().length", str(cm.warning))

    def test_operators_warn_at_the_callers_line(self):
        box = Solid.make_box(1, 2, 3)
        for expression in (
            lambda: box.edges() > SortBy.LENGTH,
            lambda: box.faces() < SortBy.AREA,
            lambda: box.solids() >> SortBy.VOLUME,
            lambda: box.vertices() << SortBy.DISTANCE,
        ):
            with self.subTest(expression=expression):
                with self.assertWarns(DeprecationWarning) as cm:
                    expression()
                self.assertEqual(cm.filename, __file__)


if __name__ == "__main__":
    unittest.main()
