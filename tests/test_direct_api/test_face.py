"""
build123d imports

name: test_face.py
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

import math
import platform
import random
import unittest
from unittest.mock import MagicMock, PropertyMock, patch

from nanocct.BRep import BRep_Tool
from nanocct.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from nanocct.gp import gp_Ax3, gp_Dir, gp_Pnt
from nanocct.Geom import Geom_RectangularTrimmedSurface
from nanocct.Geom import (
    Geom_CylindricalSurface,
    Geom_OffsetSurface,
    Geom_ToroidalSurface,
)
from nanocct.StdFail import StdFail_NotDone

from build123d.build_common import GridLocations, Locations, PolarLocations
from build123d.build_enums import (
    Align,
    CenterOf,
    ContinuityLevel,
    Convexity,
    GeomType,
    Keep,
    Mode,
    SweepFrame,
    Unit,
)
from build123d.build_line import BuildLine
from build123d.build_part import BuildPart
from build123d.build_sketch import BuildSketch
from build123d.exporters3d import export_stl
from build123d.geometry import Axis, Location, Plane, Pos, Rot, Rotation, Vector
from build123d.importers import import_stl
from build123d.objects_curve import JernArc, Line, Polyline, Spline, ThreePointArc
from build123d.objects_part import Box, Cone, Cylinder, Sphere, Torus
from build123d.objects_sketch import (
    Circle,
    Ellipse,
    Polygon,
    Rectangle,
    RegularPolygon,
    Text,
    Triangle,
)
from build123d.operations_generic import fillet, offset
from build123d.operations_part import extrude
from build123d.operations_sketch import make_face
from build123d.topology import (
    Compound,
    Edge,
    Face,
    Shell,
    Sketch,
    Solid,
    Vertex,
    Wire,
    sort_wires_by_build_order,
)


class TestFace(unittest.TestCase):
    def test_make_surface_from_curves(self):
        bottom_edge = Edge.make_circle(radius=1, end_angle=90)
        top_edge = Edge.make_circle(radius=1, plane=Plane((0, 0, 1)), end_angle=90)
        curved = Face.make_surface_from_curves(bottom_edge, top_edge)
        self.assertTrue(curved.is_valid)
        self.assertAlmostEqual(curved.area, math.pi / 2, 5)
        self.assertAlmostEqual(
            curved.normal_at(), (math.sqrt(2) / 2, math.sqrt(2) / 2, 0), 5
        )

        bottom_wire = Wire.make_circle(1)
        top_wire = Wire.make_circle(1, Plane((0, 0, 1)))
        curved = Face.make_surface_from_curves(bottom_wire, top_wire)
        self.assertTrue(curved.is_valid)
        self.assertAlmostEqual(curved.area, 2 * math.pi, 5)

    def test_center(self):
        test_face = Face(Wire.make_polygon([(0, 0), (1, 0), (1, 1), (0, 0)]))
        self.assertAlmostEqual(test_face.center(CenterOf.MASS), (2 / 3, 1 / 3, 0), 1)
        self.assertAlmostEqual(
            test_face.center(CenterOf.BOUNDING_BOX),
            (0.5, 0.5, 0),
            5,
        )

    def test_face_volume(self):
        rect = Face.make_rect(1, 1)
        self.assertAlmostEqual(rect.volume, 0, 5)

    def test_project_through_two_faces_gives_a_face_per_surface(self):
        source = Face.make_rect(1, 1, Plane.XY.offset(1))
        target = Compound(
            children=[
                Face.make_rect(3, 3),
                Face.make_rect(3, 3, Plane.XY.offset(-1)),
            ]
        )

        projected = source.project_to_shape(target, (0, 0, -1))

        self.assertEqual(len(projected), 2)
        self.assertTrue(all(isinstance(face, Face) for face in projected))
        self.assertAlmostEqual(projected[0].center().Z, 0, 5)
        self.assertAlmostEqual(projected[1].center().Z, -1, 5)

    def test_split_by_perimeter(self):
        def area_of(shape_or_shapes):
            return (
                sum(shape.area for shape in shape_or_shapes)
                if isinstance(shape_or_shapes, list)
                else shape_or_shapes.area
            )

        def face_count(shape_or_shapes):
            return (
                sum(len(shape.faces()) for shape in shape_or_shapes)
                if isinstance(shape_or_shapes, list)
                else len(shape_or_shapes.faces())
            )

        # Test 0 - extract a spherical cap from a Face
        sphere = Solid.make_sphere(10).rotate(Axis.Z, 90)
        target0 = sphere.faces()[0]
        circle = Plane.YZ.offset(15) * Circle(5).face()
        circle_projected = circle.project_to_shape(sphere, (-1, 0, 0))[0]
        circle_outerwire = circle_projected.edge()
        inside0, outside0 = target0.split_by_perimeter(circle_outerwire, Keep.BOTH)
        self.assertLess(inside0.area, outside0.area)

        # Test 1 - extract ring of a sphere from a Face
        ring = Pos(Z=15) * (Circle(5) - Circle(3)).face()
        ring_projected = ring.project_to_shape(sphere, (0, 0, -1))[0]
        ring_outerwire = ring_projected.outer_wire()
        inside1, outside1 = target0.split_by_perimeter(ring_outerwire, Keep.BOTH)
        self.assertLess(area_of(inside1), area_of(outside1))
        self.assertEqual(face_count(outside1), 2)

        # Test 2 - extract multiple faces from a Shell
        target2 = Box(1, 10, 10).shell()
        square = Face.make_rect(3, 3, Plane((12, 0, 0), z_dir=(1, 0, 0)))
        square_projected = square.project_to_shape(target2, (-1, 0, 0))[0]
        outside2 = target2.split_by_perimeter(
            square_projected.outer_wire(), Keep.OUTSIDE
        )
        self.assertTrue(isinstance(outside2, Shell))
        inside2 = target2.split_by_perimeter(square_projected.outer_wire(), Keep.INSIDE)
        self.assertTrue(isinstance(inside2, Face))

        # Test 3 - split a spherical face with a single edge crossing the seam
        sphere = Solid.make_sphere(10)
        target3 = sphere.face()
        circle = Plane.YZ.offset(15) * Circle(5).face()
        projected_wire = Wire(
            circle.project_to_shape(sphere, (-1, 0, 0))[0].edges().group_by(Axis.X)[0]
        )
        perimeter = Edge.make_circle(
            projected_wire.edges()[0].radius,
            Plane(projected_wire.edges()[0].arc_center, z_dir=(1, 0, 0)),
        )

        self.assertLess(target3.seams[0].distance_to(perimeter), 1e-5)
        inside3, outside3 = target3.split_by_perimeter(perimeter, Keep.BOTH)
        self.assertIsNotNone(inside3)
        self.assertIsNotNone(outside3)
        self.assertLess(inside3.area, outside3.area)
        self.assertAlmostEqual(inside3.area + outside3.area, target3.area, 3)

        # Test 4 - invalid inputs
        with self.assertRaises(ValueError):
            _, _ = target2.split_by_perimeter(Edge.make_line((0, 0), (1, 0)), Keep.BOTH)

        with self.assertRaises(ValueError):
            _, _ = target2.split_by_perimeter(Edge.make_circle(1), Keep.TOP)

    def test_split_by_perimeter_standalone_spherical_face_without_seam_crossing(self):
        sphere = Solid.make_sphere(10).rotate(Axis.Z, 90)
        spherical_face = sphere.faces()[0]
        circle = Plane.YZ.offset(15) * Circle(5).face()
        perimeter = circle.project_to_shape(sphere, (-1, 0, 0))[0].edge()

        self.assertGreater(spherical_face.seams[0].distance_to(perimeter), 1)
        inside, outside = spherical_face.split_by_perimeter(perimeter, Keep.BOTH)

        self.assertIsNotNone(inside)
        self.assertIsNotNone(outside)
        self.assertLess(inside.area, outside.area)
        self.assertAlmostEqual(inside.area + outside.area, spherical_face.area, 5)

    def test_chamfer_2d(self):
        test_face = Face.make_rect(10, 10)
        test_face = test_face.chamfer_2d(
            distance=1, distance2=2, vertices=test_face.vertices()
        )
        self.assertAlmostEqual(test_face.area, 100 - 4 * 0.5 * 1 * 2)

    def test_chamfer_2d_reference(self):
        test_face = Face.make_rect(10, 10)
        edge = test_face.edges().sort_by(Axis.Y)[0]
        vertex = edge.vertices().sort_by(Axis.X)[0]
        test_face = test_face.chamfer_2d(
            distance=1, distance2=2, vertices=[vertex], edge=edge
        )
        self.assertAlmostEqual(test_face.area, 100 - 0.5 * 1 * 2)
        self.assertAlmostEqual(test_face.edges().sort_by(Axis.Y)[0].length, 9)
        self.assertAlmostEqual(test_face.edges().sort_by(Axis.X)[0].length, 8)

    def test_chamfer_2d_reference_inverted(self):
        test_face = Face.make_rect(10, 10)
        edge = test_face.edges().sort_by(Axis.Y)[0]
        vertex = edge.vertices().sort_by(Axis.X)[0]
        test_face = test_face.chamfer_2d(
            distance=2, distance2=1, vertices=[vertex], edge=edge
        )
        self.assertAlmostEqual(test_face.area, 100 - 0.5 * 1 * 2)
        self.assertAlmostEqual(test_face.edges().sort_by(Axis.Y)[0].length, 8)
        self.assertAlmostEqual(test_face.edges().sort_by(Axis.X)[0].length, 9)

    def test_chamfer_2d_error_checking(self):
        with self.assertRaises(ValueError):
            test_face = Face.make_rect(10, 10)
            edge = test_face.edges().sort_by(Axis.Y)[0]
            vertex = edge.vertices().sort_by(Axis.X)[0]
            other_edge = test_face.edges().sort_by(Axis.Y)[-1]
            test_face = test_face.chamfer_2d(
                distance=1, distance2=2, vertices=[vertex], edge=other_edge
            )

    def test_chamfer_2d_with_hole(self):
        hole_face = Face.make_rect(20, 20) - Face.make_rect(5, 5)
        corner = hole_face.vertices().group_by(Axis.Y)[-1].sort_by(Axis.X)[0]
        chamfered = hole_face.chamfer_2d(2, 2, [corner])
        self.assertTrue(chamfered.is_valid)
        self.assertEqual(len(chamfered.inner_wires()), 1)
        self.assertAlmostEqual(chamfered.area, 375 - 2, 5)

    def test_chamfer_2d_hole_vertices(self):
        hole_face = Face.make_rect(20, 20) - Face.make_rect(5, 5)
        hole_vertices = hole_face.inner_wires()[0].vertices()
        chamfered = hole_face.chamfer_2d(1, 1, hole_vertices)
        self.assertTrue(chamfered.is_valid)
        self.assertEqual(len(chamfered.inner_wires()), 1)
        self.assertAlmostEqual(chamfered.area, 375 + 4 * 0.5, 5)

    def test_chamfer_2d_no_vertices(self):
        face = Face.make_rect(20, 20)
        self.assertIs(face.chamfer_2d(2, 2, []), face)

    def test_chamfer_2d_reversed_face_keeps_normal(self):
        hole_face = -(Face.make_rect(20, 20) - Face.make_rect(5, 5))
        corner = hole_face.vertices().group_by(Axis.Y)[-1].sort_by(Axis.X)[0]
        chamfered = hole_face.chamfer_2d(2, 2, [corner])
        self.assertAlmostEqual(chamfered.normal_at(), hole_face.normal_at(), 5)
        self.assertAlmostEqual(chamfered.area, 375 - 2, 5)

    def test_fillet_2d_mixed_profile_case(self):
        sketch = Sketch() + Rectangle(10, 20) + Ellipse(20, 5)
        vertex = sketch.vertices().group_by(Axis.X)[0].sort_by(Axis.Y)[0]

        filleted = sketch.faces()[0].fillet_2d(1.0, [vertex])

        self.assertTrue(filleted.is_valid)
        self.assertGreater(filleted.area, 0)
        self.assertGreaterEqual(len(filleted.edges().filter_by(GeomType.CIRCLE)), 1)

    def test_fillet_2d_mixed_profile_regression(self):
        sketch = Sketch() + Rectangle(10, 20) + Ellipse(20, 5)
        vertex = sketch.vertices().group_by(Axis.X)[1].sort_by(Axis.Y)[1]

        filleted = sketch.faces()[0].fillet_2d(1.0, [vertex])

        self.assertTrue(filleted.is_valid)
        self.assertGreater(filleted.area, 0)
        self.assertGreaterEqual(len(filleted.edges().filter_by(GeomType.CIRCLE)), 1)

    def test_fillet_2d_holes_regression(self):
        with BuildSketch() as sketch_builder:
            Ellipse(x_radius=74 / 2, y_radius=54 / 2)
            with GridLocations(49, 32, 2, 2):
                Circle(12 / 2, mode=Mode.SUBTRACT)
            vertex = sketch_builder.vertices().sort_by_distance((30, 20))[0]
        original = sketch_builder.face()

        filleted = original.fillet_2d(2.0, [vertex])

        self.assertTrue(filleted.is_valid)
        self.assertGreater(filleted.area, 0)
        self.assertLess(filleted.area, original.area)

    def test_fillet_geom2dgcc_circ2d2tanrad_algorithm(self):
        r = Rectangle(6, 6) - Pos(1, 1) * Circle(2) - Pos(3, 3) * Rectangle(4, 4)
        filleted = r.face().fillet_2d(0.2, r.vertices())
        self.assertEqual(len(filleted.edges().filter_by(GeomType.CIRCLE)), 6)

    def test_plane_as_face(self):
        test_face = Face(Plane.XY)
        self.assertAlmostEqual(test_face.normal_at(), (0, 0, 1), 5)

    def test_length_width(self):
        test_face = Face.make_rect(8, 10, Plane.XZ)
        self.assertAlmostEqual(test_face.length, 8, 5)
        self.assertAlmostEqual(test_face.width, 10, 5)

    def test_length_width_of_a_cylinder(self):
        """Along the axis and around it - the two extents measured on the
        surface, so their product is the area just as it is for a plane."""
        face = Solid.make_cylinder(1, 4).faces().filter_by(GeomType.CYLINDER)[0]
        self.assertAlmostEqual(face.length, 4, 6)
        self.assertAlmostEqual(face.width, 2 * math.pi, 6)
        self.assertAlmostEqual(face.length * face.width, face.area, 6)

    def test_length_width_do_not_depend_on_orientation(self):
        """Measured in the face's own parameters rather than by a bounding box
        in space, which only agrees while the axis lies along a global one."""
        upright = Solid.make_cylinder(1, 4).faces().filter_by(GeomType.CYLINDER)[0]
        tilted = (
            (Rotation(0, 22, 30) * Solid.make_cylinder(1, 4))
            .faces()
            .filter_by(GeomType.CYLINDER)[0]
        )
        self.assertAlmostEqual(tilted.length, upright.length, 6)
        self.assertAlmostEqual(tilted.width, upright.width, 6)

    def test_length_follows_a_curved_trim(self):
        """The parametric domain's own bounds are padded where the boundary
        curves, so the extent comes from the boundary itself."""
        cut = Solid.make_cylinder(1, 4).split(
            Plane((0, 0, 2), z_dir=(0.3, 0, 1)), keep=Keep.BOTTOM
        )
        face = cut.faces().filter_by(GeomType.CYLINDER)[0]
        self.assertAlmostEqual(face.length, 2.3, 5)

    def test_length_is_none_for_other_surfaces(self):
        sphere = Solid.make_sphere(5).faces()[0]
        self.assertIsNone(sphere.length)
        self.assertIsNone(sphere.width)

    def test_geometry(self):
        box = Solid.make_box(1, 1, 2)
        self.assertEqual(box.faces().sort_by(Axis.Z).last.geometry, "SQUARE")
        self.assertEqual(box.faces().sort_by(Axis.Y).last.geometry, "RECTANGLE")
        with BuildPart() as test:
            with BuildSketch():
                RegularPolygon(1, 3)
            extrude(amount=1)
        self.assertEqual(test.faces().sort_by(Axis.Z).last.geometry, "POLYGON")

    def test_uv_face(self):
        dome = Sphere(1, rotation=(90, 0, 0))
        domed_box = Box(1, 1, 1, align=(Align.CENTER, Align.CENTER, Align.MIN)) & dome
        domed_box -= Cylinder(0.1, 1, align=Align.NONE)
        spherical_face = domed_box.faces().filter_by(GeomType.SPHERE)[0]

        uv_face = spherical_face.uv_face

        self.assertTrue(uv_face.is_valid)
        self.assertTrue(uv_face.is_planar)
        self.assertEqual(uv_face.geom_type, GeomType.PLANE)
        self.assertEqual(len(uv_face.edges()), len(spherical_face.edges()))
        self.assertEqual(
            len(uv_face.outer_wire().edges()),
            len(spherical_face.outer_wire().edges()),
        )
        self.assertEqual(len(uv_face.inner_wires()), len(spherical_face.inner_wires()))
        self.assertEqual(len(uv_face.inner_wires()), 1)
        self.assertEqual(len(uv_face.inner_wires()[0].edges()), 1)
        self.assertEqual(len(uv_face.edges().filter_by(GeomType.BSPLINE)), 3)
        self.assertGreater(uv_face.area, 0)

        mapped_uv_face, edge_map = spherical_face.uv_face_with_map
        self.assertTrue(mapped_uv_face.is_valid)
        self.assertEqual(len(edge_map), len(spherical_face.edges()))
        for source_key, (source_edge, mapped_edge) in edge_map.items():
            self.assertEqual(source_key, hash(source_edge.wrapped))
            self.assertTrue(
                any(mapped_edge.is_same(edge) for edge in mapped_uv_face.edges())
            )

    def test_is_planar(self):
        self.assertTrue(Face.make_rect(1, 1).is_planar)
        self.assertFalse(
            Solid.make_cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0].is_planar
        )
        # Some of these faces have geom_type BSPLINE but are planar
        mount = Solid.loft(
            [
                Rectangle((1 + 16 + 4), 20, align=(Align.MIN, Align.CENTER)).wire(),
                Pos(1, 0, 4)
                * Rectangle(16, 20, align=(Align.MIN, Align.CENTER)).wire(),
            ],
        )
        self.assertTrue(all(f.is_planar for f in mount.faces()))

    def test_negate(self):
        square = Face.make_rect(1, 1)
        self.assertAlmostEqual(square.normal_at(), (0, 0, 1), 5)
        flipped_square = -square
        self.assertAlmostEqual(flipped_square.normal_at(), (0, 0, -1), 5)

        # Ensure the topo_parent is cleared when a face is negated
        # (otherwise the original Rectangle would be the topo_parent)
        flipped = -Rectangle(34, 10).face()
        left_edge = flipped.edges().sort_by(Axis.X)[0]
        parent_face = left_edge.topo_parent
        self.assertAlmostEqual(flipped.normal_at(), parent_face.normal_at(), 5)

    def test_offset(self):
        bbox = Face.make_rect(2, 2, Plane.XY).offset(5).bounding_box()
        self.assertAlmostEqual(bbox.min, (-1, -1, 5), 5)
        self.assertAlmostEqual(bbox.max, (1, 1, 5), 5)

    def test_make_from_wires(self):
        outer = Wire.make_circle(10)
        inners = [
            Wire.make_circle(1).locate(Location((-2, 2, 0))),
            Wire.make_circle(1).locate(Location((2, 2, 0))),
        ]
        happy = Face(outer, inners)
        self.assertAlmostEqual(happy.area, math.pi * (10**2 - 2), 5)

        outer = Wire(Edge.make_circle(10, end_angle=180))
        with self.assertRaises(ValueError):
            Face(outer, inners)
        with self.assertRaises(ValueError):
            Face(Wire.make_circle(10, Plane.XZ), inners)

        outer = Wire.make_circle(10)
        inners = [
            Wire.make_circle(1).locate(Location((-2, 2, 0))),
            Wire(Edge.make_circle(1, end_angle=180)).locate(Location((2, 2, 0))),
        ]
        with self.assertRaises(ValueError):
            Face(outer, inners)

    def test_sew_faces(self):
        patches = [
            Face.make_rect(1, 1, Plane((x, y, z)))
            for x in range(2)
            for y in range(2)
            for z in range(3)
        ]
        random.shuffle(patches)
        sheets = Face.sew_faces(patches)
        self.assertEqual(len(sheets), 3)
        self.assertEqual(len(sheets[0]), 4)
        self.assertTrue(isinstance(sheets[0][0], Face))

    def test_surface_from_array_of_points(self):
        pnts = [
            [
                Vector(x, y, math.cos(math.pi * x / 10) + math.sin(math.pi * y / 10))
                for x in range(11)
            ]
            for y in range(11)
        ]
        surface = Face.make_surface_from_array_of_points(pnts)
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (0, 0, -1), 3)
        self.assertAlmostEqual(bbox.max, (10, 10, 2), 2)

    def test_bezier_surface(self):
        points = [
            [
                (x, y, 2 if x == 0 and y == 0 else 1 if x == 0 or y == 0 else 0)
                for x in range(-1, 2)
            ]
            for y in range(-1, 2)
        ]
        surface = Face.make_bezier_surface(points)
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (-1, -1, 0), 3)
        self.assertAlmostEqual(bbox.max, (+1, +1, +1), 1)
        self.assertLess(bbox.max.Z, 1.0)

        weights = [
            [2 if x == 0 or y == 0 else 1 for x in range(-1, 2)] for y in range(-1, 2)
        ]
        surface = Face.make_bezier_surface(points, weights)
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (-1, -1, 0), 3)
        self.assertGreater(bbox.max.Z, 1.0)

        too_many_points = [
            [
                (x, y, 2 if x == 0 and y == 0 else 1 if x == 0 or y == 0 else 0)
                for x in range(-1, 27)
            ]
            for y in range(-1, 27)
        ]

        with self.assertRaises(ValueError):
            Face.make_bezier_surface([[(0, 0)]])
        with self.assertRaises(ValueError):
            Face.make_bezier_surface(points, [[1, 1], [1, 1]])
        with self.assertRaises(ValueError):
            Face.make_bezier_surface(too_many_points)

    def test_thicken(self):
        pnts = [
            [
                Vector(x, y, math.cos(math.pi * x / 10) + math.sin(math.pi * y / 10))
                for x in range(11)
            ]
            for y in range(11)
        ]
        surface = Face.make_surface_from_array_of_points(pnts)
        solid = Solid.thicken(surface, 1)
        self.assertAlmostEqual(solid.volume, 101.59, 2)

        square = Face.make_rect(10, 10)
        bbox = Solid.thicken(square, 1, normal_override=(0, 0, -1)).bounding_box()
        self.assertAlmostEqual(bbox.min, (-5, -5, -1), 5)
        self.assertAlmostEqual(bbox.max, (5, 5, 0), 5)

    def test_face_on_surface(self):
        # a band of a cylinder between two circles: the seam comes from the fix
        wall = Solid.make_cylinder(2, 10).faces().filter_by(GeomType.CYLINDER)[0]
        top = Wire([Edge.make_circle(2, Plane.XY.offset(7))])
        bottom = Wire([Edge.make_circle(2, Plane.XY.offset(3))])
        band = Face(top, [bottom], surface=wall)
        self.assertTrue(band.is_valid)
        self.assertEqual(band.geom_type, GeomType.CYLINDER)
        self.assertAlmostEqual(band.area, 2 * math.pi * 2 * 4, 5)

        # a frustum of a cone, on a cone face of a different extent
        cone = Solid.make_cone(4, 0, 4).faces().filter_by(GeomType.CONE)[0]
        outer = Wire([Edge.make_circle(3, Plane.XY.offset(1))])
        inner = Wire([Edge.make_circle(1, Plane.XY.offset(3))])
        frustum = Face(outer, [inner], surface=cone)
        self.assertTrue(frustum.is_valid)
        self.assertEqual(frustum.geom_type, GeomType.CONE)
        self.assertAlmostEqual(frustum.area, math.pi * (3 + 1) * math.hypot(2, 2), 5)

        # a planar surface gives the planar face
        square = Rectangle(4, 4).face().outer_wire()
        on_plane = Face(square, surface=Face.make_rect(1, 1))
        self.assertAlmostEqual(on_plane.area, Face(square).area, 5)

        # the surface's placement is applied
        shift = Pos(10, 0, 0)
        shifted = Face(
            top.moved(shift), [bottom.moved(shift)], surface=wall.moved(shift)
        )
        self.assertAlmostEqual(shifted.bounding_box().center().X, 10, 5)
        self.assertAlmostEqual(shifted.area, band.area, 5)

        with self.assertRaises(ValueError):
            Face(top, [bottom], surface=Face())
        with self.assertRaises(ValueError):
            Face(Wire([Edge.make_line((0, 0, 7), (2, 0, 7))]), surface=wall)
        with self.assertRaises(RuntimeError):
            Face(Wire([Edge.make_circle(3, Plane.XY.offset(7))]), surface=wall)

    def test_make_holes(self):
        radius = 10
        circumference = 2 * math.pi * radius
        hex_diagonal = 4 * (circumference / 10) / 3
        cylinder = Solid.make_cylinder(radius, hex_diagonal * 5)
        cylinder_wall: Face = cylinder.faces().filter_by(GeomType.PLANE, reverse=True)[
            0
        ]
        with BuildSketch(Plane.XZ.offset(radius)) as hex:
            with Locations((0, hex_diagonal)):
                RegularPolygon(
                    hex_diagonal * 0.4, 6, align=(Align.CENTER, Align.CENTER)
                )
        hex_wire_vertical: Wire = hex.sketch.faces()[0].outer_wire()

        projected_wire: Wire = hex_wire_vertical.project_to_shape(
            target_object=cylinder, center=(0, 0, hex_wire_vertical.center().Z)
        )[0]
        projected_wires = [
            projected_wire.rotate(Axis.Z, -90 + i * 360 / 10).translate(
                (0, 0, (j + (i % 2) / 2) * hex_diagonal)
            )
            for i in range(5)
            for j in range(4 - i % 2)
        ]
        cylinder_walls_with_holes = cylinder_wall.make_holes(projected_wires)
        self.assertTrue(cylinder_walls_with_holes.is_valid)
        self.assertLess(cylinder_walls_with_holes.area, cylinder_wall.area)

    def test_is_inside(self):
        square = Face.make_rect(10, 10)
        self.assertTrue(square.is_inside((1, 1)))
        self.assertFalse(square.is_inside((20, 1)))
        # by normalized surface parameters, the boundary included
        ring = Face.make_rect(10, 10) - Face.make_rect(4, 4)
        self.assertTrue(ring.is_inside(0.1, 0.5))
        self.assertFalse(ring.is_inside(0.5, 0.5))
        self.assertTrue(ring.is_inside(0.3, 0.5))  # on the hole's edge
        self.assertTrue(ring.is_inside(u=0.1, v=0.5, tolerance=1e-3))
        with self.assertRaises(ValueError):
            ring.is_inside(u=0.1)

    def test_interior_point(self):
        square = Face.make_rect(10, 10)
        self.assertAlmostEqual(square.interior_point(), (0, 0, 0), 5)
        # the centre of a ring is in its hole
        ring = Face.make_rect(10, 10) - Face.make_rect(4, 4)
        self.assertFalse(ring.is_inside(ring.center()))
        self.assertTrue(ring.is_inside(ring.interior_point()))
        # and of a crescent off to its concave side
        crescent = Circle(10).face() - Pos(5, 0) * Circle(8).face()
        self.assertTrue(crescent.is_inside(crescent.interior_point()))
        # a curved face whose parameter range is cut away at its centre
        top = (Box(10, 10, 10) - Cylinder(2, 20)).faces().sort_by(Axis.Z)[-1]
        self.assertTrue(top.is_inside(top.interior_point()))
        side = Cylinder(5, 10).faces().filter_by(GeomType.CYLINDER)[0]
        self.assertTrue(side.is_inside(side.interior_point()))
        sliver = Face.make_rect(10, 0.001)
        self.assertTrue(sliver.is_inside(sliver.interior_point()))

    def test_import_stl(self):
        torus = Solid.make_torus(10, 1)
        # exporter = Mesher()
        # exporter.add_shape(torus)
        # exporter.write("test_torus.stl")
        export_stl(torus, self.tmp_path / "test_torus.stl")
        imported_torus = import_stl(self.tmp_path / "test_torus.stl")
        # The torus from stl is tessellated therefore the areas will only be close
        self.assertAlmostEqual(imported_torus.area, torus.area, 0)

    def test_is_coplanar(self):
        square = Face.make_rect(1, 1, plane=Plane.XZ)
        self.assertTrue(square.is_coplanar(Plane.XZ))
        self.assertTrue((-square).is_coplanar(Plane.XZ))
        self.assertFalse(square.is_coplanar(Plane.XY))
        surface: Face = Solid.make_sphere(1).faces()[0]
        self.assertFalse(surface.is_coplanar(Plane.XY))

    def test_center_location(self):
        square = Face.make_rect(1, 1, plane=Plane.XZ)
        cl = square.center_location
        self.assertAlmostEqual(cl.position, (0, 0, 0), 5)
        self.assertAlmostEqual(Plane(cl).z_dir, Plane.XZ.z_dir, 5)

    def test_position_at(self):
        square = Face.make_rect(2, 2, plane=Plane.XZ.offset(1))
        p = square.position_at(0.25, 0.75)
        self.assertAlmostEqual(p, (-0.5, -1.0, 0.5), 5)

    def test_param_at_point(self):
        # normalized parameters invert position_at, on a moved face too
        cylinder = Cylinder(5, 10).faces().filter_by(GeomType.CYLINDER)[0]
        torus = Torus(10, 2).face()
        patch = Pos(1, 2, 3) * Rot(30, 40, 50) * Face.make_rect(4, 2)
        for face in (cylinder, torus, patch, Pos(1, 2, 3) * Rot(X=25) * torus):
            for u, v in [(0.1, 0.2), (0.5, 0.5), (0.9, 0.7)]:
                with self.subTest(face=face.geom_type.name, u=u, v=v):
                    uv = face.param_at_point(face.position_at(u, v))
                    self.assertAlmostEqual(uv[0], u, 6)
                    self.assertAlmostEqual(uv[1], v, 6)

        # the kernel's own parameters: angle about the axis, distance along it
        u, v = cylinder.param_at_point(cylinder.position_at(0.25, 0.5), False)
        self.assertAlmostEqual(u, math.pi / 2, 6)
        self.assertAlmostEqual(v, 5, 6)

        # a face across both seams of a torus: periodic parameters land in
        # the face's own range, in u and in v
        across = Face(
            BRepBuilderAPI_MakeFace(
                Geom_ToroidalSurface(gp_Ax3(), 10, 2),
                -math.pi / 2,
                math.pi / 2,
                -math.pi / 3,
                math.pi / 3,
                1e-6,
            ).Face()
        )
        for u, v in [(0.1, 0.1), (0.9, 0.9), (0.1, 0.9)]:
            uv = across.param_at_point(across.position_at(u, v))
            self.assertAlmostEqual(uv[0], u, 6)
            self.assertAlmostEqual(uv[1], v, 6)

        # on the surface but beyond the face's boundary
        u, _ = patch.param_at_point(patch.position_at(1.5, 0.5))
        self.assertAlmostEqual(u, 1.5, 6)

        with self.assertRaisesRegex(ValueError, "from the face's surface"):
            cylinder.param_at_point((0, 0, 5))
        with self.assertRaisesRegex(ValueError, "empty face"):
            Face().param_at_point((0, 0, 0))

    def test_derivative_at(self):
        # normalized derivatives are those of position_at, by central differences
        cylinder = Cylinder(5, 10).faces().filter_by(GeomType.CYLINDER)[0]
        torus = Pos(1, 2, 3) * Rot(X=25) * Torus(10, 2).face()
        h = 1e-4
        for face in (cylinder, torus):
            at = lambda du, dv: face.position_at(0.3 + du, 0.6 + dv)
            expected = {
                (1, 0): (at(h, 0) - at(-h, 0)) / (2 * h),
                (0, 1): (at(0, h) - at(0, -h)) / (2 * h),
                (2, 0): (at(h, 0) - at(0, 0) * 2 + at(-h, 0)) / h**2,
                (0, 2): (at(0, h) - at(0, 0) * 2 + at(0, -h)) / h**2,
                (1, 1): (at(h, h) - at(h, -h) - at(-h, h) + at(-h, -h)) / (4 * h**2),
            }
            for order, value in expected.items():
                with self.subTest(face=face.geom_type.name, order=order):
                    self.assertAlmostEqual(
                        face.derivative_at(0.3, 0.6, *order), value, 3
                    )

        # the kernel's own: a radius per radian about the axis, 1 along it
        u, v = cylinder.param_at_point(cylinder.position_at(0.25, 0.5), False)
        self.assertAlmostEqual(
            cylinder.derivative_at(u, v, 1, 0, normalize=False), (-5, 0, 0), 6
        )
        self.assertAlmostEqual(
            cylinder.derivative_at(u, v, 0, 1, normalize=False), (0, 0, 1), 6
        )

        with self.assertRaisesRegex(ValueError, "orders"):
            cylinder.derivative_at(0.5, 0.5, 0, 0)
        with self.assertRaisesRegex(ValueError, "orders"):
            cylinder.derivative_at(0.5, 0.5, -1, 2)
        with self.assertRaisesRegex(ValueError, "empty face"):
            Face().derivative_at(0.5, 0.5, 1, 0)

    def test_location_at(self):
        bottom = Box(1, 2, 3, align=Align.MIN).faces().filter_by(Axis.Z)[0]
        loc = bottom.location_at(0.5, 0.5)
        self.assertAlmostEqual(loc.position, (0.5, 1, 0), 5)
        self.assertAlmostEqual(loc.orientation, (-180, 0, -180), 5)

        front = Box(1, 2, 3, align=Align.MIN).faces().filter_by(Axis.X)[0]
        loc = front.location_at(0.5, 0.5, x_dir=(0, 0, 1))
        self.assertAlmostEqual(loc.position, (0.0, 1.0, 1.5), 5)
        self.assertAlmostEqual(loc.orientation, (0, -90, 0), 5)

    def test_make_gordon_surface(self):
        def create_test_curves(
            num_profiles: int = 3,
            num_guides: int = 4,
            u_range: float = 1.0,
            v_range: float = 1.0,
        ):
            profiles: list[Edge] = []
            guides: list[Edge] = []

            intersection_points = [
                [(0.0, 0.0, 0.0) for _ in range(num_guides)]
                for _ in range(num_profiles)
            ]

            for i in range(num_profiles):
                for j in range(num_guides):
                    u = i * u_range / (num_profiles - 1)
                    v = j * v_range / (num_guides - 1)
                    z = 0.2 * math.sin(u * math.pi) * math.cos(v * math.pi)
                    intersection_points[i][j] = (u, v, z)

            for i in range(num_profiles):
                points = [intersection_points[i][j] for j in range(num_guides)]
                profiles.append(Spline(points))

            for j in range(num_guides):
                points = [intersection_points[i][j] for i in range(num_profiles)]
                guides.append(Spline(points))

            return profiles, guides

        profiles, guides = create_test_curves()

        tolerance = 3e-4
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)

        self.assertIsInstance(
            gordon_surface, Face, "The returned object should be a Face."
        )

        def point_at_uv_against_expected(u: float, v: float, expected_point: Vector):
            point_at_uv = gordon_surface.position_at(u, v)
            self.assertAlmostEqual(
                point_at_uv.X,
                expected_point.X,
                delta=tolerance,
                msg=f"X coordinate mismatch at ({u},{v})",
            )
            self.assertAlmostEqual(
                point_at_uv.Y,
                expected_point.Y,
                delta=tolerance,
                msg=f"Y coordinate mismatch at ({u},{v})",
            )
            self.assertAlmostEqual(
                point_at_uv.Z,
                expected_point.Z,
                delta=tolerance,
                msg=f"Z coordinate mismatch at ({u},{v})",
            )

        point_at_uv_against_expected(
            u=0.0, v=0.0, expected_point=guides[0].position_at(0.0)
        )
        point_at_uv_against_expected(
            u=1.0, v=0.0, expected_point=profiles[0].position_at(1.0)
        )
        point_at_uv_against_expected(
            u=0.0, v=1.0, expected_point=guides[0].position_at(1.0)
        )
        point_at_uv_against_expected(
            u=1.0, v=1.0, expected_point=profiles[-1].position_at(1.0)
        )

        temp_curve = profiles[0]
        profiles[0] = Edge()
        with self.assertRaises(ValueError):
            gordon_surface = Face.make_gordon_surface(
                profiles, guides, tolerance=tolerance
            )

        profiles[0] = temp_curve
        guides[0] = Edge()
        with self.assertRaises(ValueError):
            gordon_surface = Face.make_gordon_surface(
                profiles, guides, tolerance=tolerance
            )

    def test_make_gordon_surface_input_types(self):
        tolerance = 3e-4

        def point_at_uv_against_expected(u: float, v: float, expected_point: Vector):
            point_at_uv = gordon_surface.position_at(u, v)
            self.assertAlmostEqual(
                point_at_uv.X,
                expected_point.X,
                delta=tolerance,
                msg=f"X coordinate mismatch at ({u},{v})",
            )
            self.assertAlmostEqual(
                point_at_uv.Y,
                expected_point.Y,
                delta=tolerance,
                msg=f"Y coordinate mismatch at ({u},{v})",
            )
            self.assertAlmostEqual(
                point_at_uv.Z,
                expected_point.Z,
                delta=tolerance,
                msg=f"Z coordinate mismatch at ({u},{v})",
            )

        points = [
            Vector(0, 0, 0),
            Vector(10, 0, 0),
            Vector(12, 20, 1),
            Vector(4, 22, -1),
        ]

        profiles = [Line(points[0], points[1]), Line(points[3], points[2])]
        guides = [Line(points[0], points[3]), Line(points[1], points[2])]
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)
        point_at_uv_against_expected(
            u=0.5,
            v=0.5,
            expected_point=(points[0] + points[1] + points[2] + points[3]) / 4,
        )

        profiles = [
            ThreePointArc(
                points[0], (points[0] + points[1]) / 2 + Vector(0, 0, 2), points[1]
            ),
            ThreePointArc(
                points[3], (points[3] + points[2]) / 2 + Vector(0, 0, 3), points[2]
            ),
        ]
        guides = [
            Line(profiles[0] @ 0, profiles[1] @ 0),
            Line(profiles[0] @ 1, profiles[1] @ 1),
        ]
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)
        point_at_uv_against_expected(u=0.0, v=0.5, expected_point=guides[0] @ 0.5)
        point_at_uv_against_expected(u=1.0, v=0.5, expected_point=guides[1] @ 0.5)

        profiles = [
            Edge.make_bezier(
                points[0],
                points[0] + Vector(1, 0, 1),
                points[1] - Vector(1, 0, 1),
                points[1],
            ),
            Edge.make_bezier(
                points[3],
                points[3] + Vector(1, 0, 1),
                points[2] - Vector(1, 0, 1),
                points[2],
            ),
        ]
        guides = [
            Line(profiles[0] @ 0, profiles[1] @ 0),
            Line(profiles[0] @ 1, profiles[1] @ 1),
        ]
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)
        point_at_uv_against_expected(u=0.0, v=0.5, expected_point=guides[0] @ 0.5)
        point_at_uv_against_expected(u=1.0, v=0.5, expected_point=guides[1] @ 0.5)

        profiles = [
            Edge.make_ellipse(10, 6),
            Edge.make_ellipse(8, 7).translate((1, 2, 10)),
        ]
        guides = [
            Line(profiles[0] @ 0, profiles[1] @ 0),
            Line(profiles[0] @ 0.5, profiles[1] @ 0.5),
        ]
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)
        point_at_uv_against_expected(u=0.0, v=0.5, expected_point=guides[0] @ 0.5)
        point_at_uv_against_expected(u=1.0, v=0.5, expected_point=guides[0] @ 0.5)

        profiles = [
            points[0],
            ThreePointArc(
                points[1], (points[1] + points[3]) / 2 + Vector(0, 0, 2), points[3]
            ),
            points[2],
        ]
        guides = [
            Spline(
                points[0],
                profiles[1] @ 0,
                points[2],
            ),
            Spline(
                points[0],
                profiles[1] @ 1,
                points[2],
            ),
        ]
        gordon_surface = Face.make_gordon_surface(profiles, guides, tolerance=tolerance)
        point_at_uv_against_expected(u=0.0, v=1.0, expected_point=guides[0] @ 1)
        point_at_uv_against_expected(u=1.0, v=1.0, expected_point=guides[1] @ 1)
        point_at_uv_against_expected(u=1.0, v=0.0, expected_point=points[0])

        profiles = [
            Line(points[0], points[1]),
            (points[0] + points[2]) / 2,
            Line(points[3], points[2]),
        ]
        guides = [
            Spline(
                profiles[0] @ 0,
                profiles[1],
                profiles[2] @ 0,
            ),
            Spline(
                profiles[0] @ 1,
                profiles[1],
                profiles[2] @ 1,
            ),
        ]
        with self.assertRaises(ValueError):
            gordon_surface = Face.make_gordon_surface(
                profiles, guides, tolerance=tolerance
            )

    def test_make_surface(self):
        corners = [Vector(x, y) for x in [-50.5, 50.5] for y in [-24.5, 24.5]]
        net_exterior = Wire(
            [
                Edge.make_line(corners[3], corners[1]),
                Edge.make_line(corners[1], corners[0]),
                Edge.make_line(corners[0], corners[2]),
                Edge.make_three_point_arc(
                    corners[2],
                    (corners[2] + corners[3]) / 2 - Vector(0, 0, 3),
                    corners[3],
                ),
            ]
        )
        surface = Face.make_surface(
            net_exterior,
            surface_points=[Vector(0, 0, -5)],
        )
        hole_flat = Wire.make_circle(10)
        hole = hole_flat.project_to_shape(surface, (0, 0, -1))[0]
        surface = Face.make_surface(
            exterior=net_exterior,
            surface_points=[Vector(0, 0, -5)],
            interior_wires=[hole],
        )
        self.assertTrue(surface.is_valid)
        self.assertEqual(surface.geom_type, GeomType.BSPLINE)
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (-50.5, -24.5, -5.113393280136395), 5)
        self.assertAlmostEqual(bbox.max, (50.5, 24.5, 0), 5)

        # With no surface point
        surface = Face.make_surface(net_exterior)
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (-50.5, -24.5, -3), 5)
        self.assertAlmostEqual(bbox.max, (50.5, 24.5, 0), 5)

        # Exterior Edge
        surface = Face.make_surface([Edge.make_circle(50)], surface_points=[(0, 0, -5)])
        bbox = surface.bounding_box()
        self.assertAlmostEqual(bbox.min, (-50, -50, -5), 5)
        self.assertAlmostEqual(bbox.max, (50, 50, 0), 5)

    def test_make_surface_error_checking(self):
        with self.assertRaises(ValueError):
            Face.make_surface(Edge.make_line((0, 0), (1, 0)))

        with self.assertRaises(RuntimeError):
            Face.make_surface([Edge.make_line((0, 0), (1, 0))])

        if platform.system() != "Darwin":
            with self.assertRaises(RuntimeError):
                Face.make_surface(
                    [Edge.make_circle(50)], surface_points=[(0, 0, -50), (0, 0, 50)]
                )

            with self.assertRaises(RuntimeError):
                Face.make_surface(
                    [Edge.make_circle(50)],
                    interior_wires=[Wire.make_circle(5, Plane.XZ)],
                )

    def test_sweep(self):
        edge = Edge.make_line((1, 0), (2, 0))
        path = Wire.make_circle(1)
        circle_with_hole = Face.sweep(edge, path)
        self.assertTrue(isinstance(circle_with_hole, Face))
        self.assertAlmostEqual(circle_with_hole.area, math.pi * (2**2 - 1**1), 5)
        with self.assertRaises(ValueError):
            Face.sweep(edge, Polyline((0, 0), (0.1, 0), (0.2, 0.1)))

    def test_sweep_tolerance(self):
        # A circle swept along a helix covers its circumference times the path length
        path = Edge.make_helix(5, 20, 10)
        profile = (path ^ 0) * Edge.make_circle(1)
        exact = 2 * math.pi * path.length
        self.assertAlmostEqual(Face.sweep(profile, path).area, exact, 4)
        loose = Face.sweep(profile, path, tolerance=1e-2)
        self.assertGreater(abs(loose.area - exact), 1e-3)

    def test_sweep_orientation(self):
        # A radial line kept level along a helix sweeps out a helicoid
        path = Edge.make_helix(5, 20, 10)
        profile = Edge.make_line((10, 0, 0), (12, 0, 0))
        lead = 5 / (2 * math.pi)

        def swept_to(radius: float) -> float:
            reach = radius * math.sqrt(radius**2 + lead**2)
            return 4 * math.pi * (reach + lead**2 * math.asinh(radius / lead))

        helicoid = swept_to(12) - swept_to(10)
        axis = Edge.make_line((0, 0, 0), (0, 0, 20))

        for orientation in (
            {"frame": SweepFrame.FRENET},
            {"guide": axis},
            {"binormal": (0, 0, 1)},
        ):
            with self.subTest(orientation=list(orientation)):
                swept = Face.sweep(profile, path, **orientation)
                self.assertAlmostEqual(swept.area, helicoid, 4)
        self.assertGreater(abs(Face.sweep(profile, path).area - helicoid), 1)

        # A fixed frame keeps the profile parallel to itself
        arc = Edge.make_circle(10, start_angle=0, end_angle=60)
        for orientation in ({"normal": (0, 0, 1)}, {"frame": SweepFrame.FIXED}):
            with self.subTest(orientation=list(orientation)):
                fixed = Face.sweep(profile, arc, **orientation)
                self.assertAlmostEqual(fixed.area, 20 * math.sin(math.radians(60)), 4)

    def test_sweep_multi(self):
        path = Edge.make_helix(5, 20, 10)
        start = Edge.make_line((10, 0, 0), (12, 0, 0))
        end = Edge.make_line((10, 0, 20), (14, 0, 20))
        axis = Edge.make_line((0, 0, 0), (0, 0, 20))
        for orientation in ({"frame": SweepFrame.FRENET}, {"guide": axis}):
            with self.subTest(orientation=list(orientation)):
                swept = Face.sweep_multi([start, end], path, **orientation)
                self.assertIsInstance(swept, Face)
                self.assertEqual(len(swept.faces()), 1)
                widest = swept.edges().sort_by(Axis.Z)[-1]
                self.assertAlmostEqual(widest.length, 4, 5)
                # wider than the start all the way round, narrower than the end
                self.assertTrue(554.4 < swept.area < 1150.6)
        with self.assertRaises(ValueError):
            Face.sweep_multi(
                [start, Polyline((10, 0, 20), (14, 0, 20), (14, 0, 21))], path
            )

    def test_make_surface_patch(self):
        m1 = Spline((0, 0), (1, 0), (10, 0, -10))
        m2 = Spline((0, 0), (0, 1), (0, 10, -10))
        m3 = Spline(m1 @ 1, (7, 7, -10), m2 @ 1)

        patch = Face.make_surface_patch(
            edge_constraints=[
                m1.edge(),
                m2.edge(),
                m3.edge(),
            ]
        )
        self.assertAlmostEqual(patch.area, 157.186, 3)

        f1 = Face.extrude(m1.edge(), (0, -1, 0))
        f2 = Face.extrude(m2.edge(), (-1, 0, 0))
        f3 = Face.extrude(m3.edge(), (0, 0, -1))

        patch2 = Face.make_surface_patch(
            edge_face_constraints=[
                (m1.edge(), f1, ContinuityLevel.C1),
                (m2.edge(), f2, ContinuityLevel.C1),
                (m3.edge(), f3, ContinuityLevel.C1),
            ]
        )

        self.assertAlmostEqual(patch2.area, 152.670, 3)

        # Mix both perimeter constraint styles: two edges with support faces,
        # the third as a plain edge
        patch3 = Face.make_surface_patch(
            edge_face_constraints=[
                (m1.edge(), f1, ContinuityLevel.C1),
                (m2.edge(), f2, ContinuityLevel.C1),
            ],
            edge_constraints=[
                m3.edge(),
            ],
        )

        self.assertAlmostEqual(patch3.area, 151.672, 3)

        point = patch.position_at(0.5, 0.5) + (0.5, 0.5)
        patch4 = -Face.make_surface_patch(
            edge_constraints=[
                m1.edge(),
                m2.edge(),
                m3.edge(),
            ],
            point_constraints=[
                point,
            ],
        )

        self.assertAlmostEqual(patch4.area, 164.618, 3)

    def test_make_surface_patch_interior_edges(self):
        corners = [(0, 0), (10, 0), (10, 10), (0, 10)]
        perimeter = [
            Edge.make_line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])
        ]
        crest = Edge.make_three_point_arc((2, 5), (5, 5, 3), (8, 5))
        spine = Edge.make_three_point_arc((0, 5), (5, 5, 3), (10, 5))
        for interior_edge in (crest, spine):
            patch = Face.make_surface_patch(
                edge_constraints=perimeter, interior_edges=[interior_edge]
            )
            self.assertEqual(len(patch.edges()), 4)
            self.assertAlmostEqual(patch.distance_to(interior_edge @ 0.5), 0, 3)

        # Ends on the circle's seam vertex; as a perimeter edge it would be
        # chained into the boundary and cut the patch in half
        circle = Edge.make_circle(5)
        arc = Edge.make_three_point_arc((-5, 0), (0, 0, 3), (5, 0))
        patch = Face.make_surface_patch(edge_constraints=[circle], interior_edges=[arc])
        self.assertEqual(len(patch.edges()), 1)
        self.assertAlmostEqual(patch.distance_to(arc @ 0.5), 0, 3)
        self.assertGreater(patch.area, math.pi * 5**2)

    def test_make_surface_patch_error_checking(self):
        with self.assertRaises(RuntimeError):
            Face.make_surface_patch(edge_constraints=[Edge.make_line((0, 0), (1, 0))])

        # Interior edges alone don't bound anything
        with self.assertRaises(RuntimeError):
            Face.make_surface_patch(
                interior_edges=[Edge.make_three_point_arc((0, 0), (1, 1, 1), (2, 0))]
            )

        with self.assertRaises(RuntimeError):
            Face.make_surface_patch(edge_constraints=[])

        with self.assertRaises(RuntimeError):
            Face.make_surface_patch(
                edge_constraints=[
                    Edge.make_line((0, 0), (1, 0)),
                    Edge.make_line((0, 0), (0, 1)),
                ]
            )

    # def test_to_arcs(self):
    #     with BuildSketch() as bs:
    #         with BuildLine() as bl:
    #             Polyline((0, 0), (1, 0), (1.5, 0.5), (2, 0), (2, 1), (0, 1), (0, 0))
    #             fillet(bl.vertices(), radius=0.1)
    #         make_face()
    #     smooth = bs.faces()[0]
    #     fragmented = smooth.to_arcs()
    #     self.assertLess(len(smooth.edges()), len(fragmented.edges()))

    def test_outer_wire(self):
        face = (Face.make_rect(1, 1) - Face.make_rect(0.5, 0.5)).face()
        self.assertAlmostEqual(face.outer_wire().length, 4, 5)

    def test_wire(self):
        # a face with holes has more than one wire, so the singular accessor
        # raises as it does on every other shape
        face = (Face.make_rect(1, 1) - Face.make_rect(0.5, 0.5)).face()
        with self.assertRaisesRegex(ValueError, "Expected exactly one wire, found 2"):
            face.wire()
        self.assertAlmostEqual(Face.make_rect(1, 1).wire().length, 4, 5)

    def test_constructor(self):
        with self.assertRaises(ValueError):
            Face(bob="fred")

    def test_normal_at(self):
        face = Face.make_rect(1, 1)
        self.assertAlmostEqual(face.normal_at(0, 0), (0, 0, 1), 5)
        self.assertAlmostEqual(face.normal_at(face.position_at(0, 0)), (0, 0, 1), 5)
        with self.assertRaises(ValueError):
            face.normal_at(0)
        with self.assertRaises(ValueError):
            face.normal_at(center=(0, 0))
        face = Cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0]
        self.assertAlmostEqual(face.normal_at(0, 1), (1, 0, 0), 5)

    def test_location_at(self):
        face = Face.make_rect(1, 1)

        # Default center (u=0, v=0)
        loc = face.location_at(0, 0)
        self.assertAlmostEqual(loc.position, (-0.5, -0.5, 0), 5)
        self.assertAlmostEqual(loc.z_axis.direction, (0, 0, 1), 5)

        # Using surface_point instead of u,v
        point = face.position_at(0, 0)
        loc2 = face.location_at(point)
        self.assertAlmostEqual(loc2.position, (-0.5, -0.5, 0), 5)
        self.assertAlmostEqual(loc2.z_axis.direction, (0, 0, 1), 5)

        # Bad args
        with self.assertRaises(ValueError):
            face.location_at(0)
        with self.assertRaises(ValueError):
            face.location_at(center=(0, 0))

        # Curved surface: verify z-direction is outward normal
        face = Cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0]
        loc3 = face.location_at(0, 1)
        self.assertAlmostEqual(loc3.z_axis.direction, (1, 0, 0), 5)

        # Curved surface: verify center
        face = Cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0]
        loc4 = face.location_at()
        self.assertAlmostEqual(loc4.position, (-1, 0, 0), 5)
        self.assertAlmostEqual(loc4.z_axis.direction, (-1, 0, 0), 5)

        # Reversed face: z-direction must follow the orientation flag (#1007)
        rect = Face.make_rect(34, 10)
        rect_flipped = -rect
        self.assertAlmostEqual(rect.location_at().z_axis.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(
            rect_flipped.location_at().z_axis.direction, (0, 0, -1), 5
        )

    def test_without_holes(self):
        # Planar test
        frame = (Rectangle(1, 1) - Rectangle(0.5, 0.5)).face()
        filled = frame.without_holes()
        self.assertEqual(len(frame.inner_wires()), 1)
        self.assertEqual(len(filled.inner_wires()), 0)
        self.assertAlmostEqual(frame.area, 0.75, 5)
        self.assertAlmostEqual(filled.area, 1.0, 5)

        # Errors
        frame.wrapped = None
        with self.assertRaises(ValueError):
            frame.without_holes()

        # No holes
        rect = Face.make_rect(1, 1)
        self.assertEqual(rect, rect.without_holes())

        # Non-planar test
        cyl_face = (
            (Cylinder(1, 3) - Cylinder(0.5, 3, rotation=(90, 0, 0)))
            .faces()
            .sort_by(Face.area)[-1]
        )
        filled = cyl_face.without_holes()
        self.assertEqual(len(cyl_face.inner_wires()), 2)
        self.assertEqual(len(filled.inner_wires()), 0)
        self.assertTrue(cyl_face.area < filled.area)
        self.assertAlmostEqual(cyl_face.area_without_holes, filled.area, 5)

    def test_area_without_holes(self):
        frame = (Rectangle(1, 1) - Rectangle(0.5, 0.5)).face()
        frame.wrapped = None
        self.assertAlmostEqual(frame.area_without_holes, 0.0, 5)

    def test_axes_of_symmetry(self):
        # Empty shape
        shape = Face.make_rect(1, 1)
        shape.wrapped = None
        with self.assertRaises(ValueError):
            shape.axes_of_symmetry

        # Non planar
        shape = Solid.make_cylinder(1, 2).faces().filter_by(GeomType.CYLINDER)[0]
        with self.assertRaises(ValueError):
            shape.axes_of_symmetry

        # Test a variety of shapes
        shapes = [
            Rectangle(1, 1),
            Rectangle(1, 2, align=Align.MIN),
            Rectangle(1, 2, rotation=10),
            Rectangle(1, 2, align=Align.MIN) - Pos(0.5, 0.75) * Circle(0.2),
            (Rectangle(1, 2, align=Align.MIN) - Pos(0.5, 0.75) * Circle(0.2)).rotate(
                Axis.Z, 10
            ),
            Triangle(a=1, b=0.5, C=90),
            Circle(2) - Pos(0.1) * Rectangle(0.5, 0.5),
            Circle(2) - Pos(0.1, 0.1) * Rectangle(0.5, 0.5),
            Circle(2) - (Pos(0.1, 0.1) * PolarLocations(1, 3)) * Circle(0.3),
            Circle(2) - (Pos(0.5) * PolarLocations(1, 3)) * Circle(0.3),
            Circle(2) - PolarLocations(1, 3) * Circle(0.3),
            Ellipse(1, 2, rotation=10),
        ]
        shape_dir = [
            [(-1, 1), (-1, 0), (-1, -1), (0, -1)],
            [(-1, 0), (0, -1)],
            [Vector(-1, 0).rotate(Axis.Z, 10), Vector(0, -1).rotate(Axis.Z, 10)],
            [(0, -1)],
            [Vector(0, -1).rotate(Axis.Z, 10)],
            [],
            [(1, 0)],
            [(1, 1)],
            [],
            [(1, 0)],
            [
                (1, 0),
                Vector(1, 0).rotate(Axis.Z, 120),
                Vector(1, 0).rotate(Axis.Z, 240),
            ],
            [Vector(1, 0).rotate(Axis.Z, 10), Vector(0, 1).rotate(Axis.Z, 10)],
        ]

        for i, shape in enumerate(shapes):
            test_face: Face = shape.face()
            cog = test_face.center()
            axes = test_face.axes_of_symmetry
            target_axes = [Axis(cog, d) for d in shape_dir[i]]
            self.assertEqual(len(target_axes), len(axes))
            axes_dirs = sorted(tuple(a.direction) for a in axes)
            target_dirs = sorted(tuple(a.direction) for a in target_axes)
            self.assertTrue(all(a == t) for a, t in zip(axes_dirs, target_dirs))
            self.assertTrue(all(a.position == cog) for a in axes)

        # Fast abort code paths
        s1 = Spline(
            (0.0293923441471, 1.9478225275438),
            (0.0293923441471, 1.2810839877038),
            (0, -0.0521774724562),
            (0.0293923441471, -1.3158620329962),
            (0.0293923441471, -1.9478180575162),
        )
        l1 = Line(s1 @ 1, s1 @ 0)
        self.assertEqual(len(Face(Wire([s1, l1])).axes_of_symmetry), 0)

        with BuildSketch() as skt:
            with BuildLine():
                Line(
                    (-13.186467340991, 2.3737403364651),
                    (-5.1864673409911, 2.3737403364651),
                )
                Line(
                    (-13.186467340991, 2.3737403364651),
                    (-13.186467340991, -2.4506956262169),
                )
                ThreePointArc(
                    (-13.186467340991, -2.4506956262169),
                    (-13.479360559805, -3.1578024074034),
                    (-14.186467340991, -3.4506956262169),
                )
                Line(
                    (-17.186467340991, -3.4506956262169),
                    (-14.186467340991, -3.4506956262169),
                )
                ThreePointArc(
                    (-17.186467340991, -3.4506956262169),
                    (-17.893574122178, -3.1578024074034),
                    (-18.186467340991, -2.4506956262169),
                )
                Line(
                    (-18.186467340991, 7.6644400497781),
                    (-18.186467340991, -2.4506956262169),
                )
                Line(
                    (-51.186467340991, 7.6644400497781),
                    (-18.186467340991, 7.6644400497781),
                )
                Line(
                    (-51.186467340991, 7.6644400497781),
                    (-51.186467340991, -5.5182296356389),
                )
                Line(
                    (-51.186467340991, -5.5182296356389),
                    (-33.186467340991, -5.5182296356389),
                )
                Line(
                    (-33.186467340991, -5.5182296356389),
                    (-33.186467340991, -5.3055423052429),
                )
                Line(
                    (-33.186467340991, -5.3055423052429),
                    (53.813532659009, -5.3055423052429),
                )
                Line(
                    (53.813532659009, -5.3055423052429),
                    (53.813532659009, -5.7806956262169),
                )
                Line(
                    (66.813532659009, -5.7806956262169),
                    (53.813532659009, -5.7806956262169),
                )
                Line(
                    (66.813532659009, -2.7217530775369),
                    (66.813532659009, -5.7806956262169),
                )
                Line(
                    (54.813532659009, -2.7217530775369),
                    (66.813532659009, -2.7217530775369),
                )
                Line(
                    (54.813532659009, 7.6644400497781),
                    (54.813532659009, -2.7217530775369),
                )
                Line(
                    (38.813532659009, 7.6644400497781),
                    (54.813532659009, 7.6644400497781),
                )
                Line(
                    (38.813532659009, 7.6644400497781),
                    (38.813532659009, -2.4506956262169),
                )
                ThreePointArc(
                    (38.813532659009, -2.4506956262169),
                    (38.520639440195, -3.1578024074034),
                    (37.813532659009, -3.4506956262169),
                )
                Line(
                    (37.813532659009, -3.4506956262169),
                    (34.813532659009, -3.4506956262169),
                )
                ThreePointArc(
                    (34.813532659009, -3.4506956262169),
                    (34.106425877822, -3.1578024074034),
                    (33.813532659009, -2.4506956262169),
                )
                Line(
                    (33.813532659009, 2.3737403364651),
                    (33.813532659009, -2.4506956262169),
                )
                Line(
                    (25.813532659009, 2.3737403364651),
                    (33.813532659009, 2.3737403364651),
                )
                Line(
                    (25.813532659009, 2.3737403364651),
                    (25.813532659009, -2.4506956262169),
                )
                ThreePointArc(
                    (25.813532659009, -2.4506956262169),
                    (25.520639440195, -3.1578024074034),
                    (24.813532659009, -3.4506956262169),
                )
                Line(
                    (24.813532659009, -3.4506956262169),
                    (21.813532659009, -3.4506956262169),
                )
                ThreePointArc(
                    (21.813532659009, -3.4506956262169),
                    (21.106425877822, -3.1578024074034),
                    (20.813532659009, -2.4506956262169),
                )
                Line(
                    (20.813532659009, 2.3737403364651),
                    (20.813532659009, -2.4506956262169),
                )
                Line(
                    (12.813532659009, 2.3737403364651),
                    (20.813532659009, 2.3737403364651),
                )
                Line(
                    (12.813532659009, 2.3737403364651),
                    (12.813532659009, -2.4506956262169),
                )
                ThreePointArc(
                    (12.813532659009, -2.4506956262169),
                    (12.520639440195, -3.1578024074034),
                    (11.813532659009, -3.4506956262169),
                )
                Line(
                    (8.8135326590089, -3.4506956262169),
                    (11.813532659009, -3.4506956262169),
                )
                ThreePointArc(
                    (8.8135326590089, -3.4506956262169),
                    (8.1064258778223, -3.1578024074034),
                    (7.8135326590089, -2.4506956262169),
                )
                Line(
                    (7.8135326590089, 2.3737403364651),
                    (7.8135326590089, -2.4506956262169),
                )
                Line(
                    (-0.1864673409911, 2.3737403364651),
                    (7.8135326590089, 2.3737403364651),
                )
                Line(
                    (-0.1864673409911, 2.3737403364651),
                    (-0.1864673409911, -2.4506956262169),
                )
                ThreePointArc(
                    (-0.1864673409911, -2.4506956262169),
                    (-0.4793605598046, -3.1578024074034),
                    (-1.1864673409911, -3.4506956262169),
                )
                Line(
                    (-4.1864673409911, -3.4506956262169),
                    (-1.1864673409911, -3.4506956262169),
                )
                ThreePointArc(
                    (-4.1864673409911, -3.4506956262169),
                    (-4.8935741221777, -3.1578024074034),
                    (-5.1864673409911, -2.4506956262169),
                )
                Line(
                    (-5.1864673409911, 2.3737403364651),
                    (-5.1864673409911, -2.4506956262169),
                )
            make_face()
        self.assertEqual(len(skt.face().axes_of_symmetry), 0)

    def test_radius_property(self):
        c = Cylinder(1.5, 2).faces().filter_by(GeomType.CYLINDER)[0]
        s = Sphere(3).faces().filter_by(GeomType.SPHERE)[0]
        b = Box(1, 1, 1).faces()[0]
        self.assertAlmostEqual(c.radius, 1.5, 5)
        self.assertAlmostEqual(s.radius, 3, 5)
        self.assertIsNone(b.radius)

    def test_axis_of_rotation_property(self):
        # CONE
        cone = (
            Cone(2, 1, 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
            .faces()
            .filter_by(GeomType.CONE)[0]
        )
        self.assertAlmostEqual(cone.axis_of_rotation.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(cone.axis_of_rotation.position, (0, 0, 0), 5)

        # CYLINDER
        cyl = (
            Cylinder(1.5, 2, rotation=(90, 0, 0))
            .faces()
            .filter_by(GeomType.CYLINDER)[0]
        )
        self.assertAlmostEqual(cyl.axis_of_rotation.direction, (0, -1, 0), 5)
        self.assertAlmostEqual(cyl.axis_of_rotation.position, (0, 1, 0), 5)

        # REVOLUTION
        r = Face.revolve(Spline((0, 0, 0), (1, 0, 0.5), (1, 0, 2)), 90, Axis.Z)
        self.assertAlmostEqual(r.axis_of_rotation.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(r.axis_of_rotation.position, (0, 0, 0), 5)

        # SPHERE
        s = Sphere(3).faces().filter_by(GeomType.SPHERE)[0]
        self.assertAlmostEqual(s.axis_of_rotation.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(s.axis_of_rotation.position, (0, 0, 0), 5)

        # TORUS
        t = Torus(4, 1, rotation=(90, 0, 0)).faces().filter_by(GeomType.TORUS)[0]
        self.assertAlmostEqual(t.axis_of_rotation.direction, (0, -1, 0), 5)
        self.assertAlmostEqual(t.axis_of_rotation.position, (0, 0, 0), 5)

        # Geom_RectangularTrimmedSurface
        cyl_surf = Geom_CylindricalSurface(
            gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 2.0
        )
        trim_surf = Geom_RectangularTrimmedSurface(cyl_surf, 0.0, 1.0, 0.5, 1.5)
        trim_face = Face(BRepBuilderAPI_MakeFace(trim_surf, 1e-6).Face())
        self.assertAlmostEqual(trim_face.axis_of_rotation.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(trim_face.axis_of_rotation.position, (0, 0, 0), 5)
        self.assertAlmostEqual(trim_face.radius, 2.0, 5)

        # Geom_OffsetSurface
        cyl_off_surf = Geom_OffsetSurface(cyl_surf, 0.5)
        off_face = Face(BRepBuilderAPI_MakeFace(cyl_off_surf, 1e-6).Face())
        self.assertAlmostEqual(off_face.axis_of_rotation.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(off_face.axis_of_rotation.position, (0, 0, 0), 5)

        # Invalid
        self.assertIsNone(Face.make_rect(1, 1).axis_of_rotation)

    def test_extrusion_direction_property(self):
        profile = Spline((0, 0, 0), (1, 1, 0), (2, 0, 0))
        swept = Face.extrude(profile, (0, 1, 3))
        self.assertEqual(swept.geom_type, GeomType.EXTRUSION)
        direction = swept.extrusion_direction
        self.assertAlmostEqual(direction.length, 1, 5)
        self.assertAlmostEqual(abs(direction.dot(Vector(0, 1, 3).normalized())), 1, 5)

        # Geom_RectangularTrimmedSurface and Geom_OffsetSurface are unwrapped
        trim_surf = Geom_RectangularTrimmedSurface(
            swept.geom_adaptor(), 0.2, 0.8, 0.5, 2.5
        )
        trim_face = Face(BRepBuilderAPI_MakeFace(trim_surf, 1e-6).Face())
        self.assertAlmostEqual(abs(trim_face.extrusion_direction.dot(direction)), 1, 5)
        off_surf = Geom_OffsetSurface(swept.geom_adaptor(), 0.1)
        off_face = Face(BRepBuilderAPI_MakeFace(off_surf, 1e-6).Face())
        self.assertAlmostEqual(abs(off_face.extrusion_direction.dot(direction)), 1, 5)

        # Other surfaces and nothing have no extrusion direction
        self.assertIsNone(Face.make_rect(1, 1).extrusion_direction)
        self.assertIsNone(
            Cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0].extrusion_direction
        )
        self.assertIsNone(Face().extrusion_direction)

    def test_is_convex_concave(self):

        with BuildPart() as open_box:
            Box(20, 20, 5)
            offset(amount=-2, openings=open_box.faces().sort_by(Axis.Z)[-1])
            fillet(open_box.edges(), 0.5)

        outside_fillets = open_box.faces().filter_by(Face.is_circular_convex)
        inside_fillets = open_box.faces().filter_by(Face.is_circular_concave)
        self.assertEqual(len(outside_fillets), 24)
        self.assertEqual(len(inside_fillets), 12)
        # where the rim fillet blends into an inside corner fillet the patch
        # curves both ways, so it is neither
        blends = open_box.faces().filter_by(Convexity.SADDLE)
        self.assertEqual(len(blends), 4)
        self.assertTrue(all(f.geom_type == GeomType.TORUS for f in blends))

    def test_convexity_by_surface(self):
        self.assertTrue(
            all(f.convexity == Convexity.SMOOTH for f in Box(1, 1, 1).faces())
        )
        boss = Cylinder(3, 5).faces().filter_by(GeomType.CYLINDER)[0]
        self.assertEqual(boss.convexity, Convexity.CONVEX)
        hole = (
            (Box(10, 10, 5) - Cylinder(2, 10)).faces().filter_by(GeomType.CYLINDER)[0]
        )
        self.assertEqual(hole.convexity, Convexity.CONCAVE)
        self.assertEqual(Sphere(5).faces()[0].convexity, Convexity.CONVEX)
        cavity = (Box(20, 20, 20) - Sphere(5)).faces().filter_by(GeomType.SPHERE)[0]
        self.assertEqual(cavity.convexity, Convexity.CONCAVE)
        # the inner half of a torus bends the other way to the outer half
        self.assertEqual(Torus(10, 3).faces()[0].convexity, Convexity.SADDLE)
        with self.assertRaisesRegex(ValueError, "empty face"):
            Face().convexity

    def test_radii(self):
        t = Torus(5, 1).face()
        self.assertAlmostEqual(t.radii, (5, 1), 5)
        s = Sphere(1).face()
        self.assertIsNone(s.radii)

    @staticmethod
    def surface_gap(shape, surface: Face, samples: int = 20) -> float:
        """Largest distance from sampled points of the shape's edges to the surface"""
        return max(
            surface.distance_to(edge.position_at(i / samples))
            for edge in shape.edges()
            for i in range(samples + 1)
        )

    def test_wrap(self):
        surfaces = [
            part.faces().filter_by(GeomType.PLANE, reverse=True)[0]
            for part in (Cylinder(5, 10), Sphere(5), Cone(5, 2, 10), Torus(10, 3))
        ]
        inner = PolarLocations(1, 5, -18).local_locations
        outer = PolarLocations(3, 5, -18 + 36).local_locations
        points = [p.position for pair in zip(inner, outer) for p in pair]
        star = (Polygon(*points, align=Align.NONE) - Circle(0.5)).face()
        planar_edge = Edge.make_line((0, 0), (3, 3))
        planar_wire = Wire([planar_edge, Edge.make_line(planar_edge @ 1, (3, 0))])
        for surface in surfaces:
            with self.subTest(surface=surface.geom_type.name):
                target = surface.location_at(0.5, 0.5, x_dir=(0, 0, 1))

                wrapped_face = surface.wrap(star, target)
                self.assertIsInstance(wrapped_face, Face)
                self.assertTrue(wrapped_face.is_valid)
                self.assertFalse(wrapped_face.is_planar)
                self.assertEqual(len(wrapped_face.inner_wires()), 1)
                self.assertLess(self.surface_gap(wrapped_face, surface), 1e-4)
                # the wrapped face has the surface's normal
                centre = wrapped_face.center()
                self.assertGreater(
                    wrapped_face.normal_at(centre).dot(surface.normal_at(centre)), 0
                )

                # a straight line from the origin keeps its length on any surface
                wrapped_edge = surface.wrap(planar_edge, target)
                self.assertAlmostEqual(planar_edge.length, wrapped_edge.length, 3)
                self.assertAlmostEqual(wrapped_edge @ 0, target.position, 5)

                wrapped_wire = surface.wrap(planar_wire, target)
                self.assertEqual(len(wrapped_wire.edges()), 2)
                self.assertAlmostEqual(wrapped_wire @ 0, target.position, 5)
                self.assertLess(self.surface_gap(wrapped_wire, surface), 1e-4)

        # a cylinder and a cone unroll without distortion, so every length
        # and area is kept; a sphere or torus cannot be flattened, and is not
        for surface in (surfaces[0], surfaces[2]):
            with self.subTest(surface=surface.geom_type.name):
                target = surface.location_at(0.5, 0.5, x_dir=(0, 0, 1))
                self.assertAlmostEqual(
                    surface.wrap(planar_wire, target).length, planar_wire.length, 4
                )
                self.assertAlmostEqual(surface.wrap(star, target).area, star.area, 4)

        target = surfaces[0].location_at(0.5, 0.5, x_dir=(0, 0, 1))
        with self.assertRaises(TypeError):
            surfaces[0].wrap(Solid.make_box(1, 1, 1), target)
        # a location that is not on the face is refused
        with self.assertRaisesRegex(ValueError, "from the face's surface"):
            surfaces[0].wrap(planar_edge, surfaces[2].location_at(0.5, 0.5))
        with self.assertRaisesRegex(ValueError, "empty face"):
            Face().wrap(planar_edge, target)

    def test_wrap_across_the_seam(self):
        """A face over the seam comes back as one face, which thickens and
        fuses into the solid"""
        cylinder = Cylinder(5, 10)
        surface = cylinder.faces().filter_by(GeomType.CYLINDER)[0]
        target = surface.location_at(0.0, 0.5, x_dir=(0, 1, 0))
        planar = (Rectangle(6, 3) - Circle(0.8)).face()
        wrapped = surface.wrap(planar, target)
        self.assertIsInstance(wrapped, Face)
        self.assertAlmostEqual(wrapped.area, planar.area, 4)
        raised = Solid.thicken(wrapped, 0.5)
        self.assertTrue(raised.is_valid)
        embossed = cylinder.fuse(raised)
        self.assertTrue(embossed.is_valid)
        self.assertAlmostEqual(
            embossed.volume, cylinder.volume + planar.area * 0.5, delta=0.5
        )
        # a helical band running over a turn is a shell of a face per period
        band = Face(Polyline((0, 0), (3, 0), (43, 4), (40, 4), close=True))
        helical = surface.wrap(band, target)
        self.assertIsInstance(helical, Shell)
        self.assertEqual(len(helical.faces()), 2)
        self.assertAlmostEqual(helical.area, band.area, 4)
        # a wire gets a vertex where it crosses the seam
        outline = surface.wrap(planar.outer_wire(), target)
        self.assertTrue(outline.is_closed)
        self.assertEqual(len(outline.edges()), 6)
        # but not more than a whole turn
        with self.assertRaisesRegex(ValueError, "whole turn"):
            surface.wrap(Rectangle(40, 2).face(), target)

    def test_wrap_faces(self):
        sphere = Solid.make_sphere(50, angle1=-90).face()
        surface = sphere.face()
        path: Edge = (
            sphere.cut(
                Solid.make_cylinder(80, 100, Plane.YZ).locate(Location((-50, 0, -70)))
            )
            .edges()
            .sort_by(Axis.Z)[0]
            .reversed()
        )
        text = Text(txt="ei", font_size=15, align=(Align.MIN, Align.CENTER))
        before = [f.center() for f in text.faces()]
        wrapped_faces = surface.wrap_faces(text.faces(), path, 0.2)
        self.assertEqual(len(wrapped_faces), 3)
        self.assertTrue(all(not f.is_planar for f in wrapped_faces))
        self.assertTrue(all(f.is_valid for f in wrapped_faces))
        self.assertLess(max(self.surface_gap(f, surface) for f in wrapped_faces), 1e-4)
        # the planar faces are left where they were
        self.assertEqual([f.center() for f in text.faces()], before)
        self.assertEqual(surface.wrap_faces([], path), [])

    def test_wrap_faces_round_a_closed_path(self):
        # two squares 10 apart, started near the end of a circle round a cylinder
        cylinder = Solid.make_cylinder(10, 20).faces().filter_by(GeomType.CYLINDER)[0]
        circle = Wire([Edge.make_circle(10, Plane.XY.offset(10))])
        squares = [Pos(x, 0) * Rectangle(2, 2).face() for x in (1, 11)]
        first, second = cylinder.wrap_faces(squares, circle, 0.9)
        # the second would land past the end, and is carried on from the start
        for square, along in (
            (first, 0.9 + 1 / circle.length),
            (second, 11 / circle.length - 0.1),
        ):
            self.assertLess(abs(square.center() - circle @ along), 0.1)
            self.assertAlmostEqual(square.area, 4, 4)

    def test_revolve(self):
        l1 = Edge.make_line((3, 0), (3, 2))
        revolved = Face.revolve(l1, 360, Axis.Y)
        self.assertTrue(isinstance(revolved, Face))
        self.assertAlmostEqual(revolved.area, 2 * math.pi * 3 * 2, 5)

        l2 = JernArc(l1 @ 1, l1 % 1, 1, 90)
        w1 = Wire([l1, l2])
        revolved = Shell.revolve(w1, 180, Axis.Y)
        self.assertTrue(isinstance(revolved, Shell))
        self.assertAlmostEqual(revolved.edges().sort_by(Axis.Y)[-1].radius, 2, 5)

    def test_open_wire(self):
        perimeter = Polyline((0, 0), (1, 0), (1, 1), (0, 1))
        with self.assertRaises(ValueError):
            Face(perimeter)

        with self.assertRaises(ValueError):
            Face(Wire.make_circle(5), [perimeter])

    def test_seams(self):
        self.assertEqual(len(Face.make_rect(1, 1).seams), 0)
        self.assertEqual(len(Sphere(1).face().seams), 1)
        self.assertEqual(len(Torus(4, 1).face().seams), 2)


