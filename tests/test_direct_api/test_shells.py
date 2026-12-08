"""
build123d imports

name: test_shells.py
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
import unittest

from build123d.build_enums import GeomType, Keep, SweepFrame
from build123d.geometry import Axis, Color, Plane, Pos, Rot, Vector
from build123d.objects_curve import JernArc, Polyline, Spline
from build123d.objects_sketch import Circle, Rectangle
from build123d.operations_generic import sweep
from build123d.topology import Compound, Edge, Face, Shell, SkipClean, Solid, Wire
from build123d.topology.history import ShapeHistory


class TestShells(unittest.TestCase):
    def test_shell_init(self):
        box_faces = Solid.make_box(1, 1, 1).faces()
        box_shell = Shell(box_faces)
        self.assertTrue(box_shell.is_valid)

    def test_shell_init_single_face(self):
        face = Solid.make_cone(1, 0, 2).faces().filter_by(GeomType.CONE).first
        shell = Shell(face)
        self.assertTrue(shell.is_valid)

    def test_shell_init_tolerance(self):
        # the lid sits 1e-5 above the box's sides: too far for the default
        # tolerance, within reach of a larger one
        faces = Solid.make_box(1, 1, 1).faces().sort_by(Axis.Z)
        faces = [*faces[:-1], faces[-1].moved(Pos(0, 0, 1e-5))]
        with self.assertRaises(ValueError):
            Shell(faces)
        with self.assertRaises(ValueError):
            Shell(faces, tolerance=1e-6)
        sewn = Shell(faces, tolerance=1e-4)
        self.assertTrue(sewn.is_manifold)
        self.assertTrue(Solid(sewn).is_valid)
        with self.assertRaises(ValueError):
            Shell(faces, tolerance=0)

    def test_center(self):
        box_faces = Solid.make_box(1, 1, 1).faces()
        box_shell = Shell(box_faces)
        self.assertAlmostEqual(box_shell.center(), (0.5, 0.5, 0.5), 5)

    def test_manifold_shell_volume(self):
        box_faces = Solid.make_box(1, 1, 1).faces()
        box_shell = Shell(box_faces)
        self.assertAlmostEqual(box_shell.volume, 1, 5)

    def test_nonmanifold_shell_volume(self):
        box_faces = Solid.make_box(1, 1, 1).faces()
        nm_shell = Shell(box_faces)
        nm_shell -= nm_shell.faces()[0]
        self.assertAlmostEqual(nm_shell.volume, 0, 5)

    def test_constructor(self):
        with self.assertRaises(TypeError):
            Shell(foo="bar")

        x_section = Rot(90) * Spline((0, -5), (-3, -2), (-2, 0), (-3, 2), (0, 5))
        surface = sweep(x_section, Circle(5).wire())
        single_face = Shell(surface.face())
        self.assertTrue(single_face.is_valid)
        single_face = Shell(surface.faces())
        self.assertTrue(single_face.is_valid)

    def test_sweep(self):
        path_c1 = JernArc((0, 0), (-1, 0), 1, 180)
        path_e = path_c1.edge()
        path_c2 = JernArc((0, 0), (-1, 0), 1, 180) + JernArc((0, 0), (1, 0), 2, -90)
        path_w = path_c2.wire()
        section_e = Circle(0.5).edge()
        section_c2 = Polyline((0, 0), (0.1, 0), (0.2, 0.1))
        section_w = section_c2.wire()

        sweep_e_w = Shell.sweep((path_w ^ 0) * section_e, path_w)
        sweep_w_e = Shell.sweep((path_e ^ 0) * section_w, path_e)
        sweep_w_w = Shell.sweep((path_w ^ 0) * section_w, path_w)
        sweep_c2_c1 = Shell.sweep((path_c1 ^ 0) * section_c2, path_c1)
        sweep_c2_c2 = Shell.sweep((path_c2 ^ 0) * section_c2, path_c2)

        self.assertEqual(len(sweep_e_w.faces()), 2)
        self.assertEqual(len(sweep_w_e.faces()), 2)
        self.assertEqual(len(sweep_c2_c1.faces()), 2)
        self.assertEqual(len(sweep_w_w.faces()), 3)  # 3 with clean, 4 without
        self.assertEqual(len(sweep_c2_c2.faces()), 3)  # 3 with clean, 4 without

    def test_sweep_tolerance(self):
        # A circle swept along a helix covers its circumference times the path length
        path = Edge.make_helix(5, 20, 10)
        profile = (path ^ 0) * Edge.make_circle(1)
        exact = 2 * math.pi * path.length
        self.assertAlmostEqual(Shell.sweep(profile, path).area, exact, 4)
        loose = Shell.sweep(profile, path, tolerance=1e-2)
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
                swept = Shell.sweep(profile, path, **orientation)
                self.assertAlmostEqual(swept.area, helicoid, 4)
        self.assertGreater(abs(Shell.sweep(profile, path).area - helicoid), 1)

        # A fixed frame keeps the profile parallel to itself
        arc = Edge.make_circle(10, start_angle=0, end_angle=60)
        for orientation in ({"normal": (0, 0, 1)}, {"frame": SweepFrame.FIXED}):
            with self.subTest(orientation=list(orientation)):
                fixed = Shell.sweep(profile, arc, **orientation)
                self.assertAlmostEqual(fixed.area, 20 * math.sin(math.radians(60)), 4)

    def test_sweep_support(self):
        # Round a cylinder on a path that climbs and falls, a line square to
        # the cylinder stays square to it: its far end keeps its distance
        # from the axis
        radius = 10
        cylinder = Face.extrude(
            Edge.make_circle(radius, Plane.XY.offset(-20)), Vector(0, 0, 40)
        )
        below = cylinder.split(Plane.XY.rotated((0, 30, 0)), keep=Keep.BOTTOM)
        path = below.edges().sort_by(Axis.Z)[-1]
        start = path @ 0
        spoke = Edge.make_line(start, start + Vector(start.X, start.Y, 0) * 0.2)

        def reach(swept: Shell) -> list[float]:
            rim = max(swept.edges(), key=lambda edge: edge.length)
            return [Vector((rim @ t).X, (rim @ t).Y).length for t in (0.1, 0.4, 0.8)]

        for distance in reach(Shell.sweep(spoke, path, support=below)):
            self.assertAlmostEqual(distance, radius + 2, 5)
        self.assertGreater(
            max(abs(d - radius - 2) for d in reach(Shell.sweep(spoke, path))), 0.1
        )
        with self.assertRaisesRegex(ValueError, "doesn't lie on support"):
            Shell.sweep(spoke, Edge.make_circle(radius), support=below)

    def test_sweep_multi(self):
        path = Edge.make_helix(5, 20, 10)
        start = Edge.make_line((10, 0, 0), (12, 0, 0))
        end = Edge.make_line((10, 0, 20), (14, 0, 20))
        axis = Edge.make_line((0, 0, 0), (0, 0, 20))
        for orientation in ({"frame": SweepFrame.FRENET}, {"guide": axis}):
            with self.subTest(orientation=list(orientation)):
                swept = Shell.sweep_multi([start, end], path, **orientation)
                self.assertIsInstance(swept, Shell)
                self.assertEqual(len(swept.faces()), 1)
                widest = swept.edges().sort_by(Axis.Z)[-1]
                self.assertAlmostEqual(widest.length, 4, 5)
                # wider than the start all the way round, narrower than the end
                self.assertTrue(554.4 < swept.area < 1150.6)

    def test_make_loft_is_deprecated(self):
        """Shell.make_loft still works, as Shell.loft, but warns."""
        sections = [Wire.make_circle(3, Plane((0, 0, 2))), Wire.make_circle(3)]
        with self.assertWarnsRegex(DeprecationWarning, "use Shell.loft"):
            old = Shell.make_loft(sections)
        self.assertIsInstance(old, Shell)
        self.assertAlmostEqual(old.area, Shell.loft(sections).area, 5)

    def test_loft(self):
        r = 3
        h = 2
        loft = Shell.loft([Wire.make_circle(r, Plane((0, 0, h))), Wire.make_circle(r)])
        self.assertEqual(loft.volume, 0, "A shell has no volume")
        cylinder_area = 2 * math.pi * r * h
        self.assertAlmostEqual(loft.area, cylinder_area)

    def test_thicken(self):
        rect = Wire.make_rect(10, 5)
        shell: Shell = Shell.extrude(rect, Vector(0, 0, 3))
        thick = Solid.thicken(shell, 1)

        self.assertEqual(isinstance(thick, Solid), True)
        inner_vol = 3 * 10 * 5
        outer_vol = 3 * 12 * 7
        self.assertAlmostEqual(thick.volume, outer_vol - inner_vol)

    def test_location_at(self):
        shell = Solid.make_cylinder(1, 2).shell()
        top_center = shell.location_at((0, 0, 2))
        self.assertAlmostEqual(top_center.position, (0, 0, 2), 5)
        self.assertAlmostEqual(top_center.z_axis.direction, (0, 0, 1), 5)
        self.assertAlmostEqual(top_center.x_axis.direction, (1, 0, 0), 5)

    def test_bends_and_flats(self):
        """A shell made of planes and cylinders splits into the two, which is
        how a sheet metal part reads: flats joined by bends."""
        tube = Solid.make_cylinder(5, 10)
        shell = Shell(tube.faces())
        self.assertEqual(len(shell.bends()), 1)
        self.assertEqual(len(shell.flats()), 2)
        self.assertEqual(shell.bends(), shell.faces().filter_by(GeomType.CYLINDER))
        self.assertEqual(shell.flats(), shell.faces().filter_by(GeomType.PLANE))
        self.assertEqual(len(shell.bends()) + len(shell.flats()), len(shell.faces()))

    def test_bends_and_flats_ignore_other_surfaces(self):
        sphere = Shell(Solid.make_sphere(5).faces())
        self.assertEqual(len(sphere.bends()), 0)
        self.assertEqual(len(sphere.flats()), 0)


class TestShellAdd(unittest.TestCase):
    """Sewing behavior of the + operator when a Shell is involved"""

    def setUp(self):
        # A 20 x 20 base in the XY plane and a wall standing on its x=10 edge
        self.base = Rectangle(20, 20).face()
        self.wall = Face.extrude(Edge.make_line((10, -10, 0), (10, 10, 0)), (0, 0, 10))

    def assertSewn(self, result, face_count):
        """The result is one connected Shell with the expected faces"""
        self.assertIsInstance(result, Shell)
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.shells()), 1)
        self.assertEqual(len(result.faces()), face_count)

    def test_shell_plus_face(self):
        self.assertSewn(Shell([self.base]) + self.wall, 2)

    def test_face_plus_shell(self):
        self.assertSewn(self.wall + Shell([self.base]), 2)

    def test_shell_plus_shell(self):
        self.assertSewn(Shell([self.base]) + Shell([self.wall]), 2)

    def test_shell_plus_sketch(self):
        """Sketch objects contribute their faces, so shell += Rectangle works"""
        wall = Plane(origin=(10, 0, 5), z_dir=(1, 0, 0), x_dir=(0, 1, 0)) * Rectangle(
            20, 10
        )
        self.assertSewn(Shell([self.base]) + wall, 2)

    def test_shell_plus_iterable(self):
        far_wall = Face.extrude(Edge.make_line((-10, -10, 0), (-10, 10, 0)), (0, 0, 10))
        self.assertSewn(Shell([self.base]) + [self.wall, far_wall], 3)

    def test_augmented_assignment(self):
        shell = Shell()
        for face in (self.base, self.wall):
            shell += face
        self.assertSewn(shell, 2)

    def test_empty_shell_operands(self):
        self.assertSewn(Shell() + self.base, 1)
        self.assertSewn(Shell([self.base]) + None, 1)
        self.assertSewn(sum([self.base, self.wall], Shell()), 2)

    def test_area_preserved(self):
        self.assertAlmostEqual((Shell([self.base]) + self.wall).area, 600, 5)

    def test_coplanar_faces_merge_when_cleaned(self):
        """clean() removes the seam between coplanar faces, as BuildSheet does"""
        left = Rectangle(10, 10).face()
        right = (Pos(10, 0, 0) * Rectangle(10, 10)).face()
        self.assertSewn(Shell([left]) + right, 1)
        with SkipClean():
            self.assertSewn(Shell([left]) + right, 2)

    def test_disjoint_faces_raise(self):
        """Silently returning a Compound would make the result type depend on
        the geometry, so an unsewable operand is an error"""
        far = (Pos(80, 0, 0) * Rectangle(5, 5)).face()
        with self.assertRaises(ValueError):
            Shell([self.base]) + far
        with self.assertRaises(ValueError):
            self.base + Shell([far])

    def test_non_manifold_raises(self):
        """Three faces meeting on one edge can't sew"""
        below = Face.extrude(Edge.make_line((10, -10, 0), (10, 10, 0)), (0, 0, -10))
        with self.assertRaises(ValueError):
            Shell([self.base, self.wall]) + below

    def test_result_is_always_a_shell(self):
        """Adding to a Shell either yields a Shell or raises, never a Compound"""
        chained = (Shell([self.base]) + self.wall) + Face.extrude(
            Edge.make_line((-10, -10, 0), (-10, 10, 0)), (0, 0, 10)
        )
        self.assertSewn(chained, 3)

    def test_attributes_carried_to_result(self):
        shell = Shell([self.base])
        shell.label = "sheet"
        shell.color = Color("red")
        result = shell + self.wall
        self.assertEqual(result.label, "sheet")
        self.assertIsNotNone(result.color)

    def test_the_sewing_is_recorded(self):
        """The result carries the record of the sewing, as a fuse does, so a
        face the shell already had is not taken for a new one"""
        shell = Shell([self.base])
        for skip_clean in (False, True):
            with self.subTest(skip_clean=skip_clean):
                if skip_clean:
                    with SkipClean():
                        result = shell + self.wall
                else:
                    result = shell + self.wall
                record = ShapeHistory.of(result)
                self.assertIsNotNone(record)
                self.assertEqual(len(result.faces()), 2)
                # nothing is new: both faces were inputs
                self.assertFalse(any(record.is_new(f.wrapped) for f in result.faces()))
                # and only the face that was brought in is last
                last = [f for f in result.faces() if record.is_last(f.wrapped)]
                self.assertEqual(len(last), 1)
                self.assertAlmostEqual(last[0].area, self.wall.area, 5)

    def test_mismatched_dimensions_raise(self):
        with self.assertRaises(ValueError):
            Shell([self.base]) + Edge.make_line((0, 0, 0), (1, 0, 0))
        with self.assertRaises(ValueError):
            Shell([self.base]) + Solid.make_box(1, 1, 1)

    def test_faces_without_a_shell_are_unchanged(self):
        """Sketch algebra keeps fusing: no Shell operand means no sewing"""
        left = Rectangle(10, 10).face()
        overlapping = (Pos(3, 0, 0) * Rectangle(10, 10)).face()
        self.assertIsInstance(left + overlapping, Face)
        self.assertNotIsInstance(self.base + self.wall, Shell)

    def test_sketch_on_the_left_is_unchanged(self):
        """A Sketch keeps its own operator, so its type never changes"""
        wall = Plane(origin=(10, 0, 5), z_dir=(1, 0, 0), x_dir=(0, 1, 0)) * Rectangle(
            20, 10
        )
        result = wall + Shell([self.base])
        self.assertIsInstance(result, Compound)
        self.assertNotIsInstance(result, Shell)


if __name__ == "__main__":
    unittest.main()
