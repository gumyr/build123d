"""
build123d imports

name: test_shape.py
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
import unittest
import math
import copy
from random import uniform
from unittest.mock import PropertyMock, patch

import numpy as np
from nanocct.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from anytree import PreOrderIter
from build123d.build_enums import CenterOf, GeomType, Keep, Transition
from build123d.geometry import (
    Axis,
    Color,
    Location,
    Matrix,
    Plane,
    Pos,
    Rotation,
    Vector,
)
from build123d.objects_part import Box, Cone, Cylinder, Sphere
from build123d.objects_sketch import Circle
from build123d.operations_part import extrude
from build123d.topology import (
    Compound,
    Edge,
    Face,
    Shape,
    ShapeList,
    Shell,
    Solid,
    Vertex,
    Wire,
    DrawingViewOutput,
)
from build123d.topology.composite import Part
from build123d.joints import RigidJoint


class AlwaysEqual:
    def __eq__(self, other):
        return True


class TestShape(unittest.TestCase):
    """Misc Shape tests"""

    def test_mirror(self):
        box_bb = Solid.make_box(1, 1, 1).mirror(Plane.XZ).bounding_box()
        self.assertAlmostEqual(box_bb.min.X, 0, 5)
        self.assertAlmostEqual(box_bb.max.X, 1, 5)
        self.assertAlmostEqual(box_bb.min.Y, -1, 5)
        self.assertAlmostEqual(box_bb.max.Y, 0, 5)

        box_bb = Solid.make_box(1, 1, 1).mirror().bounding_box()
        self.assertAlmostEqual(box_bb.min.Z, -1, 5)
        self.assertAlmostEqual(box_bb.max.Z, 0, 5)

    def test_compute_mass(self):
        self.assertAlmostEqual(Vertex(0, 0, 0).compute_mass(), 0, 5)

    def test_combined_center(self):
        objs = [Solid.make_box(1, 1, 1, Plane((x, 0, 0))) for x in [-2, 1]]
        self.assertAlmostEqual(
            Shape.combined_center(objs, center_of=CenterOf.MASS),
            (0, 0.5, 0.5),
            5,
        )

        objs = [Solid.make_sphere(1, Plane((x, 0, 0))) for x in [-2, 1]]
        self.assertAlmostEqual(
            Shape.combined_center(objs, center_of=CenterOf.BOUNDING_BOX),
            (-0.5, 0, 0),
            5,
        )
        with self.assertRaises(ValueError):
            Shape.combined_center(objs, center_of=CenterOf.GEOMETRY)

    def test_shape_type(self):
        self.assertEqual(Vertex().shape_type, "Vertex")

    def test_scale(self):
        self.assertAlmostEqual(Solid.make_box(1, 1, 1).scale(2).volume, 2**3, 5)

        located_box = Solid.make_box(1, 1, 1).locate(Location((10, 0, 0)))
        scaled_box = located_box.scale(2)
        self.assertAlmostEqual(scaled_box.volume, 2**3, 5)
        self.assertAlmostEqual(scaled_box.center().X, 11, 5)

        non_uniform_box = located_box.scale((2, 3, 4))
        self.assertAlmostEqual(non_uniform_box.volume, 2 * 3 * 4, 5)
        self.assertAlmostEqual(non_uniform_box.center().X, 11, 5)

        origin_scaled_box = located_box.scale(2, about=(0, 0, 0))
        self.assertAlmostEqual(origin_scaled_box.center().X, 21, 5)

    def test_fuse(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((1, 0, 0)))
        combined = box1.fuse(box2, glue=True)
        self.assertTrue(combined.is_valid)
        self.assertAlmostEqual(combined.volume, 2, 5)
        fuzzy = box1.fuse(box2, tol=1e-6)
        self.assertTrue(fuzzy.is_valid)
        self.assertAlmostEqual(fuzzy.volume, 2, 5)

    def test_boolean_zero_cut(self):
        box = Solid.make_box(1, 2, 3)
        zero = Solid()

        result = box.cut(zero)
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

        result = box - zero
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

    def test_boolean_zero_fuse(self):
        box = Solid.make_box(1, 2, 3)
        zero = Solid()

        result = box.fuse(zero)
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

        result = zero.fuse(box)
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

        result = box + zero
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

        result = zero + box
        self.assertTrue(isinstance(result, Solid))
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(result.volume, box.volume, 5)

    def test_faces_intersected_by_axis(self):
        box = Solid.make_box(1, 1, 1, Plane((0, 0, 1)))
        intersected_faces = box.faces_intersected_by_axis(Axis.Z)
        self.assertTrue(box.faces().sort_by(sort_by=Axis.Z)[0] in intersected_faces)
        self.assertTrue(box.faces().sort_by(sort_by=Axis.Z)[-1] in intersected_faces)

    def test_split(self):
        shape = Box(1, 1, 1) - Pos((0, 0, -0.25)) * Box(1, 0.5, 0.5)
        split_shape = shape.split(Plane.XY, keep=Keep.BOTTOM)
        self.assertTrue(isinstance(split_shape, list))
        self.assertEqual(len(split_shape), 2)
        self.assertAlmostEqual(split_shape[0].volume + split_shape[1].volume, 0.25, 5)
        split_shape = shape.split(Plane.XY, keep=Keep.TOP)
        self.assertEqual(len(split_shape.solids()), 1)
        self.assertTrue(isinstance(split_shape, Solid))
        self.assertAlmostEqual(split_shape.volume, 0.5, 5)

        s = Solid.make_cone(1, 0.5, 2, Plane.YZ.offset(10))
        tool = Solid.make_sphere(11).rotate(Axis.Z, 90).face()
        s2 = s.split(tool, keep=Keep.TOP)
        self.assertLess(s2.volume, s.volume)
        self.assertGreater(s2.volume, 0.0)

    def test_split_curved_faces_by_plane(self):
        # Issue #1035: a small piece of a curved face lies on one side of the
        # plane while the middle of its surface lies on the other
        spine = Edge.make_line((0, -2, 0), (0, 2, 0))
        sections = [
            Plane(spine ^ position) * Rotation(0, 0, twist) * Wire.make_rect(size, size)
            for size, twist, position in zip(
                (1, 2, 2, 1), (10, 0, 0, -10), (0, 0.33, 0.66, 1)
            )
        ]
        solid = Solid.loft(sections)
        edge = (
            solid.edges()
            .group_by(Edge.length)[-1]
            .sort_by(Axis.X)[-2:]
            .sort_by(Axis.Z)[-1]
        )
        faces = [f for f in solid.faces() if any(edge == e for e in f.edges())]
        self.assertEqual(len(faces), 2)

        for u_value in (0.0, 0.4):
            plane = Plane(edge ^ u_value)
            for face in faces:
                with self.subTest(u_value=u_value, area=round(face.area, 2)):
                    top, bottom = face.split(plane, keep=Keep.BOTH)
                    self.assertIsInstance(top, Face)
                    self.assertIsInstance(bottom, Face)
                    self.assertAlmostEqual(top.area + bottom.area, face.area, 5)
                    heights = lambda piece: [
                        plane.to_local_coords(Vector(v)).Z for v in piece.vertices()
                    ]
                    self.assertGreater(min(heights(top)), -1e-6)
                    self.assertLess(max(heights(bottom)), 1e-6)

    def test_split_by_non_planar_face(self):
        box = Solid.make_box(1, 1, 1)
        tool = Circle(1).wire()
        tool_shell: Shell = Shell.extrude(tool, Vector(0, 0, 1))
        top, bottom = box.split(tool_shell, keep=Keep.BOTH)

        self.assertFalse(top is None)
        self.assertFalse(bottom is None)
        self.assertGreater(top.volume, bottom.volume)

    def test_split_by_shell(self):
        box = Solid.make_box(5, 5, 1)
        tool = Wire.make_rect(4, 4)
        tool_shell: Shell = Shell.extrude(tool, Vector(0, 0, 1))
        split = box.split(tool_shell, keep=Keep.TOP)
        inner_vol = 2 * 2
        outer_vol = 5 * 5
        self.assertAlmostEqual(split.volume, outer_vol - inner_vol)

    def test_split_keep_all(self):
        shape = Box(1, 1, 1)
        split_shape = shape.split(Plane.XY, keep=Keep.ALL)
        self.assertTrue(isinstance(split_shape, ShapeList))
        self.assertEqual(len(split_shape), 2)

    def test_split_shell(self):
        """A split shell is one connected shell in the kernel, so its faces are
        classified and each side reassembled into a shell, or shells"""
        shell = Box(10, 10, 10).shell()
        top = shell.split(Plane.XY, keep=Keep.TOP)
        self.assertIsInstance(top, Shell)
        self.assertEqual(len(top.faces()), 5)
        self.assertAlmostEqual(top.bounding_box().min.Z, 0, 5)
        top, bottom = shell.split(Plane.XY, keep=Keep.BOTH)
        self.assertEqual(len(bottom.faces()), 5)
        self.assertAlmostEqual(bottom.bounding_box().max.Z, 0, 5)
        self.assertAlmostEqual(top.area + bottom.area, shell.area, 5)
        self.assertEqual(len(shell.split(Plane.XY, keep=Keep.ALL)[0].faces()), 10)

        # by a face: the half-space classification
        top = shell.split(Face.make_rect(20, 20), keep=Keep.TOP)
        self.assertIsInstance(top, Shell)
        self.assertEqual(len(top.faces()), 5)
        self.assertAlmostEqual(top.bounding_box().min.Z, 0, 5)

        # a side in two separate pieces is a list of shells
        box_faces = Box(10, 10, 10).faces()
        u_shell = Shell(box_faces.filter_by(Axis.X) + [box_faces.sort_by(Axis.Z)[0]])
        top = u_shell.split(Plane.XY, keep=Keep.TOP)
        self.assertIsInstance(top, list)
        self.assertEqual([type(piece) for piece in top], [Shell, Shell])
        self.assertTrue(all(len(piece.faces()) == 1 for piece in top))
        bottom = u_shell.split(Plane.XY, keep=Keep.BOTTOM)
        self.assertIsInstance(bottom, Shell)
        self.assertEqual(len(bottom.faces()), 3)

        # the shell's attributes reach the pieces
        shell.label = "box"
        self.assertEqual(shell.split(Plane.XY, keep=Keep.TOP).label, "box")

    def test_split_wire(self):
        """A split wire is one connected wire in the kernel, so its edges are
        classified and each side reassembled into a wire, or wires"""
        # Plane.XZ's normal points to -Y, so its top is the -Y side
        wire = Wire.make_rect(10, 10)
        top = wire.split(Plane.XZ, keep=Keep.TOP)
        self.assertIsInstance(top, Wire)
        self.assertEqual(len(top.edges()), 3)
        self.assertAlmostEqual(top.bounding_box().max.Y, 0, 5)
        top, bottom = wire.split(Plane.XZ, keep=Keep.BOTH)
        self.assertAlmostEqual(top.length + bottom.length, wire.length, 5)

        # the open side of a U gives two separate pieces, a list of wires
        u_wire = Wire.make_polygon([(-5, 5), (-5, -5), (5, -5), (5, 5)], close=False)
        top = u_wire.split(Plane.XZ, keep=Keep.TOP)
        self.assertIsInstance(top, Wire)
        self.assertEqual(len(top.edges()), 3)
        bottom = u_wire.split(Plane.XZ, keep=Keep.BOTTOM)
        self.assertEqual([type(piece) for piece in bottom], [Wire, Wire])

    def test_split_edge_by_shell(self):
        edge = Edge.make_line((-5, 0, 0), (5, 0, 0))
        tool = Wire.make_rect(4, 4)
        tool_shell: Shell = Shell.extrude(tool, Vector(0, 0, 1))
        top = edge.split(tool_shell, keep=Keep.TOP)
        self.assertEqual(len(top), 2)
        self.assertAlmostEqual(top[0].length, 3, 5)

    def test_split_invalid_keep(self):
        with self.assertRaises(ValueError):
            Box(1, 1, 1).split(Plane.XY, keep=Keep.INSIDE)
        with self.assertRaises(ValueError):
            Box(1, 1, 1).split(Plane.XY, keep=Keep.OUTSIDE)

    def test_split_by_several_planes(self):
        pieces = Box(2, 2, 2).split([Plane.XY, Plane.YZ, Plane.XZ], keep=Keep.ALL)
        self.assertEqual(len(pieces), 8)
        for piece in pieces:
            self.assertAlmostEqual(piece.volume, 1, 5)

        # the planes are bounded around the shape, wherever it is
        far_box = Pos(100, 50, 20) * Box(2, 2, 2)
        pieces = far_box.split(
            [Plane.XY.offset(20), Plane.YZ.offset(100)], keep=Keep.ALL
        )
        self.assertEqual(len(pieces), 4)
        self.assertAlmostEqual(sum(p.volume for p in pieces), 8, 5)

    def test_split_by_faces_that_cross(self):
        # Neither face divides the box on its own, and together they seal off
        # the quadrant x > 0, z > 0 only because they are intersected with
        # each other
        box = Box(4, 4, 4)
        horizontal = Pos(X=1) * Face.make_rect(4, 6, Plane.XY)  # z=0, x in [-1, 3]
        vertical = Pos(Z=1) * Face.make_rect(6, 4, Plane.YZ)  # x=0, z in [-1, 3]
        pieces = box.split([horizontal, vertical], keep=Keep.ALL)
        self.assertEqual(len(pieces), 2)
        self.assertAlmostEqual(min(p.volume for p in pieces), 2 * 4 * 2, 5)
        self.assertAlmostEqual(max(p.volume for p in pieces), 64 - 16, 5)

        # an edge is split by several tools too
        edge = Edge.make_line((-2, 0, 0), (2, 0, 0))
        lengths = sorted(
            p.length for p in edge.split([Plane.YZ, Plane.YZ.offset(1)], keep=Keep.ALL)
        )
        self.assertEqual(len(lengths), 3)
        self.assertAlmostEqual(lengths[-1], 2, 5)

    def test_split_by_several_tools_needs_keep_all(self):
        box = Box(1, 1, 1)
        with self.assertRaises(ValueError):
            box.split([Plane.XY, Plane.YZ])
        with self.assertRaises(ValueError):
            box.split([Plane.XY, Plane.YZ], keep=Keep.BOTH)
        with self.assertRaises(ValueError):
            box.split([], keep=Keep.ALL)
        with self.assertRaises(ValueError):
            box.split([Plane.XY, Face()], keep=Keep.ALL)
        # a list holding one tool behaves as that tool
        self.assertAlmostEqual(box.split([Plane.XY], keep=Keep.TOP).volume, 0.5, 5)

    def test_distance(self):
        sphere1 = Solid.make_sphere(1, Plane((-5, 0, 0)))
        sphere2 = Solid.make_sphere(1, Plane((5, 0, 0)))
        self.assertAlmostEqual(sphere1.distance(sphere2), 8, 5)

    def test_distances(self):
        sphere1 = Solid.make_sphere(1, Plane((-5, 0, 0)))
        sphere2 = Solid.make_sphere(1, Plane((5, 0, 0)))
        sphere3 = Solid.make_sphere(1, Plane((-5, 0, 5)))
        distances = [8, 3]
        for i, distance in enumerate(sphere1.distances(sphere2, sphere3)):
            self.assertAlmostEqual(distances[i], distance, 5)

    def test_max_fillet(self):
        test_solids = [Solid.make_box(10, 8, 2), Solid.make_cone(5, 3, 8)]
        max_values = [0.96, 3.84]
        for i, test_object in enumerate(test_solids):
            with self.subTest("solids" + str(i)):
                max = test_object.max_fillet(test_object.edges())
                self.assertAlmostEqual(max, max_values[i], 2)
        with self.assertRaises(RuntimeError):
            test_solids[0].max_fillet(
                test_solids[0].edges(), tolerance=1e-6, max_iterations=1
            )
        with self.assertRaises(ValueError):
            box = Solid.make_box(1, 1, 1)
            box.fillet(0.75, box.edges())
            # invalid_object = box.fillet(0.75, box.edges())
            # invalid_object.max_fillet(invalid_object.edges())

    @patch.object(Shape, "is_valid", new_callable=PropertyMock, return_value=False)
    def test_max_fillet_invalid_shape_raises_error(self, mock_is_valid):
        box = Solid.make_box(1, 1, 1)

        # Assert that ValueError is raised
        with self.assertRaises(ValueError) as max_fillet_context:
            max = box.max_fillet(box.edges())

        # Check the error message
        self.assertEqual(str(max_fillet_context.exception), "Invalid Shape")

        # Verify is_valid was called
        mock_is_valid.assert_called_once()

    def test_locate_bb(self):
        bounding_box = Solid.make_cone(1, 2, 1).bounding_box()
        relocated_bounding_box = Plane.XZ.from_local_coords(bounding_box)
        self.assertAlmostEqual(relocated_bounding_box.min.X, -2, 5)
        self.assertAlmostEqual(relocated_bounding_box.max.X, 2, 5)
        self.assertAlmostEqual(relocated_bounding_box.min.Y, -1, 5)
        self.assertAlmostEqual(relocated_bounding_box.max.Y, 0, 5)
        self.assertAlmostEqual(relocated_bounding_box.min.Z, -2, 5)
        self.assertAlmostEqual(relocated_bounding_box.max.Z, 2, 5)

    def test_located_vertex(self):
        """located() replaces a vertex's location rather than adding to it."""
        moved = Vertex(0, 0, 0).moved(Pos(-2.5, 0, 0))
        self.assertAlmostEqual(moved.located(Pos(1, 0, 0)).X, 1, 5)

        extracted = Compound([moved]).vertices()[0]
        self.assertAlmostEqual(extracted.located(Pos(1, 0, 0)).X, 1, 5)

        box = Solid.make_box(1, 1, 1).moved(Pos(-2.5, 0, 0))
        self.assertAlmostEqual(box.located(Pos(1, 0, 0)).bounding_box().min.X, 1, 5)

    def test_copy_vertex(self):
        """A copy of a vertex keeps its location as well as its position."""
        moved = Vertex(1, 0, 0).moved(Pos(10, 0, 0))

        reference = copy.copy(moved)
        self.assertAlmostEqual(reference.X, 11, 5)
        self.assertEqual(reference, moved)
        self.assertTrue(reference.wrapped.IsPartner(moved.wrapped))

        duplicate = copy.deepcopy(moved)
        self.assertAlmostEqual(duplicate.X, 11, 5)
        self.assertAlmostEqual(duplicate.location.position.X, 10, 5)
        self.assertFalse(duplicate.wrapped.IsPartner(moved.wrapped))
        self.assertAlmostEqual(duplicate.scale(2).X, moved.scale(2).X, 5)

    def test_is_equal(self):
        box = Solid.make_box(1, 1, 1)
        self.assertTrue(box.is_equal(box))

    def test_equal(self):
        box = Solid.make_box(1, 1, 1)
        self.assertEqual(box, box)
        self.assertEqual(box, AlwaysEqual())

    def test_not_equal(self):
        box = Solid.make_box(1, 1, 1)
        diff = Solid.make_box(1, 2, 3)
        self.assertNotEqual(box, diff)
        self.assertNotEqual(box, object())

    def test_tessellate(self):
        box123 = Solid.make_box(1, 2, 3)
        verts, triangles = box123.tessellate(1e-6)
        self.assertEqual(len(verts), 24)
        self.assertEqual(len(triangles), 12)

    def test_tessellate_missing_triangulation(self):
        """Faces without a triangulation are skipped."""
        with patch(
            "build123d.topology.shape_core.BRep_Tool.Triangulation_s",
            return_value=None,
        ):
            self.assertEqual(Solid.make_box(1, 1, 1).tessellate(0.1), ([], []))

    def test_transformed(self):
        """Validate that transformed works the same as changing location"""
        rotation = (uniform(0, 360), uniform(0, 360), uniform(0, 360))
        offset = (uniform(0, 50), uniform(0, 50), uniform(0, 50))
        shape = Solid.make_box(1, 1, 1).transformed(rotation, offset)
        predicted_location = Location(offset) * Rotation(*rotation)
        located_shape = Solid.make_box(1, 1, 1).locate(predicted_location)
        intersect = shape.intersect(located_shape)
        volume = sum(s.volume for s in intersect.solids())
        self.assertAlmostEqual(volume, 1, 5)

    def test_position_and_orientation(self):
        box = Solid.make_box(1, 1, 1).locate(Location((1, 2, 3), (10, 20, 30)))
        self.assertAlmostEqual(box.position, (1, 2, 3), 5)
        self.assertAlmostEqual(box.orientation, (10, 20, 30), 5)

    def test_distance_to_with_closest_points(self):
        s0 = Solid.make_sphere(1).locate(Location((0, 2.1, 0)))
        s1 = Solid.make_sphere(1)
        distance, pnt0, pnt1 = s0.distance_to_with_closest_points(s1)
        self.assertAlmostEqual(distance, 0.1, 5)
        self.assertAlmostEqual(pnt0, (0, 1.1, 0), 5)
        self.assertAlmostEqual(pnt1, (0, 1, 0), 5)

    def test_closest_points(self):
        c0 = Edge.make_circle(1).locate(Location((0, 2.1, 0)))
        c1 = Edge.make_circle(1)
        closest = c0.closest_points(c1)
        self.assertAlmostEqual(closest[0], c0.position_at(0.75), 5)
        self.assertAlmostEqual(closest[1], c1.position_at(0.25), 5)

    def test_distance_to(self):
        c0 = Edge.make_circle(1).locate(Location((0, 2.1, 0)))
        c1 = Edge.make_circle(1)
        distance = c0.distance_to(c1)
        self.assertAlmostEqual(distance, 0.1, 5)

    def test_intersection(self):
        box = Solid.make_box(1, 1, 1)
        intersections = (
            box.intersect(Axis((0.5, 0.5, 4), (0, 0, -1))).vertices().sort_by(Axis.Z)
        )
        self.assertAlmostEqual(Vector(intersections[0]), (0.5, 0.5, 0), 5)
        self.assertAlmostEqual(Vector(intersections[1]), (0.5, 0.5, 1), 5)

    def test_boolean_zero_intersection(self):
        box = Solid.make_box(1, 2, 3)
        zero = Solid()

        self.assertEqual(box.intersect(zero), [])
        self.assertEqual(zero.intersect(box), [])

    def test_boolean_zero_cut_multi_args(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((2, 0, 0)))
        zero = Solid()

        result = box1._bool_op((box1, box2), (zero,), BRepAlgoAPI_Cut())
        self.assertTrue(isinstance(result, Part))
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.solids()), 2)
        self.assertAlmostEqual(result.volume, box1.volume + box2.volume, 5)

    def test_boolean_zero_fuse_multi_args(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((2, 0, 0)))
        zero = Solid()

        result = box1._bool_op((box1, box2), (zero,), BRepAlgoAPI_Fuse())
        self.assertTrue(isinstance(result, Part))
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.solids()), 2)
        self.assertAlmostEqual(result.volume, box1.volume + box2.volume, 5)

    def test_boolean_zero_fuse_multi_tools(self):
        box1 = Solid.make_box(1, 1, 1)
        box2 = Solid.make_box(1, 1, 1, Plane((2, 0, 0)))
        zero = Solid()

        result = box1._bool_op((zero,), (box1, box2), BRepAlgoAPI_Fuse())
        self.assertTrue(isinstance(result, Part))
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.solids()), 2)
        self.assertAlmostEqual(result.volume, box1.volume + box2.volume, 5)

    def test_clean_error(self):
        """Note that this test is here to alert build123d to changes in bad OCCT clean behavior
        with spheres or hemispheres. The extra edge in a sphere seems to be the cause of this.
        """
        sphere = Solid.make_sphere(1)
        divider = Solid.make_box(0.1, 3, 3, Plane(origin=(-0.05, -1.5, -1.5)))
        positive_half, negative_half = (s.clean() for s in sphere.cut(divider).solids())
        self.assertGreater(abs(positive_half.volume - negative_half.volume), 0, 1)

    def test_clean_empty(self):
        obj = Solid()
        self.assertIs(obj, obj.clean())

    # def test_relocate(self):
    #     box = Solid.make_box(10, 10, 10).move(Location((20, -5, -5)))
    #     cylinder = Solid.make_cylinder(2, 50).move(Location((0, 0, 0), (0, 90, 0)))

    #     box_with_hole = box.cut(cylinder)
    #     box_with_hole.relocate(box.location)

    #     self.assertEqual(box.location, box_with_hole.location)

    #     bbox1 = box.bounding_box()
    #     bbox2 = box_with_hole.bounding_box()
    #     self.assertAlmostEqual(bbox1.min, bbox2.min, 5)
    #     self.assertAlmostEqual(bbox1.max, bbox2.max, 5)

    def test_view(self):
        # Basic test
        box = Solid.make_box(10, 10, 10)
        visible, hidden = box.drawing_view((-20, 20, 20))
        self.assertEqual(len(visible), 9)
        self.assertEqual(len(hidden), 3)

        # Contour edges
        cyl = Solid.make_cylinder(2, 10)
        visible, hidden = cyl.drawing_view((-20, 20, 20))
        # The kernel splits the circles at the silhouette, the pieces are merged
        self.assertEqual(len(visible), 4)
        self.assertEqual(len(hidden), 1)

        # Hidden contour edges
        hole = box - cyl
        visible, hidden = hole.drawing_view((-20, 20, 20))
        self.assertEqual(len(visible), 12)
        self.assertEqual(len(hidden), 5)

        # Outline edges
        sphere = Solid.make_sphere(5)
        visible, hidden = sphere.drawing_view((-20, 20, 20))
        self.assertEqual(len(visible), 1)
        self.assertEqual(len(hidden), 0)

    def test_view_output_by_name_and_by_position(self):
        box = Solid.make_box(10, 10, 10)
        output = box.drawing_view((-20, 20, 20))
        self.assertIsInstance(output, DrawingViewOutput)
        visible, hidden = output
        self.assertEqual(len(output.visible), 9)
        self.assertEqual(len(output.hidden), 3)
        self.assertEqual(output.visible, visible)
        self.assertEqual(output.hidden, hidden)

    def test_project_to_viewport_is_deprecated(self):
        box = Solid.make_box(10, 10, 10)
        for shape in (box, box.shell(), box.edges()[0], Compound([box])):
            with self.subTest(shape=type(shape).__name__):
                with self.assertWarns(DeprecationWarning):
                    old = shape.project_to_viewport(
                        viewport_origin=(-20, 20, 20), viewport_up=(0, 0, 1)
                    )
                new = shape.drawing_view((-20, 20, 20))
                self.assertEqual(len(old.visible), len(new.visible))
                self.assertEqual(len(old.hidden), len(new.hidden))

    def test_vertex(self):
        v = Edge.make_circle(1).vertex()
        self.assertTrue(isinstance(v, Vertex))
        with self.assertRaisesRegex(ValueError, "Expected exactly one vertex"):
            Wire.make_rect(1, 1).vertex()

    def test_edge(self):
        e = Edge.make_circle(1).edge()
        self.assertTrue(isinstance(e, Edge))
        with self.assertRaisesRegex(ValueError, "Expected exactly one edge"):
            Wire.make_rect(1, 1).edge()

    def test_wire(self):
        w = Wire.make_circle(1).wire()
        self.assertTrue(isinstance(w, Wire))
        with self.assertRaisesRegex(ValueError, "Expected exactly one wire"):
            Solid.make_box(1, 1, 1).wire()

    def test_compound(self):
        c = Compound.make_text("hello", 10)
        self.assertTrue(isinstance(c, Compound))
        c2 = Compound.make_text("world", 10)
        with self.assertRaisesRegex(ValueError, "Expected exactly one compound"):
            Compound(children=[c, c2]).compound()

    def test_face(self):
        f = Face.make_rect(1, 1)
        self.assertTrue(isinstance(f, Face))
        with self.assertRaisesRegex(ValueError, "Expected exactly one face"):
            Solid.make_box(1, 1, 1).face()

    def test_shell(self):
        s = Solid.make_sphere(1).shell()
        self.assertTrue(isinstance(s, Shell))
        with self.assertRaisesRegex(ValueError, "Expected exactly one shell"):
            extrude(Compound.make_text("two", 10), amount=5).shell()

    def test_solid(self):
        s = Solid.make_sphere(1).solid()
        self.assertTrue(isinstance(s, Solid))
        with self.assertRaisesRegex(ValueError, "Expected exactly one solid"):
            Compound(Solid.make_sphere(1).split(Plane.XY, keep=Keep.BOTH)).solid()

    def test_manifold(self):
        self.assertTrue(Solid.make_box(1, 1, 1).is_manifold)
        self.assertTrue(Solid.make_box(1, 1, 1).shell().is_manifold)
        self.assertFalse(
            Solid.make_box(1, 1, 1)
            .shell()
            .cut(Solid.make_box(0.5, 0.5, 0.5))
            .is_manifold
        )
        self.assertTrue(
            Compound(
                children=[Solid.make_box(1, 1, 1), Solid.make_cylinder(1, 1)]
            ).is_manifold
        )

    def test_manifold_degenerate_edges(self):
        # The poles of a sphere and the apex of a cone are edges of one face
        box = Solid.make_box(4, 4, 4)
        self.assertTrue(Solid.make_sphere(1).is_manifold)
        self.assertTrue(Solid.make_cone(2, 0, 3).is_manifold)
        self.assertTrue(box.fillet(0.5, box.edges()).is_manifold)
        self.assertAlmostEqual(
            Solid.make_sphere(1).shell().volume, Solid.make_sphere(1).volume, 5
        )

    def test_manifold_inconsistent_orientation(self):
        # Issue #855: a sweep that folds over itself has two faces on every
        # edge, but they are not consistently oriented
        path = Wire.make_polygon([(0, 20), (20, 20), (20, 0)], close=False)
        start = Plane(origin=(0, 20, 0), z_dir=(1, 0, 0))
        with self.assertWarnsRegex(UserWarning, "invalid solid"):
            folded = Solid.sweep(
                start * Face.make_rect(40, 40), path, transition=Transition.ROUND
            )
        self.assertFalse(folded.is_valid)
        self.assertFalse(folded.is_manifold)
        unfolded = Solid.sweep(
            start * Face.make_rect(30, 30), path, transition=Transition.ROUND
        )
        self.assertTrue(unfolded.is_valid)
        self.assertTrue(unfolded.is_manifold)

    def test_inherit_color(self):
        # Create some objects and assign colors to them
        b = Box(1, 1, 1).locate(Pos(2, 2, 0))
        b.color = Color("blue")  # Blue
        c = Cylinder(1, 1).locate(Pos(-2, 2, 0))
        c.color = "red"
        a = Compound(children=[b, c])
        a.color = Color(0, 1, 0)
        # Check that assigned colors stay and inheritance works
        np.testing.assert_allclose(tuple(a.color), (0, 1, 0, 1), 1e-5)
        np.testing.assert_allclose(tuple(b.color), (0, 0, 1, 1), 1e-5)
        np.testing.assert_allclose(tuple(c.color), (1, 0, 0, 1), 1e-5)

    def test_ocp_section(self):
        # Vertex
        verts, edges = Vertex(1, 2, 0)._ocp_section(Vertex(1, 2, 0))
        self.assertEqual(len(verts), 1)
        self.assertEqual(len(edges), 0)
        self.assertAlmostEqual(Vector(verts[0]), (1, 2, 0), 5)

        verts, edges = Vertex(1, 2, 0)._ocp_section(Edge.make_line((0, 0), (2, 4)))
        self.assertEqual(len(verts), 1)
        self.assertEqual(len(edges), 0)
        self.assertAlmostEqual(Vector(verts[0]), (1, 2, 0), 5)

        verts, edges = Vertex(1, 2, 0)._ocp_section(Face.make_rect(5, 5))
        self.assertAlmostEqual(Vector(verts[0]), (1, 2, 0), 5)
        self.assertListEqual(edges, [])

        verts, edges = Vertex(1, 2, 0)._ocp_section(Face(Plane.XY))
        self.assertAlmostEqual(Vector(verts[0]), (1, 2, 0), 5)
        self.assertListEqual(edges, [])

        cylinder = Face.extrude(Edge.make_circle(5, Plane.XY.offset(-10)), (0, 0, 20))
        cylinder2 = Face.extrude(Edge.make_circle(5, Plane.YZ.offset(-10)), (20, 0, 0))
        pln = Plane.XY

        v_edge = Edge.make_line((-5, 0, -20), (-5, 0, 20))
        vertices1, edges1 = cylinder._ocp_section(v_edge)
        vertices1 = ShapeList(vertices1).sort_by(Axis.Z)
        self.assertEqual(len(vertices1), 2)

        self.assertAlmostEqual(Vector(vertices1[0]), (-5, 0, -10), 5)
        self.assertAlmostEqual(Vector(vertices1[1]), (-5, 0, 10), 5)
        self.assertEqual(len(edges1), 1)
        self.assertAlmostEqual(edges1[0].length, 20, 5)

        vertices2, edges2 = cylinder._ocp_section(Face(pln))
        self.assertEqual(len(vertices2), 1)
        self.assertEqual(len(edges2), 1)
        self.assertAlmostEqual(Vector(vertices2[0]), (5, 0, 0), 5)
        self.assertEqual(edges2[0].geom_type, GeomType.CIRCLE)
        self.assertAlmostEqual(edges2[0].radius, 5, 5)

        vertices4, edges4 = cylinder2._ocp_section(cylinder)
        self.assertGreaterEqual(len(vertices4), 0)
        self.assertGreaterEqual(len(edges4), 2)
        self.assertTrue(all(e.geom_type == GeomType.ELLIPSE for e in edges4))

        cylinder3 = Cylinder(5, 20).solid()
        cylinder4 = Rotation(0, 90, 0) * cylinder3

        vertices5, edges5 = cylinder3._ocp_section(cylinder4)
        self.assertGreaterEqual(len(vertices5), 0)
        self.assertGreaterEqual(len(edges5), 2)
        self.assertTrue(all(e.geom_type == GeomType.ELLIPSE for e in edges5))

    def test_copy_attributes_to(self):
        box = Box(1, 1, 1)
        box2 = Box(10, 10, 10)
        box.label = "box"
        box.color = Color("Red")
        box.children = [Box(1, 1, 1), Box(2, 2, 2)]
        box.topo_parent = box2

        blank = Compound()
        box.copy_attributes_to(blank)
        self.assertEqual(blank.label, "box")
        self.assertTrue(all(c1 == c2 for c1, c2 in zip(blank.color, Color("Red"))))
        self.assertTrue(all(c1 == c2 for c1, c2 in zip(blank.children, box.children)))
        self.assertEqual(blank.topo_parent, box2)

        RigidJoint("box_joint", to_part=box, joint_location=Location())

        blank_with_joints = Box(2, 2, 2)
        box.copy_attributes_to(blank_with_joints)

        self.assertIsNot(blank_with_joints.joints, box.joints)
        self.assertIn("box_joint", blank_with_joints.joints)
        self.assertIn("box_joint", box.joints)
        self.assertIsNot(blank_with_joints.joints["box_joint"], box.joints["box_joint"])

        self.assertIs(box.joints["box_joint"].parent, box)
        self.assertIs(blank_with_joints.joints["box_joint"].parent, blank_with_joints)

    def test_empty_shape(self):
        empty = Solid()
        box = Solid.make_box(1, 1, 1)
        with self.assertRaises(ValueError):
            empty.location
        with self.assertRaises(ValueError):
            empty.position
        with self.assertRaises(ValueError):
            empty.orientation
        self.assertFalse(empty.is_manifold)
        with self.assertRaises(ValueError):
            empty.geom_type
        self.assertIs(empty, empty.fix())
        self.assertEqual(hash(empty), hash(Solid()))
        self.assertFalse(empty.is_same(Solid()))
        self.assertFalse(empty.is_equal(Solid()))
        self.assertTrue(empty.is_valid)
        empty_bbox = empty.bounding_box()
        self.assertEqual(tuple(empty_bbox.size), (0, 0, 0))
        self.assertIs(empty, empty.mirror(Plane.XY))
        self.assertAlmostEqual(empty.compute_mass(), 0, 5)
        self.assertAlmostEqual(empty.compute_volume(), 0, 5)
        self.assertEqual(empty.entities("Face"), [])
        self.assertEqual(empty.area, 0)
        self.assertIs(empty, empty.rotate(Axis.Z, 90))
        translate_matrix = [
            [1.0, 0.0, 0.0, 1.0],
            [0.0, 1.0, 0.0, 2.0],
            [0.0, 0.0, 1.0, 3.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
        self.assertIs(empty, empty.transform_shape(Matrix(translate_matrix)))
        self.assertIs(empty, empty.transform_geometry(Matrix(translate_matrix)))
        # nothing is nothing wherever it is put
        self.assertIs(empty, empty.locate(Location((1, 2, 3))))
        self.assertTrue(empty.located(Location((1, 2, 3))).is_empty)
        self.assertIs(empty, empty.move(Location((1, 2, 3))))
        self.assertTrue(empty.moved(Location((1, 2, 3))).is_empty)
        # with self.assertRaises(ValueError):
        #     empty.relocate(Location())
        # with self.assertRaises(ValueError):
        #     box.relocate(empty_loc)
        with self.assertRaises(ValueError):
            empty.distance_to(Vector(1, 1, 1))
        with self.assertRaises(ValueError):
            empty.distance_to_with_closest_points(Vector(1, 1, 1))
        with self.assertRaises(ValueError):
            empty.distance_to(Vector(1, 1, 1))
        self.assertEqual(empty._ocp_section(Vertex(1, 1, 1)), ([], []))
        self.assertEqual(empty.faces_intersected_by_axis(Axis.Z), ShapeList())
        with self.assertRaises(ValueError):
            empty.distance(Vertex(1, 1, 1))
        with self.assertRaises(ValueError):
            list(empty.distances(Vertex(0, 0, 0), Vertex(1, 1, 1)))
        with self.assertRaises(ValueError):
            list(box.distances(empty, Vertex(1, 1, 1)))
        with self.assertRaises(ValueError):
            empty.mesh(0.001)
        with self.assertRaises(ValueError):
            empty.tessellate(0.001)
        with self.assertRaises(ValueError):
            empty.to_splines()
        empty_wire = Wire()
        with self.assertRaises(ValueError):
            box.vertices().group_by(empty_wire)
        with self.assertRaises(ValueError):
            box.vertices().sort_by(empty_wire)

    def test_empty_selectors(self):
        self.assertEqual(Vertex(1, 1, 1).edges(), ShapeList())
        self.assertEqual(Vertex(1, 1, 1).wires(), ShapeList())
        self.assertEqual(Vertex(1, 1, 1).faces(), ShapeList())
        self.assertEqual(Vertex(1, 1, 1).shells(), ShapeList())
        self.assertEqual(Vertex(1, 1, 1).solids(), ShapeList())
        self.assertEqual(Vertex(1, 1, 1).compounds(), ShapeList())
        with self.assertRaisesRegex(ValueError, "Expected exactly one edge"):
            Vertex(1, 1, 1).edge()
        with self.assertRaisesRegex(ValueError, "Expected exactly one wire"):
            Vertex(1, 1, 1).wire()
        with self.assertRaisesRegex(ValueError, "Expected exactly one face"):
            Vertex(1, 1, 1).face()
        with self.assertRaisesRegex(ValueError, "Expected exactly one shell"):
            Vertex(1, 1, 1).shell()
        with self.assertRaisesRegex(ValueError, "Expected exactly one solid"):
            Vertex(1, 1, 1).solid()
        with self.assertRaisesRegex(ValueError, "Expected exactly one compound"):
            Vertex(1, 1, 1).compound()

    def test_rotate(self):
        line = Edge.make_line((0, 0), (1, 0))
        rotated_line = line.rotate(Axis((1, 0, 0), (0, 0, 1)), 45)
        root_2o2 = math.sqrt(2) / 2
        self.assertAlmostEqual(rotated_line @ 0, (1 - root_2o2, -root_2o2))
        self.assertAlmostEqual(rotated_line @ 1, (1, 0))
        self.assertTrue(line.wrapped.IsPartner(rotated_line.wrapped))

        rotated_line = line.rotate(Axis((1, 0, 0), (0, 0, 1)), 45, transform=True)
        self.assertAlmostEqual(rotated_line @ 0, (1 - root_2o2, -root_2o2))
        self.assertAlmostEqual(rotated_line @ 1, (1, 0))
        self.assertFalse(line.wrapped.IsPartner(rotated_line.wrapped))

        rotated_empty = Edge().rotate(Axis((1, 0, 0), (0, 0, 1)), 45)
        self.assertTrue(rotated_empty.is_empty)

    def test_translate(self):
        line = Edge.make_line((0, 0), (1, 0))
        translated_line = line.translate((0, 1, 0))
        self.assertAlmostEqual(translated_line @ 0, (0, 1, 0))
        self.assertAlmostEqual(translated_line @ 1, (1, 1, 0))
        self.assertTrue(line.wrapped.IsPartner(translated_line.wrapped))

        translated_line = line.translate((0, 1, 0), transform=True)
        self.assertAlmostEqual(translated_line @ 0, (0, 1, 0))
        self.assertAlmostEqual(translated_line @ 1, (1, 1, 0))
        self.assertFalse(line.wrapped.IsPartner(translated_line.wrapped))

        translated_empty = Edge().translate((0, 1, 0))
        self.assertTrue(translated_empty.is_empty)

    def test_rmul_iterable_non_location(self):
        line = Edge.make_line((0, 0), (1, 0))
        with self.assertRaisesRegex(
            TypeError, r"Edge cannot be multiplied by float, str"
        ):
            x = (Pos(), "abc", 1.2) * line

    def test_rmul_non_iterable_non_location(self):
        line = Edge.make_line((0, 0), (1, 0))
        with self.assertRaisesRegex(TypeError, r"Edge cannot be multiplied by int"):
            x = 3 * line


class TestGlobalLocation(unittest.TestCase):
    def test_global_location_hierarchy(self):
        # Create a hierarchy: root → child → grandchild
        root = Box(1, 1, 1)
        root.location = Location((10, 0, 0))

        child = Box(1, 1, 1)
        child.location = Location((0, 20, 0))
        child.parent = root

        grandchild = Box(1, 1, 1)
        grandchild.location = Location((0, 0, 30))
        grandchild.parent = child

        # Compute expected global location manually
        expected_location = root.location * child.location * grandchild.location

        self.assertAlmostEqual(
            grandchild.global_location.position, expected_location.position
        )
        self.assertAlmostEqual(
            grandchild.global_location.orientation, expected_location.orientation
        )

    def test_global_location_in_assembly(self):
        cone = Cone(2, 1, 3)
        cone.label = "Cone"
        box = Box(1, 2, 3)
        box.label = "Box"
        sphere = Sphere(1)
        sphere.label = "Sphere"

        assembly1 = Compound(label="Assembly1", children=[cone])
        assembly1.move(Location((3, 3, 3), (90, 0, 0)))
        assembly2 = Compound(label="Assembly2", children=[assembly1, box])
        assembly2.move(Location((2, 4, 6), (0, 0, 90)))
        assembly3 = Compound(label="Assembly3", children=[assembly2, sphere])
        assembly3.move(Location((3, 6, 9)))
        deep_shape: Shape = next(
            iter(PreOrderIter(assembly3, filter_=lambda n: n.label in ("Cone")))
        )
        # print(deep_shape.path)
        self.assertAlmostEqual(
            deep_shape.global_location.position, (2, 13, 18), places=6
        )
        self.assertAlmostEqual(
            deep_shape.global_location.orientation, (0, 90, 90), places=6
        )


class TestShapeCast(unittest.TestCase):
    """Shape.cast is driven by the constructor registry each module fills"""

    def setUp(self):
        self.box = Box(1, 1, 1)

    def test_every_topology_type_round_trips(self):
        samples = {
            Vertex: self.box.vertices()[0],
            Edge: self.box.edges()[0],
            Face: self.box.faces()[0],
            Shell: self.box.shells()[0],
            Solid: self.box.solids()[0],
            Compound: self.box,
        }
        for expected, shape in samples.items():
            with self.subTest(expected=expected.__name__):
                self.assertIsInstance(Shape.cast(shape.wrapped), expected)

    def test_cast_is_the_same_from_any_class(self):
        """The registry is shared, so a 2D class can cast a solid - the old
        per-module lookup tables raised KeyError beyond their own dimension"""
        solid = self.box.solids()[0].wrapped
        for caller in (Vertex, Edge, Face, Shell, Solid, Compound, Shape):
            with self.subTest(caller=caller.__name__):
                self.assertIsInstance(caller.cast(solid), Solid)

    def test_unregistered_type_is_reported(self):
        from nanocct.TopoDS import TopoDS_Shape

        registered = dict(Shape.shape_constructors)
        try:
            Shape.shape_constructors.clear()
            with self.assertRaisesRegex(ValueError, "Unable to cast"):
                Shape.cast(self.box.wrapped)
        finally:
            Shape.shape_constructors.update(registered)

    def test_registry_covers_every_wrapped_type(self):
        import nanocct.TopAbs as ta

        expected = {
            ta.TopAbs_VERTEX,
            ta.TopAbs_EDGE,
            ta.TopAbs_WIRE,
            ta.TopAbs_FACE,
            ta.TopAbs_SHELL,
            ta.TopAbs_SOLID,
            ta.TopAbs_COMPOUND,
            ta.TopAbs_COMPSOLID,
        }
        self.assertEqual(set(Shape.shape_constructors), expected)


class TestTransformShape(unittest.TestCase):
    """transform_shape is the type-preserving counterpart to
    transform_geometry, which its docstring points users at."""

    def test_rigid_transform_keeps_type_and_size(self):
        box = Solid.make_box(1, 2, 3)
        matrix = Matrix()
        matrix.rotate(Axis.Z, 90)
        rotated = box.transform_shape(matrix)

        self.assertIsInstance(rotated, Solid)
        self.assertAlmostEqual(rotated.volume, box.volume, 6)
        self.assertAlmostEqual(rotated.bounding_box().size.X, 2, 6)
        self.assertAlmostEqual(rotated.bounding_box().size.Y, 1, 6)

    def test_original_is_left_alone(self):
        box = Solid.make_box(1, 2, 3)
        matrix = Matrix()
        matrix.rotate(Axis.Z, 90)
        rotated = box.transform_shape(matrix)

        self.assertIsNot(rotated, box)
        self.assertAlmostEqual(box.bounding_box().size.X, 1, 6)


class TestShapeAlgebraEdges(unittest.TestCase):
    def test_add_none_returns_self(self):
        # Compound overrides __add__, so exercise the Shape implementation
        # with a shape that does not: a bare Solid.
        solid = Solid.make_box(1, 1, 1)
        self.assertIs(solid + None, solid)

    def test_intersect_with_no_arguments(self):
        self.assertEqual(Box(1, 1, 1).intersect(), [])

    def test_intersect_yielding_disjoint_pieces(self):
        """A bar crossing two separated blocks intersects in two solids, which
        come back as a single composite rather than a list."""
        bar = Box(20, 1, 1)
        blocks = Pos(-6, 0, 0) * Box(2, 2, 2) + Pos(6, 0, 0) * Box(2, 2, 2)
        result = bar & blocks
        self.assertEqual(len(result.solids()), 2)
        self.assertAlmostEqual(result.volume, 4, 5)


class TestMakeComposite(unittest.TestCase):
    def test_unregistered_factory(self):
        with patch.object(Shape, "composite_factories", {}):
            with self.assertRaisesRegex(RuntimeError, "factory is not registered"):
                Shape.make_composite([Solid.make_box(1, 1, 1)])


class TestAsShape(unittest.TestCase):
    """Geometry objects convert through the registry each module fills"""

    def test_geometry_types_convert(self):
        expected = {
            Vector(1, 2, 3): Vertex,
            Location((1, 2, 3)): Vertex,
            Axis.X: Edge,
            Plane.XY: Face,
        }
        for geometry, shape_type in expected.items():
            with self.subTest(geometry=type(geometry).__name__):
                self.assertIsInstance(Shape.as_shape(geometry), shape_type)

    def test_location_subclasses_convert_like_location(self):
        """Pos and Rotation derive from Location, so an exact-type lookup
        would miss them"""
        for geometry in (Pos(1, 2, 3), Rotation(0, 0, 45)):
            with self.subTest(geometry=type(geometry).__name__):
                vertex = Shape.as_shape(geometry)
                self.assertIsInstance(vertex, Vertex)
        self.assertEqual(tuple(Shape.as_shape(Pos(1, 2, 3)).center()), (1, 2, 3))

    def test_shapes_pass_through_unchanged(self):
        edge = Edge.make_line((0, 0, 0), (1, 0, 0))
        self.assertIs(Shape.as_shape(edge), edge)

    def test_registry_covers_the_geometry_types(self):
        self.assertEqual(
            set(Shape.geometry_constructors), {Vector, Location, Axis, Plane}
        )


if __name__ == "__main__":
    unittest.main()