class TestAxesOfSysmmetrySplitNone(unittest.TestCase):
    def test_split_returns_none(self):
        # Create a rectangle face for testing.
        rect = Rectangle(10, 5).face()

        # Monkey-patch the split method to simulate the degenerate case:
        # Force split to return (None, rect) for any splitting plane.
        original_split = Face.split  # Save the original split method.
        Face.split = lambda self, plane, keep: (None, None)

        # Call axes_of_symmetry. With our patch, every candidate axis is skipped,
        # so we expect no symmetry axes to be found.
        axes = rect.axes_of_symmetry

        # Verify that the result is an empty list.
        self.assertEqual(
            axes, [], "Expected no symmetry axes when split returns None for one half."
        )

        # Restore the original split method (cleanup).
        Face.split = original_split


class TestSurfaceOffset(unittest.TestCase):
    """Mixin2D.offset moves each point along its own normal"""

    @staticmethod
    def quarter_cylinder(radius=5.0):
        return Face.extrude(Edge.make_circle(radius, Plane.XY, 0, 90), (0, 0, 10))

    def test_planar_face_translates(self):
        """For a plane, offsetting is a translation, as it always was"""
        face = Face.make_rect(10, 10)
        for amount in (2.0, -2.0):
            with self.subTest(amount=amount):
                moved = face.offset(amount)
                self.assertIsInstance(moved, Face)
                self.assertAlmostEqual(moved.center().Z, amount, 6)
                self.assertAlmostEqual(moved.area, face.area, 6)

    def test_cylindrical_face_changes_radius(self):
        """A translation would leave the radius alone"""
        face = self.quarter_cylinder()
        outward = face.offset(-1)
        inward = face.offset(1)
        self.assertAlmostEqual(outward.radius, 6.0, 6)
        self.assertAlmostEqual(inward.radius, 4.0, 6)
        self.assertAlmostEqual(outward.area, face.area * 6 / 5, 6)
        self.assertAlmostEqual(inward.area, face.area * 4 / 5, 6)

    def test_positive_follows_the_normal(self):
        """A sphere's normal points outward, so a positive offset grows it"""
        sphere = Solid.make_sphere(5).faces()[0]
        self.assertAlmostEqual(sphere.offset(1).area, 4 * math.pi * 36, 4)
        self.assertAlmostEqual(sphere.offset(-1).area, 4 * math.pi * 16, 4)

    def test_shell_stays_a_shell(self):
        box_shell = Solid.make_box(10, 10, 10).shells()[0]
        bigger = box_shell.offset(0.5)
        self.assertIsInstance(bigger, Shell)
        self.assertEqual(len(bigger.faces()), 6)
        self.assertAlmostEqual(bigger.area, 6 * 11 * 11, 6)

    def test_zero_offset_returns_a_copy(self):
        face = Face.make_rect(10, 10)
        same = face.offset(0)
        self.assertIsInstance(same, Face)
        self.assertAlmostEqual(same.area, face.area, 6)
        self.assertIsNot(same, face)

    def test_collapse_is_rejected(self):
        """Offsetting a cylinder by its own radius leaves nothing"""
        with self.assertRaisesRegex(ValueError, "collapsed"):
            self.quarter_cylinder().offset(5.0)

    def test_attributes_are_carried_over(self):
        face = Face.make_rect(10, 10)
        face.label = "plate"
        moved = face.offset(1)
        self.assertEqual(moved.label, "plate")


