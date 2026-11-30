"""

build123d BuildPart tests

name: build_part_tests.py
by:   Gumyr
date: July 28th 2022

desc: Unit tests for the build123d build_part module

license:

    Copyright 2022 Gumyr

    Licensed under the Apache License, Version 2.0 (the "License");
    you may not use this file except in compliance with the License.
    You may obtain a copy of the License at

        http://www.apache.org/licenses/LICENSE-2.0

    Unless required by applicable law or agreed to in writing, software
    distributed under the License is distributed on an "AS IS" BASIS,
    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
    See the License for the specific language governing permissions and
    limitations under the License.

"""

import unittest
from abc import ABC, abstractmethod
from math import pi, radians, sin, sqrt, tan
from unittest.mock import MagicMock, patch, PropertyMock

from build123d import *
from build123d import LocationList
from build123d.topology import Shape


def _assertTupleAlmostEquals(self, expected, actual, places, msg=None):
    """Check Tuples"""
    for i, j in zip(actual, expected):
        self.assertAlmostEqual(i, j, places, msg=msg)


unittest.TestCase.assertTupleAlmostEquals = _assertTupleAlmostEquals


class NestedPart(BasePartObject):
    """Composite part used to verify nested BasePartObject isolation."""

    def __init__(self, mode=Mode.ADD, fail=False):
        self.caller_seen = BuildPart._get_context(log=False)
        with BuildPart() as internal_builder:
            self.child = Box(2, 2, 2)
            self.builder_after_child = BuildPart._get_context(log=False)
        self.internal_builder = internal_builder
        if fail:
            raise RuntimeError("nested part failure")
        super().__init__(internal_builder.part, mode=mode)
        self.finished = True

    def _publish_to_context(self, construction):
        assert self.finished
        super()._publish_to_context(construction)


class AbstractPart(ABC, BasePartObject):
    """Exercise ABCMeta compatibility with BaseObjectMeta."""

    @abstractmethod
    def part_kind(self):
        """Identify the concrete part type."""


class ConcretePart(AbstractPart):
    def __init__(self):
        super().__init__(Solid.make_box(1, 1, 1))

    def part_kind(self):
        return "concrete"


class JointedPart(BasePartObject):
    """Custom part with joints created before BasePartObject initialization."""

    def __init__(self, part, rotation=(0, 0, 0), align=None):
        RigidJoint("rigid", part, Location((0, 0, -1)))
        RevoluteJoint("revolute", part, Axis.Z)
        super().__init__(part, rotation=rotation, align=align)


class TestAlign(unittest.TestCase):
    def test_align(self):
        with BuildPart() as max:
            Box(1, 1, 1, align=(Align.MIN, Align.CENTER, Align.MAX))
        bbox = max.part.bounding_box()
        self.assertGreaterEqual(bbox.min.X, 0)
        self.assertLessEqual(bbox.max.X, 1)
        self.assertGreaterEqual(bbox.min.Y, -0.5)
        self.assertLessEqual(bbox.max.Y, 0.5)
        self.assertGreaterEqual(bbox.min.Z, -1)
        self.assertLessEqual(bbox.max.Z, 0)


class TestBasePartObjectFirewall(unittest.TestCase):
    def test_abstract_base_compatibility(self):
        with BuildPart() as builder:
            part = ConcretePart()

        self.assertEqual(part.part_kind(), "concrete")
        self.assertAlmostEqual(builder.part.volume, 1)

    def test_nested_part_publication(self):
        with BuildPart() as outer_builder:
            with Locations((5, 0, 0)):
                nested = NestedPart()

        self.assertIsNone(nested.caller_seen)
        self.assertIs(nested.builder_after_child, nested.internal_builder)
        self.assertAlmostEqual(nested.internal_builder.part.volume, 8)
        self.assertAlmostEqual(outer_builder.part.volume, 8)
        self.assertAlmostEqual(outer_builder.part.center().X, 5)
        self.assertEqual(len(outer_builder.solids()), 1)

    def test_caller_locations_do_not_replicate_nested_parts(self):
        with BuildPart() as outer_builder:
            with Locations((-5, 0, 0), (5, 0, 0)):
                nested = NestedPart()

        self.assertAlmostEqual(nested.internal_builder.part.volume, 8)
        self.assertEqual(len(outer_builder.solids()), 2)
        self.assertEqual(
            [solid.center().X for solid in outer_builder.solids().sort_by(Axis.X)],
            [-5, 5],
        )

    def test_private_part_not_published(self):
        with BuildPart() as outer_builder:
            Box(1, 1, 1)
            NestedPart(mode=Mode.PRIVATE)

        self.assertAlmostEqual(outer_builder.part.volume, 1)

    def test_failed_part_not_published(self):
        with BuildPart() as outer_builder:
            Box(1, 1, 1)
            with self.assertRaisesRegex(RuntimeError, "nested part failure"):
                NestedPart(fail=True)

        self.assertAlmostEqual(outer_builder.part.volume, 1)

    def test_inherited_joints_are_reparented(self):
        custom_part = JointedPart(Cylinder(2, 2))

        self.assertIs(custom_part.joints["rigid"].parent, custom_part)
        self.assertIs(custom_part.joints["revolute"].parent, custom_part)

        target = Box(1, 1, 1)
        RigidJoint("target", target, Location((10, 0, 0)))
        target.joints["target"].attach(custom_part.joints["rigid"])
        self.assertTupleAlmostEquals((10, 0, 1), custom_part.location.position, 5)

    def test_inherited_joints_follow_bare_solid_alignment(self):
        custom_part = JointedPart(
            Solid.make_box(2, 4, 6),
            align=(Align.CENTER, Align.CENTER, Align.CENTER),
        )

        self.assertIs(custom_part.joints["rigid"].parent, custom_part)
        self.assertTupleAlmostEquals(
            (-1, -2, -4), custom_part.joints["rigid"].location.position, 5
        )

    def test_inherited_joints_follow_bare_solid_rotation(self):
        part = Solid.make_cylinder(2, 2, Plane(origin=(0, 0, -1)))
        custom_part = JointedPart(part, rotation=(0, 90, 0))

        self.assertIs(custom_part.joints["rigid"].parent, custom_part)
        self.assertTupleAlmostEquals(
            (-1, 0, 0), custom_part.joints["rigid"].location.position, 5
        )
        self.assertTupleAlmostEquals(
            (1, 0, 0), custom_part.joints["revolute"].relative_axis.direction, 5
        )


class TestMakeBrakeFormed(unittest.TestCase):
    def test_make_brake_formed_is_deprecated(self):
        outline = Polyline((0, 0), (5, 0), (5, 5))
        with self.assertWarnsRegex(DeprecationWarning, "use BuildSheet"):
            make_brake_formed(thickness=0.5, station_widths=1, line=outline)

    def test_make_brake_formed(self):
        with BuildPart() as bp:
            with BuildLine() as bl:
                Polyline((0, 0), (5, 6), (10, 1))
                fillet(bl.vertices(), 1)
            make_brake_formed(thickness=0.5, station_widths=[1, 2, 3, 4])
        self.assertTrue(bp.part.volume > 0)
        self.assertAlmostEqual(bp.part.bounding_box().max.Z, 4, 2)
        self.assertEqual(len(bp.faces().filter_by(GeomType.PLANE, reverse=True)), 3)

        outline = FilletPolyline((0, 0), (5, 6), (10, 1), radius=1)
        sheet_metal = make_brake_formed(thickness=0.5, station_widths=1, line=outline)
        self.assertAlmostEqual(sheet_metal.bounding_box().max.Z, 1, 2)

    def test_curve_line(self):
        with BuildLine() as bl:
            FilletPolyline((0, 0), (5, 6), (10, 1), radius=1)
        sheet_metal = make_brake_formed(thickness=0.5, station_widths=1, line=bl.line)
        self.assertGreater(sheet_metal.volume, 0)

    def test_single_section(self):
        arc = Edge.make_circle(5, start_angle=0, end_angle=60)
        sheet_metal = make_brake_formed(thickness=0.5, station_widths=1, line=arc)
        self.assertGreater(sheet_metal.volume, 0)

    def test_invalid_line_type(self):
        with self.assertRaisesRegex(ValueError, "either a Curve, Edge or Wire"):
            make_brake_formed(thickness=0.5, station_widths=1, line=Vertex(0, 0, 0))

    def test_no_line(self):
        with self.assertRaisesRegex(ValueError, "A line must be provided"):
            make_brake_formed(thickness=0.5, station_widths=1)

    def test_unsuitable_line(self):
        outline = FilletPolyline((0, 0), (5, 6), (10, 1), radius=1)
        with patch(
            "build123d.operations_part.Plane", side_effect=ValueError("not planar")
        ):
            with self.assertRaisesRegex(ValueError, "line not suitable"):
                make_brake_formed(thickness=0.5, station_widths=1, line=outline)

    def test_invalid_station_widths_type(self):
        outline = FilletPolyline((0, 0), (5, 6), (10, 1), radius=1)
        with self.assertRaisesRegex(TypeError, "single number or an iterable"):
            make_brake_formed(thickness=0.5, station_widths=object(), line=outline)

    def test_wrong_number_of_station_widths(self):
        outline = FilletPolyline((0, 0), (5, 6), (10, 1), radius=1)
        with self.assertRaisesRegex(ValueError, r"# vertices in line \(4\)"):
            make_brake_formed(thickness=0.5, station_widths=[1, 2], line=outline)


class TestPartOperationDraft(unittest.TestCase):

    def setUp(self):
        self.box = Box(10, 10, 10).solid()
        self.sides = self.box.faces().filter_by(Axis.Z, reverse=True)
        self.bottom_face = self.box.faces().sort_by(Axis.Z)[0]
        self.neutral_plane = Plane(self.bottom_face)

    def test_successful_draft(self):
        """Test that a draft operation completes successfully"""
        result = draft(self.sides, self.neutral_plane, 5)
        self.assertIsInstance(result, Part)
        self.assertLess(self.box.volume, result.volume)

        with BuildPart() as draft_box:
            Box(10, 10, 10)
            draft(
                draft_box.faces().filter_by(Axis.Z, reverse=True),
                Plane.XY.offset(-5),
                5,
            )
        self.assertLess(draft_box.part.volume, 1000)

    def test_invalid_face_type(self):
        """Test that a ValueError is raised for unsupported face types"""
        torus = Torus(5, 1).solid()
        with self.assertRaises(ValueError) as cm:
            draft([torus.faces()[0]], self.neutral_plane, 5)

    def test_faces_from_multiple_solids(self):
        """Test that using faces from different solids raises an error"""
        box2 = Box(5, 5, 5).solid()
        mixed = [self.sides[0], box2.faces()[0]]
        with self.assertRaises(ValueError) as cm:
            draft(mixed, self.neutral_plane, 5)
        self.assertIn("same topological parent", str(cm.exception))

    def test_faces_from_multiple_parts(self):
        """Test that using faces from different solids raises an error"""
        box2 = Box(5, 5, 5).solid()
        part: Part = Part() + [self.box, Pos(X=10) * box2]
        mixed = [part.faces().sort_by(Axis.X)[0], part.faces().sort_by(Axis.X)[-1]]
        with self.assertRaises(ValueError) as cm:
            draft(mixed, self.neutral_plane, 5)

    def test_bad_draft_faces(self):
        with self.assertRaises(DraftAngleError):
            draft(self.bottom_face, self.neutral_plane, 10)

    @patch("build123d.topology.three_d.BRepOffsetAPI_DraftAngle")
    def test_draftangleerror_from_solid_draft(self, mock_draft_angle):
        """Simulate a failure in AddDone and catch DraftAngleError"""
        mock_builder = MagicMock()
        mock_builder.AddDone.return_value = False
        mock_builder.ProblematicShape.return_value = "ShapeX"
        mock_draft_angle.return_value = mock_builder

        with self.assertRaises(DraftAngleError) as cm:
            draft(self.sides, self.neutral_plane, 5)