class TestFaceValidation(unittest.TestCase):
    """Rejection paths of Face construction and surface building"""

    def test_extrude_rejects_an_empty_object(self):
        with self.assertRaisesRegex(ValueError, "Can't extrude empty object"):
            Face.extrude(Edge(), (0, 0, 1))

    def test_surface_exterior_rejects_empty_edges(self):
        with self.assertRaisesRegex(ValueError, "exterior contains empty edges"):
            Face.make_surface([Edge.make_line((0, 0), (1, 0)), Edge()])

    def test_surface_interior_rejects_an_empty_wire(self):
        exterior = Wire.make_rect(10, 10)
        with self.assertRaisesRegex(ValueError, "empty wire"):
            Face.make_surface(exterior, interior_wires=[Wire()])

    def test_make_surface_rejects_an_invalid_result(self):
        exterior = Wire.make_rect(10, 10)
        with patch.object(
            Face, "is_valid", new_callable=PropertyMock, return_value=False
        ):
            with self.assertRaisesRegex(RuntimeError, "non planar face is invalid"):
                Face.make_surface(exterior)

    def test_surface_from_points_reports_a_failed_approximation(self):
        points = [[Vector(x, y, 0) for x in range(3)] for y in range(3)]
        with patch(
            "build123d.topology.two_d.GeomAPI_PointsToBSplineSurface"
        ) as builder:
            builder.return_value.IsDone.return_value = False
            with self.assertRaisesRegex(ValueError, "B-spline approximation failed"):
                Face.make_surface_from_array_of_points(points)

    def test_surface_from_curves_type_checks(self):
        edge = Edge.make_line((0, 0), (1, 0))
        wire = Wire([Edge.make_line((0, 1), (1, 1))])
        with self.assertRaisesRegex(TypeError, "same type"):
            Face.make_surface_from_curves(edge, wire)
        with self.assertRaisesRegex(ValueError, "Unexpected argument"):
            Face.make_surface_from_curves(edge1=edge, edge2=edge, nonsense=1)
        with self.assertRaisesRegex(TypeError, "same type"):
            Face.make_surface_from_curves(edge1="not a curve", edge2=edge)

    def test_project_to_a_vertex_is_unsupported(self):
        face = Face.make_rect(2, 2)
        with self.assertRaisesRegex(TypeError, "projection to a vertex"):
            face.project_to_shape(Vertex(0, 0, 5), (0, 0, -1))

    def test_sew_faces_reports_an_unexpected_result(self):
        faces = [Face.make_rect(1, 1), Face.make_rect(1, 1, Plane.XZ)]
        with patch(
            "build123d.topology.two_d._sew_topods_faces",
            return_value=Edge.make_line((0, 0), (1, 0)).wrapped,
        ):
            with self.assertRaisesRegex(RuntimeError, "which was unexpected"):
                Face.sew_faces(faces)