class TestBuildPart(unittest.TestCase):
    """Test the BuildPart Builder derived class"""

    def test_obj_name(self):
        with BuildPart() as test:
            pass
        self.assertEqual(test._obj_name, "part")

    def test_invalid_add_to_context_input(self):
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                test._add_to_context(*[4, 4])

    def test_select_vertices(self):
        """Test vertices()"""
        with BuildPart() as test:
            Box(10, 10, 10)
            self.assertEqual(len(test.vertices()), 8)
            Box(5, 5, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        self.assertEqual(len(test.vertices(Select.LAST)), 8)

    def test_select_edges(self):
        """Test edges()"""
        with BuildPart() as test:
            Box(10, 10, 10)
            self.assertEqual(len(test.edges()), 12)
            Box(5, 5, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        self.assertEqual(len(test.edges(Select.LAST)), 12)

    def test_select_faces(self):
        """Test faces()"""
        with BuildPart() as test:
            Box(10, 10, 10)
            self.assertEqual(len(test.faces()), 6)
            with BuildSketch(test.faces().filter_by(Axis.Z)[-1]):
                Rectangle(5, 5)
            extrude(amount=5)
        self.assertEqual(len(test.faces()), 11)
        # the extrusion's five exposed faces; the box top it merged into was
        # only rebuilt, so it is not part of the last operation
        self.assertEqual(len(test.faces(Select.LAST)), 5)

    def test_select_solids(self):
        """Test faces()"""
        with BuildPart() as test:
            for i in [5, 10]:
                with Locations((3 * i, 0, 0)):
                    Box(10, 10, i)
            Box(20, 5, 5)
        self.assertEqual(len(test.solids()), 2)
        self.assertEqual(len(test.solids(Select.LAST)), 1)

    def test_mode_add_multiple(self):
        with BuildPart() as test:
            with PolarLocations(30, 5):
                Box(20, 20, 20)
        self.assertAlmostEqual(len(test.solids()), 5)

    def test_mode_subtract(self):
        with BuildPart() as test:
            Box(20, 20, 20)
            Sphere(10, mode=Mode.SUBTRACT)
        self.assertTrue(isinstance(test._obj, Compound))
        self.assertAlmostEqual(test.part.volume, 8000 - (4000 / 3) * pi, 5)

    def test_mode_intersect(self):
        """Note that a negative volume is created"""
        with BuildPart() as test:
            Box(20, 20, 20)
            Sphere(10, mode=Mode.INTERSECT)
        self.assertAlmostEqual(abs(test.part.volume), (4000 / 3) * pi, 5)

    def test_mode_replace(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            Sphere(10, mode=Mode.REPLACE)
        self.assertAlmostEqual(test.part.volume, (4000 / 3) * pi, 5)

    def test_add_pending_faces(self):
        with BuildPart() as test:
            Box(100, 100, 100)
            with BuildSketch(*test.faces()):
                with PolarLocations(10, 5):
                    Circle(2)
        self.assertEqual(len(test.pending_faces), 30)
        # self.assertEqual(sum([len(s.faces()) for s in test.pending_faces]), 30)

    def test_add_pending_edges(self):
        with BuildPart() as test:
            Box(100, 100, 100)
            with BuildLine():
                CenterArc((0, 0), 5, 0, 180)
        self.assertEqual(len(test.pending_edges), 1)

    def test_add_pending_location_count(self):
        with BuildPart() as test:
            with PolarLocations(30, 5):
                self.assertEqual(len(LocationList._get_context().locations), 5)

    def test_named_plane(self):
        with BuildPart(Plane.YZ) as test:
            self.assertTupleAlmostEquals(
                Plane.XY.z_dir,
                (0, 0, 1),
                5,
            )
            self.assertTupleAlmostEquals(
                Plane(test.output_placements[0]).z_dir, (1, 0, 0), 5
            )

    def test_part_transfer_on_exit(self):
        with BuildPart(Plane.XY) as test:
            Box(1, 1, 1)
            with BuildPart(Plane.XY.offset(1)):
                Box(1, 1, 1)
        self.assertAlmostEqual(test.part.volume, 2, 5)


class TestBuildPartExceptions(unittest.TestCase):
    """Test exception handling"""

    def test_invalid_subtract(self):
        with self.assertRaises(RuntimeError):
            with BuildPart():
                Sphere(10, mode=Mode.SUBTRACT)

    def test_invalid_intersect(self):
        with self.assertRaises(RuntimeError):
            with BuildPart():
                Sphere(10, mode=Mode.INTERSECT)


class TestCounterBoreHole(unittest.TestCase):
    def test_fixed_depth(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                CounterBoreHole(2, 3, 1, 5)
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 4 * pi - 9 * pi, 5)

    def test_through_hole(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                CounterBoreHole(2, 3, 1)
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 9 * pi - 9 * pi, 5)

    def test_through_hole_offset_part(self):
        with BuildPart() as test:
            with Locations((0, 0, -100)):
                Box(10, 10, 10)
            CounterBoreHole(2, 3, 1)

        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 10 * pi, 5)

    def test_point_angle(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                CounterBoreHole(2, 3, 1, 5, point_angle=90)
        # a 90 degree point on a radius 2 hole is a cone of height 2
        point = pi * 2**2 * 2 / 3
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 4 * pi - 9 * pi - point, 5)
        cone = test.faces().filter_by(GeomType.CONE)[0]
        self.assertAlmostEqual(cone.bounding_box().min.Z, -2, 5)


class TestCounterSinkHole(unittest.TestCase):
    def test_fixed_depth(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                CounterSinkHole(2, 4, 5)
        self.assertLess(test.part.volume, 1000, 5)
        self.assertGreater(test.part.volume, 1000 - 16 * 5 * pi, 5)

    def test_through_hole(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                CounterSinkHole(2, 4)
        self.assertLess(test.part.volume, 1000, 5)
        self.assertGreater(test.part.volume, 1000 - 16 * 10 * pi, 5)

    def test_through_hole_offset_part(self):
        with BuildPart() as test:
            with Locations((0, 0, -100)):
                Box(10, 10, 10)
            CounterSinkHole(2, 4)

        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 10 * pi, 5)

    def test_point_angle(self):
        volumes = []
        for point_angle in (None, 90):
            with BuildPart() as test:
                Box(10, 10, 10)
                with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                    CounterSinkHole(2, 4, 5, point_angle=point_angle)
            volumes.append(test.part.volume)
        self.assertAlmostEqual(volumes[0] - volumes[1], pi * 2**2 * 2 / 3, 5)


class TestCylinder(unittest.TestCase):
    def test_simple_cylinder(self):
        with BuildPart() as test:
            Cylinder(2, 10)
        self.assertAlmostEqual(test.part.volume, pi * 2**2 * 10, 5)


class TestExtrude(unittest.TestCase):
    def test_no_faces(self):
        with self.assertRaises(ValueError):
            with BuildPart():
                extrude(amount=1)

    def test_extrude_with_face_input(self):
        with BuildPart() as test:
            with BuildSketch() as f:
                Rectangle(5, 5)
            extrude(*f.sketch.faces(), amount=2.5, both=True)
        self.assertAlmostEqual(test.part.volume, 125, 5)

    def test_extrude_both(self):
        with BuildPart() as test:
            with BuildSketch():
                Rectangle(5, 5)
            extrude(amount=2.5, both=True)
        self.assertAlmostEqual(test.part.volume, 125, 5)

    def test_extrude_until(self):
        with BuildPart() as test:
            Box(10, 10, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
            scale(by=(0.8, 0.8, 0.8), mode=Mode.SUBTRACT)
            with BuildSketch():
                Rectangle(1, 1)
            extrude(until=Until.NEXT)
        self.assertAlmostEqual(test.part.volume, 10**3 - 8**3 + 1**2 * 8, 5)

    def test_extrude_through_all_builder(self):
        # A through slot cut from the top face survives a change of thickness
        for thickness in (5, 12):
            with BuildPart() as plate:
                Box(100, 60, thickness)
                with BuildSketch(plate.faces().sort_by(Axis.Z)[-1]):
                    Rectangle(30, 8)
                extrude(until=Until.THROUGH_ALL, mode=Mode.SUBTRACT)
            self.assertAlmostEqual(
                plate.part.volume, (100 * 60 - 30 * 8) * thickness, 5
            )
            # The slot is open on the bottom face as well as the top
            self.assertEqual(len(plate.faces().filter_by(Axis.Z)), 2)
            for face in plate.faces().filter_by(Axis.Z):
                self.assertEqual(len(face.inner_wires()), 1)

    def test_extrude_through_all_algebra(self):
        plate = Box(100, 60, 10)
        slot = extrude(
            Plane.XY.offset(5) * Rectangle(30, 8),
            dir=(0, 0, -1),
            until=Until.THROUGH_ALL,
            target=plate,
        )
        # The cutter is bounded by the target, not by an arbitrary length
        self.assertAlmostEqual(slot.volume, 30 * 8 * 10, 5)
        self.assertAlmostEqual(slot.bounding_box().min.Z, -5, 5)
        self.assertAlmostEqual((plate - slot).volume, (100 * 60 - 30 * 8) * 10, 5)

    def test_extrude_through_all_both(self):
        # A sketch inside the part cuts through in both directions
        with BuildPart() as block:
            Box(20, 20, 20)
            with BuildSketch(Plane.XY.offset(3)):
                Circle(2)
            extrude(until=Until.THROUGH_ALL, both=True, mode=Mode.SUBTRACT)
        self.assertAlmostEqual(block.part.volume, 20**3 - pi * 2**2 * 20, 3)

    def test_extrude_through_all_ends_with_the_target(self):
        # Through all of a target that steps down: the extrusion goes to the
        # far side of the deepest part, not just the nearest surface
        target = Box(10, 10, 10, align=Align.MIN) + Pos(0, 0, -10) * Box(
            10, 10, 10, align=Align.MIN
        )
        cut = extrude(
            Plane.XY.offset(10) * Pos(5, 5) * Rectangle(2, 2),
            dir=(0, 0, -1),
            until=Until.THROUGH_ALL,
            target=target,
        )
        self.assertAlmostEqual(cut.bounding_box().min.Z, -10, 5)

    def test_extrude_through_all_stepped(self):
        # A sketch on a low face, beside a taller boss: the extrusion faces
        # into air, so it goes into the material instead of cutting nothing
        with BuildPart() as stepped:
            Box(40, 20, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
            with Locations((15, 0, 10)):
                Box(10, 20, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
            with BuildSketch(Plane.XY.offset(10)):
                with Locations((-10, 0)):
                    Rectangle(4, 4)
            extrude(until=Until.THROUGH_ALL, mode=Mode.SUBTRACT)
        self.assertAlmostEqual(
            stepped.part.volume, 40 * 20 * 10 + 10 * 20 * 10 - 4 * 4 * 10, 5
        )

    def test_extrude_through_all_profile_extent(self):
        # A tilted profile: the trailing edge reaches the far side too
        plate = Box(40, 40, 10)
        tilted = Plane((0, 0, 8), z_dir=(0, 1, 1)) * Rectangle(6, 6)
        cut = extrude(tilted, dir=(0, 0, -1), until=Until.THROUGH_ALL, target=plate)
        # The far end of the prism is the profile moved down: its highest
        # point, from the profile's trailing edge, is at the bottom of the plate
        far_end = cut.faces().sort_by(Axis.Z)[0]
        self.assertAlmostEqual(far_end.bounding_box().max.Z, -5, 5)
        self.assertEqual(len((plate - cut).faces().filter_by(Axis.Z)), 2)

    def test_extrude_through_all_taper(self):
        plate = Box(40, 40, 10)
        cut = extrude(
            Plane.XY.offset(5) * Rectangle(10, 10),
            dir=(0, 0, -1),
            until=Until.THROUGH_ALL,
            target=plate,
            taper=5,
        )
        self.assertAlmostEqual(cut.bounding_box().min.Z, -5, 5)
        self.assertLess(cut.volume, 10 * 10 * 10)

    def test_extrude_through_all_misses(self):
        plate = Box(10, 10, 10)
        # Beside the target
        with self.assertRaises(ValueError):
            extrude(
                Pos(50, 0) * Rectangle(2, 2),
                until=Until.THROUGH_ALL,
                target=plate,
            )
        # Pointing away from the target
        with self.assertRaises(ValueError):
            extrude(
                Plane.XY.offset(20) * Rectangle(2, 2),
                until=Until.THROUGH_ALL,
                target=plate,
            )

    def test_extrude_until2(self):
        target = Box(10, 5, 5) - Pos(X=2.5) * Cylinder(0.5, 5)
        pln = Plane((7, 0, 7), z_dir=(-1, 0, -1))
        profile = (pln * Circle(1)).face()
        extrusion = extrude(profile, dir=pln.z_dir, until=Until.NEXT, target=target)
        self.assertLess(extrusion.bounding_box().min.Z, 2.5)

    def test_extrude_until3(self):
        with BuildPart() as p:
            with BuildSketch(Plane.XZ):
                Rectangle(8, 8, align=Align.MIN)
                with Locations((1, 1)):
                    Rectangle(7, 7, align=Align.MIN, mode=Mode.SUBTRACT)
            extrude(amount=2, both=True)
            with BuildSketch(
                Plane((-2, 0, -2), x_dir=(0, 1, 0), z_dir=(1, 0, 1))
            ) as profile:
                Rectangle(4, 1)
            extrude(until=Until.NEXT)

        self.assertAlmostEqual(p.part.volume, 72.313, 2)

    def test_extrude_until_from_a_face_of_the_target(self):
        """A sketch drawn on a face of the target extrudes into it, to the
        far side of the material, a cavity's underside here. The face the
        sketch lies in is no surface to stop at, so NEXT reaches the same
        place as LAST"""
        with BuildPart() as body:
            with BuildSketch(Plane.YZ.offset(-10)):
                Rectangle(20, 10, align=(Align.CENTER, Align.MIN))
                with Locations((0, 1)):
                    Circle(6, align=(Align.CENTER, Align.MIN), mode=Mode.SUBTRACT)
            extrude(amount=20)
            with BuildSketch(Plane.XY.offset(0)) as cross:
                RectangleRounded(10, 3, 1, rotation=0)
                RectangleRounded(10, 3, 1, rotation=90)
            rib = extrude(until=Until.LAST, mode=Mode.PRIVATE)
            self.assertTrue(rib.is_valid)
            self.assertAlmostEqual(rib.bounding_box().min.Z, 0, 6)
            self.assertAlmostEqual(rib.bounding_box().max.Z, 7 - sqrt(36 - 25), 4)
            self.assertAlmostEqual(rib.volume, 72.302, 2)
            nearest = extrude(cross.sketch, until=Until.NEXT, mode=Mode.PRIVATE)
            self.assertAlmostEqual(nearest.volume, rib.volume, 5)

    def test_extrude_until_from_a_face_and_into_a_step(self):
        """A profile partly on a face of the target and partly inside the
        material beyond the face's end reaches the surface ahead of it across
        its whole width; the material it starts inside only divides the result
        where the extrusion leaves it"""
        bar = Box(3.5, 74, 15, align=(Align.MIN, Align.MAX, Align.CENTER))
        step = Pos(0, -74, 0) * Box(
            10, 6, 15, align=(Align.MIN, Align.MAX, Align.CENTER)
        )
        wall = Pos(12, -40, 0) * Box(
            3, 40, 15, align=(Align.MIN, Align.MAX, Align.CENTER)
        )
        target = bar + step + wall
        # 16 of the 18 on the bar's face, 2 inside the step beyond its end
        profile = Plane((3.5, -67, 0), x_dir=(0, 0, 1), z_dir=(1, 0, 0)) * Rectangle(
            14.99, 18
        )
        nearest = extrude(profile, until=Until.NEXT, dir=(1, 0, 0), target=target)
        # the whole profile to the wall at x=12, 8.5 ahead of it
        self.assertAlmostEqual(nearest.volume, 18 * 14.99 * 8.5, 3)
        self.assertTrue(nearest.is_valid)
        boss = target + nearest
        self.assertTrue(boss.is_valid)
        # what the step already held, 2 wide and 6.5 deep, adds nothing
        self.assertAlmostEqual(
            boss.volume, target.volume + 18 * 14.99 * 8.5 - 2 * 14.99 * 6.5, 3
        )

        last = extrude(profile, until=Until.LAST, dir=(1, 0, 0), target=target)
        self.assertAlmostEqual(last.volume, 18 * 14.99 * 11.5, 3)
        self.assertTrue(last.is_valid)

    def test_extrude_until_from_inside_the_material(self):
        """A profile inside the target stops where the extrusion leaves the
        material, at a face looking away from it"""
        block = Box(20, 20, 20)
        buried = Pos(Z=-5) * Circle(2)
        column = extrude(buried, until=Until.NEXT, dir=(0, 0, 1), target=block)
        self.assertAlmostEqual(column.volume, pi * 4 * 15, 4)
        self.assertAlmostEqual(column.bounding_box().max.Z, 10, 5)

        hollow = Box(20, 20, 20) - Box(16, 16, 16)
        in_the_floor = Pos(Z=-9) * Circle(2)
        for until, top in ((Until.NEXT, -8), (Until.LAST, 10)):
            with self.subTest(until=until):
                column = extrude(
                    in_the_floor, until=until, dir=(0, 0, 1), target=hollow
                )
                self.assertAlmostEqual(column.bounding_box().max.Z, top, 5)
        in_the_cavity = Circle(2)
        column = extrude(in_the_cavity, until=Until.NEXT, dir=(0, 0, 1), target=hollow)
        self.assertAlmostEqual(column.bounding_box().max.Z, 8, 5)

    def test_extrude_until_a_stepped_surface(self):
        """A target face lying wholly inside the column, the boss top here, is
        left untouched by the boolean and is part of the surface reached"""
        with BuildPart() as part:
            Box(20, 20, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
            with BuildSketch(Plane.XY.offset(10)):
                Circle(3)
            extrude(amount=5)
            with BuildSketch(Plane.XY.offset(20)):
                Rectangle(10, 10)
            column = extrude(until=Until.NEXT, dir=(0, 0, -1), mode=Mode.PRIVATE)
        self.assertTrue(column.is_valid)
        self.assertAlmostEqual(column.volume, 10 * 10 * 10 - pi * 3**2 * 5, 3)
        self.assertAlmostEqual(column.bounding_box().min.Z, 10, 5)

    def test_extrude_until_with_taper(self):
        # Issue #603: the taper was ignored when extruding until a target
        low = (Align.CENTER, Align.CENTER, Align.MIN)
        profile = Rectangle(10, 10)
        above = Pos(Z=25) * Box(60, 60, 10, align=low)
        below = Pos(Z=-35) * Box(60, 60, 10, align=low)
        cases = [
            (Until.NEXT, above, 25, 5),
            (Until.NEXT, above, 25, -5),
            (Until.LAST, above + Pos(Z=50) * Box(60, 60, 10, align=low), 60, 3),
            (Until.PREVIOUS, below, -25, 5),
            (Until.FIRST, below + Pos(Z=-60) * Box(60, 60, 10, align=low), -60, -3),
        ]
        for until, target, depth, taper in cases:
            with self.subTest(until=until, taper=taper):
                tapered = extrude(profile, until=until, target=target, taper=taper)
                expected = Solid.extrude_taper(profile.face(), (0, 0, depth), taper)
                self.assertTrue(tapered.is_valid)
                self.assertAlmostEqual(tapered.volume, expected.volume, 4)

    def test_extrude_until_with_taper_in_a_builder(self):
        with BuildPart() as tower:
            Box(60, 60, 10, align=(Align.CENTER, Align.CENTER, Align.MAX))
            with Locations((0, 0, 25)):
                Box(60, 60, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
            with BuildSketch():
                Rectangle(10, 10)
            extrude(until=Until.NEXT, both=False, taper=5)
        column = Solid.extrude_taper(Face.make_rect(10, 10), (0, 0, 25), 5)
        self.assertAlmostEqual(tower.part.volume, 72000 + column.volume, 4)

    def test_extrude_until_with_taper_stops_at_what_the_wider_sides_meet(self):
        low = (Align.CENTER, Align.CENTER, Align.MIN)
        plate = Pos(Z=25) * Box(60, 60, 10, align=low)
        target = plate + Pos(9, 0, 15) * Box(6, 60, 10, align=low)  # a boss beside
        widened = extrude(Rectangle(10, 10), until=Until.NEXT, target=target, taper=-5)
        self.assertTrue(widened.is_valid)
        self.assertAlmostEqual((widened & target).volume, 0, 5)
        self.assertLess(
            widened.volume,
            Solid.extrude_taper(Face.make_rect(10, 10), (0, 0, 25), -5).volume,
        )

    def test_extrude_until_with_taper_that_closes_the_profile(self):
        plate = Pos(Z=25) * Box(
            60, 60, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)
        )
        with self.assertRaises(RuntimeError):
            extrude(Rectangle(10, 10), until=Until.NEXT, target=plate, taper=15)

    def test_extrude_until_a_sphere_or_cone_from_the_side(self):
        # seen square to its axis the silhouette of a sphere runs from pole to
        # pole, and that of a cone from its apex
        profile = Pos(-20, 0, 0) * (Plane.YZ * Rectangle(3, 3))
        for target in (Sphere(5), Cone(5, 0, 8)):
            with self.subTest(target=type(target).__name__):
                column = extrude(
                    profile, until=Until.NEXT, dir=(1, 0, 0), target=target
                )
                self.assertTrue(column.is_valid)
                self.assertGreater(column.volume, 9 * 15)
                self.assertAlmostEqual((column & target).volume, 0, 5)

    def test_extrude_until_errors(self):
        with self.assertRaises(ValueError):
            extrude(
                Rectangle(1, 1),
                until=Until.NEXT,
                dir=(0, 0, 1),
                target=Pos(Z=-10) * Box(1, 1, 1),
            )

    def test_extrude_until_a_sphere_beside_a_box(self):
        """The silhouette of a sphere with a box beside it spans both: under
        the box's overhang the surface steps from the sphere's shoulder up to
        the box, and the extrusion stops at the nearest surface everywhere"""
        target = Pos(Z=10) * (Sphere(5) + Pos(5) * Box(5, 5, 5, rotation=(45, 45, 45)))
        silhouette = project_to_plane(target, Plane.XY)

        nearest = extrude(silhouette, until=Until.NEXT, target=target)
        self.assertTrue(nearest.is_valid)
        self.assertEqual(len(nearest.solids()), 1)
        self.assertAlmostEqual(nearest.volume, 692.815, 2)
        self.assertAlmostEqual(nearest.bounding_box().max.Z, 13.018, 2)

        # LAST reaches the far side of both, the top of the sphere highest,
        # and fills the void between the sphere and the box on the way
        farthest = extrude(silhouette, until=Until.LAST, target=target)
        self.assertTrue(farthest.is_valid)
        self.assertEqual(len(farthest.solids()), 1)
        self.assertAlmostEqual(farthest.bounding_box().max.Z, 15, 5)
        self.assertGreater(farthest.volume, nearest.volume + target.volume)
        self.assertAlmostEqual(farthest.volume, 1296.09, 1)

    def test_extrude_until_a_cylinder_from_below(self):
        """The cylinder's wall runs along the direction: it is no part of the
        surface reached and its edges sweep no wall"""
        target = Pos(Z=10) * Cylinder(5, 10)
        for until, top in ((Until.NEXT, 5), (Until.LAST, 15)):
            with self.subTest(until=until):
                column = extrude(
                    Rectangle(2, 2), until=until, dir=(0, 0, 1), target=target
                )
                self.assertTrue(column.is_valid)
                self.assertAlmostEqual(column.volume, 4 * top, 5)
                self.assertAlmostEqual(column.bounding_box().max.Z, top, 5)

    def test_extrude_until_from_a_face_with_material_behind_it(self):
        """A face of a plate standing on a base extrudes across to a block:
        the plate's far face looks back toward the extrusion but lies behind
        the profile, and is no part of the surface reached"""
        base = Box(30, 20, 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
        plate = Pos(5, 0, 7) * Box(2, 10, 10)
        block = Pos(-9, 0, 8) * Box(2, 14, 12)
        target = base + plate + block
        profile = target.faces().filter_by(Axis.X).sort_by(Axis.X)[3]  # x = 4
        self.assertAlmostEqual(profile.area, 100, 5)
        span = extrude(profile, until=Until.NEXT, dir=(-1, 0, 0), target=target)
        self.assertTrue(span.is_valid)
        self.assertAlmostEqual(span.volume, 12 * 10 * 10, 4)
        self.assertAlmostEqual(span.bounding_box().min.X, -8, 5)

    def test_extrude_until_a_ramp_crossing_the_plane_of_the_profile(self):
        """A ramp that starts behind the profile and rises ahead of it stops
        the extrusion, whichever way along an axis the extrusion runs"""
        for sign in (1, -1):
            with self.subTest(sign=sign):
                ramp = Pos(Z=sign * 6) * Rot(Y=sign * 30) * Box(30, 10, 4)
                column = extrude(
                    Rectangle(2, 2), until=Until.NEXT, dir=(0, 0, sign), target=ramp
                )
                self.assertTrue(column.is_valid)
                self.assertAlmostEqual(column.volume, 4 * (6 - 4 / sqrt(3)), 4)

    def test_extrude_until_splits_only_what_holds_the_profile(self):
        """What lies beyond the surface reached is discarded, so it is never
        split by the walls: the kernel can return it as a solid that it then
        fails to split, as beyond the underside of a ramp swept along a helix"""
        target = Pos(Z=10) * Box(10, 10, 4)
        split = Shape.split

        def split_near_the_profile(shape, *args, **kwargs):
            if isinstance(shape, Solid) and shape.bounding_box().min.Z > 1:
                raise ValueError("Null TopoDS_Shape object")
            return split(shape, *args, **kwargs)

        with patch.object(Shape, "split", split_near_the_profile):
            column = extrude(
                Rectangle(2, 2), until=Until.NEXT, dir=(0, 0, 1), target=target
            )
        self.assertTrue(column.is_valid)
        self.assertAlmostEqual(column.volume, 4 * 8, 5)
        self.assertAlmostEqual(column.bounding_box().max.Z, 8, 5)

    def test_extrude_until_a_hole_misses(self):
        """A profile inside a through hole reaches nothing"""
        plate = Pos(Z=10) * Box(20, 20, 2) - Pos(Z=10) * Cylinder(2, 2)
        for until in (Until.NEXT, Until.LAST):
            with self.subTest(until=until):
                with self.assertRaisesRegex(ValueError, "No intersection"):
                    extrude(Circle(1), until=until, dir=(0, 0, 1), target=plate)

    def test_extrude_face(self):
        with BuildPart(Plane.XZ) as box:
            with BuildSketch(Plane.XZ, mode=Mode.PRIVATE) as square:
                Rectangle(10, 10, align=(Align.CENTER, Align.MIN))
            extrude(square.sketch, amount=10)
        self.assertAlmostEqual(box.part.volume, 10**3, 5)

    def test_extrude_non_planar_face(self):
        cyl = Cylinder(1, 2)
        npf = cyl.split(Plane.XZ).faces().filter_by(GeomType.PLANE, reverse=True)[0]
        test_solid = extrude(npf, amount=3, dir=(0, 1, 0))
        self.assertAlmostEqual(test_solid.volume, 2 * 2 * 3, 5)

    def test_non_planar_face_without_dir(self):
        side = Cylinder(1, 2).faces().filter_by(GeomType.CYLINDER)[0]
        with self.assertRaisesRegex(ValueError, "dir must be provided"):
            extrude(side, amount=0.5)

    def test_no_amount_or_until(self):
        with self.assertRaisesRegex(ValueError, "Either amount or until"):
            extrude(Rectangle(1, 1).face())

    def test_until_without_target(self):
        with self.assertRaisesRegex(ValueError, "A target object must be provided"):
            extrude(Rectangle(1, 1).face(), until=Until.NEXT)

    def test_until_with_empty_context(self):
        with self.assertRaisesRegex(ValueError, "No target object provided"):
            with BuildPart():
                with BuildSketch():
                    Rectangle(1, 1)
                extrude(until=Until.NEXT)


class TestHole(unittest.TestCase):
    def test_fixed_depth(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                Hole(2, 5)
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 5 * pi, 5)

    def test_through_hole(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                Hole(2)
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 10 * pi, 5)

    def test_through_hole_offset_part(self):
        with BuildPart() as test:
            with Locations((0, 0, 100)):
                Box(10, 10, 10)
            hole = Hole(2, mode=Mode.ADD)

        hole_bbox = hole.bounding_box()
        self.assertLessEqual(hole_bbox.min.Z, 95)
        self.assertGreaterEqual(hole_bbox.max.Z, 105)
        self.assertEqual(len(test.part.solids()), 1)

    def test_point_angle(self):
        with BuildPart() as test:
            Box(10, 10, 10)
            with Locations(test.faces().filter_by(Axis.Z)[-1].center()):
                Hole(2, 5, point_angle=118)
        point = pi * 2**2 * (2 / tan(radians(59))) / 3
        self.assertAlmostEqual(test.part.volume, 1000 - 4 * 5 * pi - point, 5)
        # the depth is to the end of the full diameter, the tip below it
        cone = test.faces().filter_by(GeomType.CONE)[0]
        self.assertAlmostEqual(cone.bounding_box().max.Z, 0, 5)
        self.assertAlmostEqual(cone.bounding_box().min.Z, -2 / tan(radians(59)), 5)

    def test_point_angle_errors(self):
        with self.assertRaises(ValueError):
            with BuildPart():
                Box(10, 10, 10)
                Hole(2, point_angle=118)
        for point_angle in (0, 180):
            with self.assertRaises(ValueError):
                with BuildPart():
                    Box(10, 10, 10)
                    Hole(2, 5, point_angle=point_angle)


class TestLoft(unittest.TestCase):
    def test_return_is_cleaned_inside_a_builder(self):
        # Issue #451: a section edge drawn as two collinear lines lofts into
        # two coplanar faces that clean merges, in a builder or not
        sections = [
            Face(Wire.make_polygon([(0, 0), (1, 0), (2, 0), (2, 1), (0, 1)])),
            Pos(0, 0, 1) * Face.make_rect(2, 1, Plane((1, 0.5, 0))),
        ]
        with BuildPart():
            inside = loft(sections)
        self.assertEqual(len(inside.faces()), 6)
        self.assertEqual(len(loft(sections).faces()), 6)
        self.assertEqual(len(loft(sections, clean=False).faces()), 7)

    def test_simple_loft(self):
        with BuildPart() as test:
            slice_count = 10
            for i in range(slice_count + 1):
                with BuildSketch(Plane(origin=(0, 0, i * 3), z_dir=(0, 0, 1))):
                    Circle(10 * sin(i * pi / slice_count) + 5)
            loft()
        self.assertLess(test.part.volume, 225 * pi * 30, 5)
        self.assertGreater(test.part.volume, 25 * pi * 30, 5)

        sections = [
            Face(
                Wire(
                    [
                        Edge.make_circle(10 * sin(i * pi / slice_count) + 5).moved(
                            Location(Vector(0, 0, i * 3))
                        )
                    ]
                )
            )
            for i in range(slice_count + 1)
        ]
        with BuildPart() as test:
            loft(sections)
        self.assertLess(test.part.volume, 225 * pi * 30, 5)
        self.assertGreater(test.part.volume, 25 * pi * 30, 5)

    def test_loft_vertex(self):
        with BuildPart() as test:
            v1 = Vertex(0, 0, 3)
            with BuildSketch() as s:
                Rectangle(1, 1)
            loft(sections=[s.sketch, v1], ruled=True)
        self.assertAlmostEqual(test.part.volume, 1, 5)

    def test_loft_vertices(self):
        with BuildPart() as test:
            v1 = Vertex(0, 0, 3)
            v2 = Vertex(0, 0, -3)
            with BuildSketch() as s:
                Rectangle(1, 1)
            loft(sections=[v2, s.sketch, v1], ruled=True)
        self.assertAlmostEqual(test.part.volume, 2, 5)

    def test_loft_vertex_face(self):
        v1 = Vertex(0, 0, 3)
        r = Rectangle(1, 1)
        test = loft(sections=[r.face(), v1], ruled=True)
        self.assertAlmostEqual(test.volume, 1, 5)

    def test_loft_invalid_vertex(self):
        lower_section = Face.make_rect(10, 10) - Face.make_rect(8, 8)
        upper_section = Pos(Z=5) * lower_section
        with self.assertRaises(ValueError):
            loft([lower_section, Vertex(0, 0, 2.5), upper_section])

    def test_loft_no_sections_assert(self):
        with BuildPart() as test:
            with self.assertRaises(ValueError):
                loft(sections=[None])

    def test_loft_all_vertices_assert(self):
        with BuildPart() as test:
            v1 = Vertex(0, 0, -1)
            v2 = Vertex(0, 0, 2)
            with self.assertRaises(ValueError):
                loft(sections=[v1, v2])

    def test_loft_vertex_middle_assert(self):
        with BuildPart() as test:
            v1 = Vertex(0, 0, -1)
            v2 = Vertex(0, 0, 2)
            with BuildSketch() as s:
                Circle(1)
            with self.assertRaises(ValueError):
                loft(sections=[v1, v2, s.sketch])

    def test_loft_with_hole(self):
        lower_section = Face.make_rect(10, 10) - Face.make_rect(8, 8)
        upper_section = Pos(Z=5) * lower_section
        loft_with_hole = loft([lower_section, upper_section])
        self.assertAlmostEqual(loft_with_hole.volume, 10 * 10 * 5 - 8 * 8 * 5, 5)

    def test_loft_with_two_holes(self):
        lower_section = Text("B", font_size=10)
        upper_section = Pos(Z=5) * lower_section
        loft_with_holes = loft([lower_section, upper_section])
        self.assertTrue(loft_with_holes.is_valid)
        self.assertGreater(loft_with_holes.volume, 0)

    def test_loft_with_inconsistent_holes(self):
        lower_section = Text("B", font_size=10)
        upper_section = Pos(Z=5) * Face.make_rect(10, 10)
        with self.assertRaises(ValueError):
            loft([lower_section, upper_section])

    @patch.object(Solid, "is_valid", new_callable=PropertyMock, return_value=False)
    def test_loft_invalid_recovery(self, mock_is_valid):
        section = Face.make_rect(2, 2)
        with self.assertRaisesRegex(RuntimeError, "Failed to create valid loft"):
            loft([section, Pos(Z=1) * section])
        mock_is_valid.assert_called_once()

    @patch("build123d.operations_part.Shell")
    @patch("build123d.operations_part.Solid")
    @patch.object(
        Solid, "is_valid", new_callable=PropertyMock, side_effect=[False, False]
    )
    def test_loft_recovery_remains_invalid(
        self, mock_is_valid, mock_solid_class, mock_shell
    ):
        section = Face.make_rect(2, 2)
        fallback_solid = Solid.make_box(2, 2, 1)
        mock_solid_class.loft.return_value = fallback_solid
        mock_solid_class.return_value = fallback_solid

        with patch.object(
            fallback_solid, "clean", wraps=fallback_solid.clean
        ) as mock_clean:
            with self.assertRaisesRegex(RuntimeError, "Failed to create valid loft"):
                loft([section, Pos(Z=1) * section])

        mock_shell.assert_called_once()
        mock_solid_class.assert_called_once()
        self.assertEqual(mock_is_valid.call_count, 2)
        mock_clean.assert_called_once()


class TestProjectToShape(unittest.TestCase):
    def test_pending_faces_onto_the_part(self):
        with BuildPart() as part:
            Box(20, 20, 5)
            with BuildSketch(Plane.XY.offset(10)):
                Circle(3)
            projection = project_to_shape(direction=(0, 0, -1))
            self.assertEqual(len(part.pending_faces), 2)
            extrude(amount=1)
        self.assertIsInstance(projection, Sketch)
        self.assertEqual(
            sorted(round(f.center().Z, 6) for f in projection.faces()), [-2.5, 2.5]
        )
        self.assertAlmostEqual(part.part.volume, 20 * 20 * 5 + 2 * pi * 9 * 1, 3)

    def test_a_sketch_projects_along_its_plane_normal(self):
        """The default direction is the sketch plane's normal as drawn, never
        turned toward the part: a sketch below the part on Plane.XY faces it,
        one above faces away"""
        with BuildPart() as part:
            Box(20, 20, 5)
            with BuildSketch(Plane.XY.offset(-10)):
                Rectangle(2, 2)
            projection = project_to_shape()
        self.assertEqual(len(projection.faces()), 2)
        with BuildPart() as part:
            Box(20, 20, 5)
            with BuildSketch(Plane.XY.offset(10)):
                Rectangle(2, 2)
            projection = project_to_shape()
        self.assertEqual(projection.faces(), [])
        with BuildPart() as part:
            Box(20, 20, 5)
            with BuildSketch(Plane((0, 0, 10), z_dir=(0, 0, -1))):
                Rectangle(2, 2)
            projection = project_to_shape()
        self.assertEqual(len(projection.faces()), 2)

    def test_pending_edges_onto_the_part(self):
        with BuildPart() as part:
            Cylinder(5, 10)
            with BuildLine(Plane.XZ.offset(-10)):
                Line((-3, -3), (3, 3))
            projection = project_to_shape(direction=Plane.XZ.z_dir)
            self.assertEqual(len(part.pending_edges), 2)
        self.assertIsInstance(projection, Curve)
        self.assertEqual(len(projection.edges()), 2)
        self.assertTrue(all(e.geom_type != GeomType.LINE for e in projection.edges()))

    def test_explicit_objects_target_and_direction(self):
        plate = Box(10, 10, 2)
        label = Face.make_rect(2, 2, Plane.XY.offset(5))
        projection = project_to_shape(label, target=plate, direction=(0, 0, -1))
        self.assertIsInstance(projection, Sketch)
        self.assertEqual(len(projection.faces()), 2)
        # an explicit direction is used as given, even away from the target
        self.assertEqual(
            project_to_shape(label, target=plate, direction=(0, 0, 1)).faces(), []
        )
        # a planar face supplies its own normal when no direction is given
        self.assertEqual(project_to_shape(label, target=plate).faces(), [])
        facing = Face.make_rect(2, 2, Plane((0, 0, 5), z_dir=(0, 0, -1)))
        self.assertEqual(len(project_to_shape(facing, target=plate).faces()), 2)
        # nothing else does
        with self.assertRaises(ValueError):
            project_to_shape(label.outer_wire(), target=plate)
        with self.assertRaises(ValueError):
            project_to_shape(
                Cylinder(1, 1).faces().filter_by(GeomType.CYLINDER), target=plate
            )

    def test_text_onto_a_cylinder(self):
        """#951: a label cast onto a curved surface"""
        with BuildPart() as part:
            Cylinder(10, 20)
            with BuildSketch(Plane.XZ.offset(-15)):
                Text("B", 8)
            projection = project_to_shape()
            self.assertEqual(len(part.pending_faces), 2)
        flat_area = Compound.make_text("B", 8).area
        for face in projection.faces():
            self.assertGreater(face.area, flat_area)
            self.assertEqual(face.geom_type, GeomType.CYLINDER)

    def test_hit_modes_on_a_stepped_target(self):
        """A plate with a block on it: the label lands on the block top, the
        plate beside it and the plate's bottom, never on the block's sides,
        which lie along the direction and take no projection"""
        stepped = Box(20, 20, 2) + Pos(0, 0, 4) * Box(4, 20, 6)
        label = Face.make_rect(10, 10, Plane.XY.offset(20))
        areas = {
            hit: sorted(
                round(f.area, 6)
                for f in project_to_shape(
                    label, target=stepped, direction=(0, 0, -1), hit=hit
                ).faces()
            )
            for hit in Hit
        }
        self.assertEqual(areas[Hit.ALL], [30, 30, 40, 100])
        self.assertEqual(areas[Hit.NEAREST], [40])  # the block top alone
        self.assertEqual(areas[Hit.FARTHEST], [100])
        self.assertEqual(areas[Hit.VISIBLE], [30, 30, 40])

    def test_hit_selector(self):
        """A cone sunk into a block, seen from below: the nearest region joins
        the cone base to the cone side, so the faces looking back along the
        direction, the cone base and the block bottom, take a selector"""
        sunk = Cone(2, 1, 2) + Box(2, 3, 1, align=Align.MIN)
        label = Face.make_rect(8, 8, Plane.XY.offset(-10))
        kwargs = dict(target=sunk, direction=(0, 0, 1))
        nearest = project_to_shape(label, hit=Hit.NEAREST, **kwargs).faces()
        self.assertIn(GeomType.CONE, [f.geom_type for f in nearest])
        looking_back = project_to_shape(
            label,
            hit=lambda faces: faces.filter_by(Axis.Z).filter_by(
                lambda f: f.normal_at().Z < 0
            ),
            **kwargs,
        ).faces()
        self.assertEqual(
            sorted(round(f.center().Z, 6) for f in looking_back), [-1, 0]
        )  # cone base, block bottom
        nearest_plane = project_to_shape(
            label,
            hit=lambda faces: faces.filter_by(Axis.Z).sort_by(Axis.Z)[:1],
            **kwargs,
        ).faces()
        self.assertEqual(len(nearest_plane), 1)
        self.assertAlmostEqual(nearest_plane[0].center().Z, -1, 6)
        # a selector feeds the pending faces like any other hit
        with BuildPart() as part:
            Box(20, 20, 5)
            with BuildSketch(Plane.XY.offset(10)):
                Circle(3)
            project_to_shape(
                direction=(0, 0, -1), hit=lambda faces: faces.sort_by(Axis.Z)[-1:]
            )
            self.assertEqual(len(part.pending_faces), 1)
            self.assertAlmostEqual(part.pending_faces[0].center().Z, 2.5, 6)
        # and selects among the wires of an edge or wire projection
        with BuildPart() as part:
            Cylinder(5, 10)
            with BuildLine(Plane.XZ.offset(-10)):
                Line((-3, -3), (3, 3))
            projection = project_to_shape(
                direction=Plane.XZ.z_dir, hit=lambda wires: wires[-1:]
            )
        self.assertEqual(len(projection.edges()), 1)
        self.assertAlmostEqual(projection.edges()[0].center().Y, -5, 3)  # the far side

    def test_visible_hides_what_an_overhang_covers(self):
        shelved = Box(20, 20, 2) + Pos(0, 0, 8) * Box(20, 6, 2)
        label = Face.make_rect(10, 10, Plane.XY.offset(20))
        visible = project_to_shape(
            label, target=shelved, direction=(0, 0, -1), hit=Hit.VISIBLE
        )
        self.assertEqual(
            sorted(round(f.area, 6) for f in visible.faces()), [20, 20, 60]
        )

    def test_visible_regions_may_be_disconnected(self):
        pillars = Compound([Pos(x, 0, 0) * Box(4, 4, 10) for x in (-7, 0, 7)])
        label = Face.make_rect(20, 6, Plane.XY.offset(20))
        visible = project_to_shape(
            label, target=pillars, direction=(0, 0, -1), hit=Hit.VISIBLE
        )
        self.assertEqual([round(f.area, 6) for f in visible.faces()], [16, 16, 16])

    def test_visible_onto_a_sphere_is_the_front_only(self):
        label = Face.make_rect(6, 6, Plane.XY.offset(20))
        visible = project_to_shape(
            label, target=Sphere(10), direction=(0, 0, -1), hit=Hit.VISIBLE
        )
        self.assertEqual(len(visible.faces()), 1)
        self.assertGreater(visible.faces()[0].center().Z, 0)

    def test_hit_modes_for_an_edge(self):
        stepped = Box(20, 20, 2) + Pos(0, 0, 4) * Box(4, 20, 6)
        line = Edge.make_line((-5, 0, 20), (5, 0, 20))
        lengths = {
            hit: sorted(
                round(e.length, 6)
                for e in project_to_shape(
                    line, target=stepped, direction=(0, 0, -1), hit=hit
                ).edges()
            )
            for hit in Hit
        }
        self.assertEqual(lengths[Hit.ALL], [3, 3, 4, 6, 6, 10])
        self.assertEqual(lengths[Hit.NEAREST], [3, 3, 4, 6, 6])
        self.assertEqual(lengths[Hit.FARTHEST], [10])
        self.assertEqual(lengths[Hit.VISIBLE], [3, 3, 4])
        with self.assertRaisesRegex(ValueError, "needs a direction"):
            Wire([line]).project_to_shape(stepped, center=(0, 0, 30), hit=Hit.VISIBLE)

    def test_visible_pending_faces_in_build_part(self):
        with BuildPart() as part:
            Box(20, 20, 2)
            with Locations((0, 0, 4)):
                Box(4, 20, 6)
            with BuildSketch(Plane.XY.offset(20)):
                Rectangle(10, 10)
            projection = project_to_shape(direction=(0, 0, -1), hit=Hit.VISIBLE)
            self.assertEqual(len(part.pending_faces), 3)
        self.assertEqual(
            sorted(round(f.area, 6) for f in projection.faces()), [30, 30, 40]
        )

    def test_sketch_and_curve_objects(self):
        plate = Box(10, 10, 2)
        # a Sketch stands for its faces, each projecting along its own normal
        sketch = Plane((0, 0, 5), z_dir=(0, 0, -1)) * Sketch(
            [Pos(X=-2) * Rectangle(1, 1).face(), Pos(X=2) * Circle(0.5).face()]
        )
        projection = project_to_shape(sketch, target=plate)
        self.assertIsInstance(projection, Sketch)
        self.assertEqual(len(projection.faces()), 4)
        slot = Pos(Z=5) * SlotOverall(3, 1)
        self.assertEqual(
            len(project_to_shape(slot, plate, (0, 0, -1), hit=Hit.NEAREST).faces()), 1
        )
        # a Curve stands for its edges
        curve = Pos(Z=5) * Curve([Line((-3, 0), (-1, 0)), Line((1, 1), (3, 1))])
        projection = project_to_shape(curve, plate, (0, 0, -1), hit=Hit.NEAREST)
        self.assertIsInstance(projection, Curve)
        self.assertEqual(len(projection.edges()), 2)
        # an empty one leaves nothing to project
        with self.assertRaisesRegex(ValueError, "No object"):
            project_to_shape(Sketch(), target=plate)

    def test_errors(self):
        with self.assertRaisesRegex(ValueError, "No object"):
            project_to_shape(target=Box(1, 1, 1))
        with self.assertRaisesRegex(ValueError, "No object"):
            with BuildPart():
                Box(1, 1, 1)
                project_to_shape()
        with self.assertRaisesRegex(ValueError, "not Vertex"):
            project_to_shape(Vertex(1, 2, 3), target=Box(1, 1, 1))
        with self.assertRaisesRegex(ValueError, "group_by"):
            project_to_shape(Box(1, 1, 1).faces().group_by(Axis.Z), target=Box(1, 1, 1))
        with self.assertRaisesRegex(ValueError, "target object must be provided"):
            project_to_shape(Face.make_rect(1, 1))
        with self.assertRaisesRegex(ValueError, "target object could not be dete"):
            with BuildPart():
                project_to_shape(Face.make_rect(1, 1))
        with self.assertRaisesRegex(ValueError, "direction must be provided"):
            project_to_shape(Edge.make_line((0, 0, 5), (1, 0, 5)), target=Box(1, 1, 1))
        with self.assertRaises(RuntimeError):
            with BuildSketch():
                project_to_shape(Face.make_rect(1, 1), target=Box(1, 1, 1))


class TestProjectWorkplane(unittest.TestCase):
    """project_workplane is deprecated: the Plane constructor does its job"""

    def test_is_deprecated_and_matches_plane(self):
        with self.assertWarnsRegex(DeprecationWarning, "Plane"):
            workplane = project_workplane((3, 4, 5), (1, 0, 1), (0, 0, 1), 10)
        plane = Plane((3, 4, 15), x_dir=(1, 0, 1), z_dir=(0, 0, 1))
        self.assertAlmostEqual(workplane.origin, plane.origin, 5)
        self.assertAlmostEqual(workplane.x_dir, plane.x_dir, 5)
        self.assertAlmostEqual(workplane.z_dir, plane.z_dir, 5)

    def test_invalid_context(self):
        with self.assertRaisesRegex(RuntimeError, "only be used from a BuildPart"):
            with BuildSketch():
                project_workplane((0, 0, 0), (1, 0, 0), (0, 0, 1), 10)


class TestRevolve(unittest.TestCase):
    def test_return_is_cleaned_inside_a_builder(self):
        # Issue #451: a profile edge drawn as two collinear lines revolves
        # into two faces that clean merges, in a builder or not
        profile = Pos(5, 0, 0) * Face(
            Wire.make_polygon([(0, 0), (1, 0), (2, 0), (2, 1), (0, 1)])
        )
        with BuildPart():
            inside = revolve(profile, Axis.Y)
        self.assertEqual(len(inside.faces()), 4)
        self.assertEqual(len(revolve(profile, Axis.Y).faces()), 4)
        self.assertEqual(len(revolve(profile, Axis.Y, clean=False).faces()), 5)

    def test_simple_revolve(self):
        with BuildPart() as test:
            with BuildSketch():
                with BuildLine():
                    l1 = Line((0, 0), (12, 0))
                    l2 = RadiusArc(l1 @ 1, (15, 20), 50)
                    l3 = Spline(
                        l2 @ 1, (22, 40), (20, 50), tangents=(l2 % 1, (-0.75, 1))
                    )
                    l4 = RadiusArc(l3 @ 1, l3 @ 1 + Vector(0, 5), 5)
                    l5 = Spline(
                        l4 @ 1,
                        l4 @ 1 + Vector(2.5, 2.5),
                        l4 @ 1 + Vector(0, 5),
                        tangents=(l4 % 1, (-1, 0)),
                    )
                    Polyline(
                        l5 @ 1,
                        l5 @ 1 + Vector(0, 1),
                        (0, (l5 @ 1).Y + 1),
                        l1 @ 0,
                    )
                make_face()
            revolve(axis=Axis.Y)
        self.assertLess(test.part.volume, 22**2 * pi * 50, 5)
        self.assertGreater(test.part.volume, 144 * pi * 50, 5)

    def test_revolve_with_axis(self):
        with BuildPart() as test:
            with BuildSketch():
                with BuildLine():
                    l1 = Line((0, 0), (0, 12))
                    l2 = RadiusArc(l1 @ 1, (20, 10), 50)
                    l3 = Line(l2 @ 1, (20, 0))
                    l4 = Line(l3 @ 1, l1 @ 0)
                make_face()
            revolve(axis=Axis.X)
        self.assertLess(test.part.volume, 244 * pi * 20, 5)
        self.assertGreater(test.part.volume, 100 * pi * 20, 5)

    def test_revolve_size(self):
        """Verify revolution result matches revolution_arc size and direction"""
        ax = Axis.X
        profile = RegularPolygon(10, 4, align=(Align.CENTER, Align.MIN))
        full_volume = revolve(profile, ax, 360).volume
        sizes = [30, 90, 150, 180, 200, 360, 500, 720, 750]
        sizes = [x * -1 for x in sizes[::-1]] + [0] + sizes
        for size in sizes:
            solid = revolve(profile, axis=ax, revolution_arc=size)

            # Create a rotation edge and and the start tangent normal to the profile
            edge = Edge.make_circle(
                1,
                Plane.YZ,
                0,
                size % 360,
                (
                    AngularDirection.COUNTER_CLOCKWISE
                    if size > 0
                    else AngularDirection.CLOCKWISE
                ),
            )
            sign = (edge % 0).Z

            expected = size % (sign * 360)
            expected = sign * 360 if expected == 0 else expected
            result = edge.length / edge.radius / pi * 180 * sign

            self.assertAlmostEqual(solid.volume, full_volume * abs(expected) / 360)
            self.assertAlmostEqual(expected, result)

    # Invalid test
    # def test_invalid_axis_origin(self):
    #     with BuildPart():
    #         with BuildSketch():
    #             Rectangle(1, 1, align=(Align.MIN, Align.MIN))
    #         with self.assertRaises(ValueError):
    #             revolve(axis=Axis((1, 1, 1), (0, 1, 0)))

    # Invalid test
    # def test_invalid_axis_direction(self):
    #     with BuildPart():
    #         with BuildSketch():
    #             Rectangle(1, 1, align=(Align.MIN, Align.MIN))
    #         with self.assertRaises(ValueError):
    #             revolve(axis=Axis.Z)

    def test_no_profiles(self):
        with self.assertRaisesRegex(ValueError, "No profiles provided"):
            revolve()

        with self.assertRaisesRegex(ValueError, "No profiles provided"):
            with BuildPart():
                revolve()


class TestSection(unittest.TestCase):
    def test_circle(self):
        with BuildPart() as test:
            Sphere(10)
            s = section()
        self.assertAlmostEqual(s.area, 100 * pi, 5)

    def test_custom_plane(self):
        with BuildPart() as test:
            Sphere(10)
            s = section(section_by=Plane.XZ)
        self.assertAlmostEqual(s.area, 100 * pi, 5)

    def test_moved_object(self):
        sec = section(Pos(-100, 100) * Sphere(10), Plane.XY)
        self.assertEqual(len(sec.faces()), 1)
        self.assertAlmostEqual(sec.face().edge().radius, 10, 5)
        self.assertAlmostEqual(sec.face().center(), (-100, 100, 0), 5)

    def test_default_plane_from_context(self):
        with BuildPart() as bp:
            Sphere(10)
            s = section(section_by=None)
        self.assertAlmostEqual(s.area, 100 * pi, 5)

    def test_no_object(self):
        with self.assertRaisesRegex(ValueError, "No object to section"):
            section()

    def test_no_section_planes(self):
        with self.assertRaisesRegex(ValueError, "Plane\\(s\\) must be provide"):
            section(Sphere(1), section_by=None)


class TestSplit(unittest.TestCase):
    def test_split(self):
        with BuildPart() as test:
            Sphere(10)
            split(keep=Keep.TOP)
        self.assertAlmostEqual(test.part.volume, (2 / 3) * 1000 * pi, 5)

    def test_split_both(self):
        with BuildPart() as test:
            Sphere(10)
            split(keep=Keep.BOTH)
        self.assertEqual(len(test.solids()), 2)

    def test_custom_plane(self):
        with BuildPart() as test:
            Sphere(10)
            split(bisect_by=Plane.YZ, keep=Keep.TOP)
        self.assertAlmostEqual(test.part.volume, (2 / 3) * 1000 * pi, 5)

    def test_several_planes(self):
        with BuildPart() as test:
            Box(2, 2, 2)
            split(bisect_by=[Plane.XY, Plane.YZ], keep=Keep.ALL)
        self.assertEqual(len(test.solids()), 4)
        self.assertAlmostEqual(test.part.volume, 8, 5)

    def test_wrapped_object(self):
        obj = Box(1, 1, 1)
        obj = fillet(obj.edges().group_by(Axis.Z)[-1], 0.1)
        right = split(obj, bisect_by=Plane.YZ, keep=Keep.TOP)
        self.assertLess(right.volume, obj.volume)

    def test_no_objects(self):
        with self.assertRaisesRegex(ValueError, "objects must be provided"):
            split()

    def test_last_is_the_cut_face(self):
        """A split's record says the trimmed faces were modified, so only the
        cut face and its edges are last. With both halves kept they share the
        one cut face"""
        for keep, solids in ((Keep.TOP, 1), (Keep.BOTH, 2)):
            with self.subTest(keep=keep):
                with BuildPart() as test:
                    Box(4, 4, 4)
                    split(bisect_by=Plane.XY, keep=keep)
                self.assertEqual(len(test.solids()), solids)
                last_faces = test.faces(Select.LAST)
                self.assertEqual(len(last_faces), 1)
                self.assertAlmostEqual(last_faces[0].center().Z, 0, 6)
                self.assertEqual(len(test.edges(Select.LAST)), 4)
                self.assertEqual(len(test.faces(Select.NEW)), 1)


class TestThicken(unittest.TestCase):
    def test_several_faces_give_one_level_of_compound(self):
        """The solids are direct members of the Part, not wrapped in a second
        compound, so the part still counts once it is put in an assembly"""
        faces = [Pos(X=3 * i) * Rectangle(1, 1).face() for i in range(2)]
        unit = thicken(Sketch(faces), amount=1)
        self.assertIsInstance(unit, Part)
        self.assertEqual(len(unit.get_type(Solid)), 2)
        self.assertEqual(len(unit.compounds()), 1)
        self.assertAlmostEqual(Compound(children=[unit]).volume, 2, 5)

    def test_thicken(self):
        with BuildPart() as bp:
            with BuildSketch():
                RectangleRounded(10, 10, 1)
            thicken(amount=1)
        self.assertAlmostEqual(bp.part.bounding_box().max.Z, 1, 5)

        non_planar = Sphere(1).faces()[0]
        outer_sphere = thicken(non_planar, amount=0.1)
        self.assertAlmostEqual(outer_sphere.volume, (4 / 3) * pi * (1.1**3 - 1**3), 5)

        wire = JernArc((0, -2), (-1, 0), 1, -180) + JernArc((0, 0), (1, 0), 2, -90)

        surface = sweep((wire ^ 0) * RadiusArc((0, 0), (0, -1), 1), wire)
        part = thicken(surface, 0.4)
        self.assertAlmostEqual(part.volume, 2.241583787221904, 5)

        part = thicken(
            sweep((wire ^ 0) * RadiusArc((0, 0), (0, -1), 1), wire), 0.4, both=True
        )
        self.assertAlmostEqual(part.volume, 4.711747154435256, 5)

    def test_no_amount(self):
        with self.assertRaisesRegex(ValueError, "An amount must be provided"):
            thicken(Rectangle(1, 1).face())

    def test_no_face(self):
        with self.assertRaisesRegex(ValueError, "A face or sketch must be provided"):
            thicken(amount=1)


class TestTorus(unittest.TestCase):
    def test_simple_torus(self):
        with BuildPart() as test:
            Torus(100, 10)
        self.assertAlmostEqual(test.part.volume, pi * 100 * 2 * pi * 100, 5)


class TestWedge(unittest.TestCase):
    def test_simple_wedge(self):
        wedge = Wedge(1, 1, 1, 0, 0, 2, 5)
        self.assertAlmostEqual(wedge.volume, 4.833333333333334, 5)

    def test_invalid_wedge(self):
        with self.assertRaises(ValueError):
            Wedge(0, 1, 1, 0, 0, 2, 5)

        with self.assertRaises(ValueError):
            Wedge(1, 0, 1, 0, 0, 2, 5)

        with self.assertRaises(ValueError):
            Wedge(1, 1, 0, 0, 0, 2, 5)


class TestConvexPolyhedron(unittest.TestCase):
    def test_convex_polyhedron(self):
        with BuildPart() as test:
            Box(30, 20, 20)
            Box(20, 30, 20)
            Box(20, 20, 30)
            with Locations((10, 0, 0)):
                Box(40, 23, 23)
            ConvexPolyhedron(test.vertices())
        self.assertAlmostEqual(test.part.volume, 33876.66666666667, 5)
        self.assertEqual(len(test.faces()), 26)


if __name__ == "__main__":
    unittest.main()