class TestSortWiresByBuildOrder(unittest.TestCase):
    def test_outer_wire_first_then_holes(self):
        outer = Wire.make_rect(10, 10)
        holes = [
            Wire.make_circle(1, Plane((-2, 0))),
            Wire.make_circle(1, Plane((2, 0))),
        ]
        groups = sort_wires_by_build_order([outer, *holes])

        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 3)
        self.assertAlmostEqual(groups[0][0].length, 40, 5)
        for inner in groups[0][1:]:
            self.assertAlmostEqual(inner.length, 2 * math.pi, 5)

    def test_a_single_wire_is_returned_as_is(self):
        outer = Wire.make_rect(10, 10)
        self.assertEqual(sort_wires_by_build_order([outer]), [[outer]])


class TestFaceProperties(unittest.TestCase):
    def test_semi_angle_of_a_cone(self):
        """The magnitude is atan(radius change / height); OCCT signs it
        against the cone's axis, so a narrowing cone reads negative."""
        for bottom, top, height in ((5, 0, 5), (5, 0, 10), (5, 2, 5)):
            with self.subTest(bottom=bottom, top=top, height=height):
                lateral = Cone(bottom, top, height).faces().filter_by(GeomType.CONE)[0]
                expected = math.degrees(math.atan((bottom - top) / height))
                self.assertAlmostEqual(abs(lateral.semi_angle), expected, 5)

    def test_semi_angle_of_a_trimmed_cone(self):
        """A cone that arrived as a trimmed surface is still a cone"""
        lateral = Cone(5, 0, 5).faces().filter_by(GeomType.CONE)[0]
        trimmed = Geom_RectangularTrimmedSurface(
            BRep_Tool.Surface_s(lateral.wrapped), 0.0, 1.0, 0.0, 2.0
        )
        face = Face(BRepBuilderAPI_MakeFace(trimmed, 1e-6).Face())
        self.assertEqual(face.geom_type, GeomType.CONE)
        self.assertAlmostEqual(abs(face.semi_angle), 45, 5)

    def test_semi_angle_of_other_surfaces(self):
        self.assertIsNone(Rectangle(1, 1).face().semi_angle)
        cylinder = Cylinder(1, 2).faces().filter_by(GeomType.CYLINDER)[0]
        self.assertIsNone(cylinder.semi_angle)

    def test_a_face_has_no_mass_or_volume(self):
        face = Rectangle(2, 3).face()
        self.assertEqual(face.volume, 0.0)
        self.assertEqual(face.mass(), 0.0)
        self.assertEqual(face.mass(Unit.KG, Unit.M), 0.0)


class TestSurfaceFromArrayOfPoints(unittest.TestCase):
    @staticmethod
    def _grid():
        return [
            [Vector(x, y, math.sin(x / 3) * math.cos(y / 3)) for x in range(6)]
            for y in range(6)
        ]

    def test_variational_smoothing(self):
        """Smoothing needs degree 6 for the C2 continuity OCCT asks of it; the
        default max_deg of 3 is raised to suit rather than failing."""
        grid = self._grid()
        plain = Face.make_surface_from_array_of_points(grid)
        for weights in ((1.0, 1.0, 1.0), (1.0, 5.0, 10.0), (0.1, 1.0, 10.0)):
            with self.subTest(smoothing=weights):
                smoothed = Face.make_surface_from_array_of_points(
                    grid, smoothing=weights
                )
                self.assertAlmostEqual(smoothed.area, plain.area, 1)

    def test_explicit_max_deg_is_not_lowered(self):
        surface = Face.make_surface_from_array_of_points(
            self._grid(), smoothing=(1.0, 1.0, 1.0), max_deg=8
        )
        self.assertGreater(surface.area, 0)


class TestFillet2DNoVertices(unittest.TestCase):
    def test_returns_self(self):
        face = Rectangle(10, 10).face()
        self.assertIs(face.fillet_2d(1, []), face)


class TestSurfaceHoles(unittest.TestCase):
    """Both hole-adding paths report an OCCT failure the same way."""

    def setUp(self):
        self.surface = Sphere(5).faces()[0]
        self.hole = Wire.make_circle(0.5, Plane(self.surface.location_at(0.5, 0.5)))

    @staticmethod
    def _failing_make_face():
        make_face_object = MagicMock()
        make_face_object.Face.side_effect = StdFail_NotDone("not done")
        return make_face_object

    def test_make_holes_reports_a_failure(self):
        with patch(
            "build123d.topology.two_d.BRepBuilderAPI_MakeFace",
            return_value=self._failing_make_face(),
        ):
            with self.assertRaisesRegex(RuntimeError, "Error adding interior hole"):
                self.surface.make_holes([self.hole])

    def test_add_surface_holes_reports_a_failure(self):
        with patch(
            "build123d.topology.two_d.BRepBuilderAPI_MakeFace",
            return_value=self._failing_make_face(),
        ):
            with self.assertRaisesRegex(RuntimeError, "Error adding interior hole"):
                Face._add_surface_holes(self.surface, [self.hole])


class TestShellValidation(unittest.TestCase):
    def test_rejects_an_empty_face(self):
        with self.assertRaisesRegex(ValueError, "Can't create a Shell from empty Face"):
            Shell(Face())

    def test_negate_rejects_an_empty_face(self):
        with self.assertRaisesRegex(ValueError, "Invalid Shape"):
            -Face()


if __name__ == "__main__":
    unittest.main()
