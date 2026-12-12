"""Tests for the surface-native BuildSheet builder and operations."""

import copy
import pickle
import unittest
from math import asin, copysign, cos, degrees, pi, radians, sin, sqrt, tan
from unittest.mock import PropertyMock, patch

from nanocct.BRepGProp import BRepGProp
from nanocct.GProp import GProp_GProps

from build123d import *
from build123d.geometry import TOLERANCE
from build123d.operations_sheet import (
    _bend_pairs,
    _corner_at,
    _flange_gap,
    MIN_BEND_RADIUS,
    _hem_parameters,
    _outward_direction,
)
from build123d.sheet_utils import reference_radius
from build123d.topology import topo_explore_connected_faces


def right_edge(sheet: Shell) -> Edge:
    """Return the +X edge of an XY rectangular sheet."""
    return sheet.edges().filter_by(Axis.Y).sort_by(Axis.X)[-1]


def materialize(sheet_builder: BuildSheet) -> Part:
    """Thicken a completed BuildSheet through the Algebra API."""
    return thicken(
        sheet_builder.sheet,
        sheet_parameters=sheet_builder.sheet_parameters,
    )


class TestSheetMetalParameters(unittest.TestCase):
    def test_defaults_and_validation(self):
        parameters = SheetMetalParameters(thickness=1)
        self.assertIsNone(parameters.bend_radius)
        self.assertEqual(parameters.resolved_bend_radius, 1)
        self.assertEqual(parameters.k_factor, 0.5)
        self.assertEqual(parameters.sheet_surface, SheetSurface.INSIDE)

        parameters = SheetMetalParameters(thickness=1, bend_radius=2)
        self.assertEqual(parameters.resolved_bend_radius, 2)

        with self.assertRaises(ValueError):
            SheetMetalParameters(thickness=0)
        with self.assertRaises(ValueError):
            SheetMetalParameters(thickness=1, bend_radius=-1)
        with self.assertRaises(ValueError):
            SheetMetalParameters(thickness=1, k_factor=1.5)
        with self.assertRaises(TypeError):
            SheetMetalParameters(thickness=1, sheet_surface="inside")


class TestBuildSheetBase(unittest.TestCase):
    def test_accessors(self):
        builder = BuildSheet(thickness=1.5)
        self.assertEqual(builder.thickness, 1.5)

        first = Shell(Face.make_rect(10, 10))
        builder.sheet = first
        self.assertTrue(builder.sheet.is_same(first))
        second = Shell(Face.make_rect(5, 5))
        builder._obj = second
        self.assertTrue(builder.sheet_local.is_same(second))

    def test_edges_are_refused(self):
        """Nothing in a sheet is made from a line, so a nested BuildLine is an
        error rather than something quietly kept for an operation that never
        comes"""
        with BuildSheet(thickness=1.5) as builder:
            with BuildSketch():
                Rectangle(20, 10)
            with self.assertRaisesRegex(ValueError, "no edges or wires"):
                with BuildLine():
                    Line((0, 0), (5, 0))
            with self.assertRaisesRegex(ValueError, "no edges or wires"):
                builder._add_to_context(Edge.make_line((0, 0), (1, 0)))
            with self.assertRaises(NotImplementedError):
                builder._add_to_pending(Edge.make_line((0, 0), (1, 0)))
        self.assertEqual(len(builder.sheet.faces()), 1)

    def test_bends_and_flats(self):
        """A sheet reads as flats joined by bends, so the two selectors say
        that directly rather than by filtering on geometry."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            flange(builder.edges().filter_by(Axis.X), length=20)

            bends = builder.bends()
            flats = builder.flats()
            self.assertEqual(len(bends), 2)
            self.assertEqual(len(flats), 3)
            self.assertEqual(len(bends) + len(flats), len(builder.faces()))
            self.assertEqual(bends, builder.faces().filter_by(GeomType.CYLINDER))
            self.assertEqual(flats, builder.faces().filter_by(GeomType.PLANE))
            self.assertEqual(
                len(builder.bends(Select.LAST)) + len(builder.flats(Select.LAST)),
                len(builder.faces(Select.LAST)),
            )

    def test_sheet_invariant_errors(self):
        """The sheet invariant lives on Shell, for Builder and Algebra mode alike."""
        self.assertFalse(Shell._make_sheet([]))
        sphere = Solid.make_sphere(1).faces()[0]
        with self.assertRaisesRegex(ValueError, "planar and cylindrical"):
            Shell._make_sheet([sphere])

        cylinder = Solid.make_cylinder(1, 1).faces().filter_by(GeomType.CYLINDER)[0]
        with patch.object(Face, "radius", new_callable=PropertyMock, return_value=0):
            with self.assertRaisesRegex(ValueError, "positive radius"):
                Shell._make_sheet([cylinder])

        face = Face.make_rect(10, 10)
        with patch.object(
            Shell, "is_valid", new_callable=PropertyMock, return_value=False
        ):
            with self.assertRaisesRegex(ValueError, "invalid shell"):
                Shell._make_sheet([face])

        with patch(
            "build123d.topology.two_d.topo_explore_connected_faces",
            return_value=[face, face, face],
        ):
            with self.assertRaisesRegex(ValueError, "non-manifold"):
                Shell._make_sheet([face])

        with self.assertRaisesRegex(ValueError, "one connected shell"):
            Shell._make_sheet([face, Pos(50, 0) * Face.make_rect(10, 10)])

    def test_make_sheet_records_the_sewing(self):
        """A sheet made in Algebra mode knows what became of its faces."""
        base = Face.make_rect(20, 20)
        wall = Face.make_rect(
            20, 10, Plane(origin=(10, 0, 5), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
        )
        sheet = Shell._make_sheet([base, wall])
        self.assertEqual(len(sheet.faces()), 2)
        sheet._history.with_inputs([base.wrapped], [wall.wrapped])
        self.assertEqual(len(sheet.faces(Select.LAST)), 1)
        self.assertAlmostEqual(sheet.faces(Select.LAST)[0].area, 200, 5)
        # a sewn shell is not the same object as its faces; the record joins them
        self.assertEqual(len(sheet.edges(Select.LAST)), 4)

    def test_cut_sheet(self):
        """Solids cut every face they pass through, faces only where coplanar."""
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
        sheet = bs.sheet
        pierced = sheet._cut_sheet(Cylinder(1, 40, rotation=(0, 90, 0)))
        self.assertTrue(pierced.is_valid)
        self.assertLess(pierced.area, sheet.area)
        self.assertEqual(len(pierced.bends()), 1)
        notched = sheet._cut_sheet(Pos(0, 5) * Face.make_rect(4, 4))
        self.assertAlmostEqual(notched.area, sheet.area - 16, 5)
        with self.assertRaisesRegex(ValueError, "coplanar"):
            sheet._cut_sheet(Pos(0, 0, 3) * Face.make_rect(4, 4))

    def test_context_modes_and_empty_inputs(self):
        builder = BuildSheet(thickness=1)
        face = Face.make_rect(10, 10)
        builder._add_to_context(None, mode=Mode.ADD)
        self.assertFalse(builder.sheet_local)
        builder._add_to_context(face, mode=Mode.PRIVATE)
        self.assertFalse(builder.sheet_local)
        with self.assertRaisesRegex(RuntimeError, "Nothing to subtract"):
            builder._add_to_context(face, mode=Mode.SUBTRACT)
        with self.assertRaisesRegex(ValueError, "Mode.INTERSECT"):
            builder._add_to_context(face, mode=Mode.INTERSECT)
        builder._add_to_context(face, mode=Mode.REPLACE)
        self.assertAlmostEqual(builder.sheet_local.area, 100, 5)
        with self.assertRaisesRegex(ValueError, "only as cutters"):
            builder._add_to_context(Solid.make_box(1, 1, 1))

    def test_an_empty_builder_publishes_nothing(self):
        """Before anything is built the output is an empty Shell, as it is for
        every other Builder; the local shell is an empty Shell throughout."""
        with BuildSheet(thickness=1) as builder:
            self.assertTrue(builder.sheet.is_empty)
            self.assertFalse(builder.sheet_local)
        self.assertTrue(builder.sheet.is_empty)
        self.assertFalse(builder.sheet_local)

    def test_merge_coplanar_faces_leaves_non_face_fuse_result(self):
        faces = [Face.make_rect(10, 10), Pos(10, 0) * Face.make_rect(10, 10)]
        with patch.object(Face, "fuse", return_value=Compound(faces)):
            self.assertEqual(
                len(Shell._make_sheet(faces, merge_coplanar=True).faces()), 2
            )
        self.assertEqual(len(Shell._make_sheet(faces, merge_coplanar=True).faces()), 1)

    def test_base_from_sketch(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            self.assertIsInstance(bs.sheet_local, Shell)
            self.assertEqual(len(bs.sheet_local.faces()), 1)
            self.assertAlmostEqual(bs.sheet_local.area, 6000, 5)

        self.assertIsInstance(bs.sheet, Shell)
        self.assertAlmostEqual(materialize(bs).volume, 6000, 5)

    def test_base_with_hole(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            with BuildSketch(mode=Mode.SUBTRACT):
                Circle(10)

        expected_area = 100 * 60 - pi * 100
        self.assertAlmostEqual(bs.sheet.area, expected_area, 5)
        self.assertAlmostEqual(materialize(bs).volume, expected_area, 4)

    def test_touching_coplanar_sketches_merge(self):
        with BuildSheet(thickness=2) as bs:
            with BuildSketch():
                Rectangle(10, 10)
            with BuildSketch():
                with Locations((10, 0)):
                    Rectangle(10, 10)

        self.assertEqual(len(bs.sheet.faces()), 1)
        self.assertAlmostEqual(bs.sheet.area, 200, 5)
        self.assertAlmostEqual(materialize(bs).volume, 400, 5)

    def test_disconnected_addition_is_atomic(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(10, 10)
            original = bs.sheet_local
            with self.assertRaisesRegex(ValueError, "connected shell"):
                with BuildSketch():
                    with Locations((20, 0)):
                        Rectangle(10, 10)
            self.assertTrue(bs.sheet_local.is_same(original))
            self.assertAlmostEqual(bs.sheet_local.area, 100, 5)

    def test_defaults_and_invalid_parameters(self):
        with BuildSheet(thickness=1.5) as bs:
            with BuildSketch():
                Rectangle(10, 10)
        self.assertAlmostEqual(bs.bend_radius, 1.5, 5)
        self.assertAlmostEqual(bs.k_factor, 0.5, 5)
        self.assertEqual(bs.sheet_surface, SheetSurface.INSIDE)
        self.assertEqual(bs.sheet_parameters, SheetMetalParameters(thickness=1.5))

        custom = BuildSheet(thickness=1.5, bend_radius=2)
        self.assertEqual(
            custom.sheet_parameters,
            SheetMetalParameters(thickness=1.5, bend_radius=2),
        )
        self.assertEqual(custom.bend_radius, 2)

        with self.assertRaises(TypeError):
            BuildSheet()
        with self.assertRaises(ValueError):
            BuildSheet(thickness=0)
        with self.assertRaises(ValueError):
            BuildSheet(thickness=1, bend_radius=-1)
        with self.assertRaises(ValueError):
            BuildSheet(thickness=1, k_factor=1.5)
        with self.assertRaises(TypeError):
            BuildSheet(thickness=1, sheet_surface="inside")

    def test_workplane_placement(self):
        with BuildSheet(Plane.XZ, thickness=1) as bs:
            with BuildSketch():
                Rectangle(10, 10)

        self.assertAlmostEqual(bs.sheet_local.bounding_box().size.Z, 0, 5)
        self.assertAlmostEqual(bs.sheet.bounding_box().size.Y, 0, 5)
        material = materialize(bs)
        self.assertAlmostEqual(material.bounding_box().size.Y, 1, 5)
        self.assertAlmostEqual(material.volume, 100, 5)

    def test_reference_surface_offsets(self):
        expected_z = {
            SheetSurface.INSIDE: (-2, 0),
            SheetSurface.OUTSIDE: (0, 2),
            SheetSurface.MID: (-1, 1),
            SheetSurface.NEUTRAL: (-1.5, 0.5),
        }
        for sheet_surface, (min_z, max_z) in expected_z.items():
            with self.subTest(sheet_surface=sheet_surface):
                with BuildSheet(
                    thickness=2, sheet_surface=sheet_surface, k_factor=0.25
                ) as bs:
                    with BuildSketch():
                        Rectangle(10, 10)
                bbox = materialize(bs).bounding_box()
                self.assertAlmostEqual(bbox.min.Z, min_z, 5)
                self.assertAlmostEqual(bbox.max.Z, max_z, 5)

    def test_publishes_pending_sheet_to_build_part(self):
        with BuildPart() as parent:
            with BuildSheet(thickness=1) as bs:
                with BuildSketch():
                    Rectangle(10, 10)
            self.assertEqual(len(parent.pending_sheets), 1)
            pending_shell, pending_parameters = parent.pending_sheets[0]
            self.assertTrue(pending_shell.is_same(bs.sheet))
            self.assertEqual(pending_parameters, bs.sheet_parameters)
            self.assertFalse(parent.pending_faces)
            self.assertTrue(parent.part.is_empty)
            with self.assertRaisesRegex(ValueError, "amount isn't used"):
                thicken(amount=1)
            self.assertEqual(len(parent.pending_sheets), 1)
            with self.assertRaisesRegex(ValueError, "pending BuildSheet"):
                thicken(sheet_parameters=bs.sheet_parameters)
            self.assertEqual(len(parent.pending_sheets), 1)
            thicken()

        self.assertIsInstance(bs.sheet, Shell)
        self.assertAlmostEqual(parent.part.volume, 100, 5)
        self.assertFalse(parent.pending_sheets)

    def test_algebra_sheet_thicken_validation(self):
        sheet = Shell(Face.make_rect(10, 10))
        parameters = SheetMetalParameters(thickness=1)
        with self.assertRaisesRegex(ValueError, "empty sheet Shell"):
            thicken(Shell(), sheet_parameters=parameters)
        with self.assertRaisesRegex(ValueError, "amount isn't used"):
            thicken(sheet, amount=1, sheet_parameters=parameters)
        with self.assertRaisesRegex(TypeError, "SheetMetalParameters"):
            thicken(sheet, sheet_parameters="parameters")
        with self.assertRaisesRegex(ValueError, "normal_override and both"):
            thicken(sheet, both=True, sheet_parameters=parameters)
        with self.assertRaisesRegex(ValueError, "requires a sheet Shell"):
            thicken(Face.make_rect(10, 10), sheet_parameters=parameters)
        with self.assertRaisesRegex(ValueError, "amount must be provided"):
            thicken(Face.make_rect(10, 10))
        with self.assertRaisesRegex(ValueError, "face or sketch"):
            thicken(amount=1)
        with patch.object(
            Part, "is_valid", new_callable=PropertyMock, return_value=False
        ):
            with self.assertRaisesRegex(ValueError, "valid material"):
                thicken(sheet, sheet_parameters=parameters)


class TestInsert(unittest.TestCase):
    def test_insert_face(self):
        with BuildSheet(thickness=1) as bs:
            result = insert(Face.make_rect(10, 10))

        self.assertIsInstance(result, Compound)
        self.assertIsInstance(bs.sheet, Shell)
        self.assertAlmostEqual(bs.sheet.area, 100, 5)
        self.assertAlmostEqual(materialize(bs).volume, 100, 5)

    def test_insert_shell(self):
        reusable_sheet = Shell(Face.make_rect(10, 10))
        with BuildSheet(thickness=1) as bs:
            insert(reusable_sheet)

        self.assertEqual(len(bs.sheet.faces()), 1)
        self.assertAlmostEqual(materialize(bs).volume, 100, 5)

    def test_insert_build_sheet(self):
        with BuildSheet(thickness=1, sheet_surface=SheetSurface.NEUTRAL) as source:
            with BuildSketch():
                Rectangle(10, 10)

        with BuildSheet(thickness=1, sheet_surface=SheetSurface.NEUTRAL) as target:
            insert(source)

        self.assertAlmostEqual(target.sheet.area, source.sheet.area, 5)
        self.assertAlmostEqual(
            materialize(target).volume, materialize(source).volume, 5
        )

    def test_insert_uses_3d_rotation_and_locations(self):
        with BuildSheet(thickness=1) as bs:
            with Locations((0, 5, 0)):
                insert(Face.make_rect(10, 10), rotation=(90, 0, 0))

        bbox = bs.sheet.bounding_box()
        self.assertAlmostEqual(bbox.size.X, 10, 5)
        self.assertAlmostEqual(bbox.size.Y, 0, 5)
        self.assertAlmostEqual(bbox.size.Z, 10, 5)
        self.assertAlmostEqual(bbox.min.Y, 5, 5)
        self.assertAlmostEqual(materialize(bs).bounding_box().size.Y, 1, 5)

    def test_insert_rejects_solid_unless_subtracting(self):
        with BuildSheet(thickness=1):
            with self.assertRaisesRegex(ValueError, "only with Mode.SUBTRACT"):
                insert(Solid.make_box(1, 1, 1))

    def test_inserted_build_sheet_settings_must_match(self):
        with BuildSheet(thickness=1) as source:
            with BuildSketch():
                Rectangle(10, 10)

        with BuildSheet(thickness=2):
            with self.assertRaisesRegex(ValueError, "same sheet parameters"):
                insert(source)

        with BuildSheet(thickness=1, sheet_surface=SheetSurface.OUTSIDE):
            with self.assertRaisesRegex(ValueError, "same sheet parameters"):
                insert(source)

        with BuildSheet(
            thickness=1, sheet_surface=SheetSurface.NEUTRAL, k_factor=0.25
        ) as neutral_source:
            with BuildSketch():
                Rectangle(10, 10)
        with BuildSheet(thickness=1, sheet_surface=SheetSurface.NEUTRAL, k_factor=0.5):
            with self.assertRaisesRegex(ValueError, "same sheet parameters"):
                insert(neutral_source)

    def test_disconnected_insert_is_atomic(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(10, 10)
            original = bs.sheet_local
            disconnected = Face.make_rect(10, 10).translate((20, 0, 0))
            with self.assertRaisesRegex(ValueError, "connected shell"):
                insert(disconnected)
            self.assertTrue(bs.sheet_local.is_same(original))


class TestSolidCutters(unittest.TestCase):
    """Solids trim the reference shell, including across bends"""

    @staticmethod
    def flanged(cut=None):
        """A 100 x 60 base with one 20mm wall, optionally cut"""
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges().filter_by(GeomType.LINE).sort_by(Axis.Y)[-1],
                length=20,
            )
            if cut is not None:
                cut(bs)
        return bs.sheet

    @staticmethod
    def bend_center(bs):
        return bs.faces().filter_by(GeomType.CYLINDER)[0].center()

    def assertSheetGeometry(self, sheet):
        """Trimming must not change the supporting surfaces"""
        self.assertIsInstance(sheet, Shell)
        self.assertTrue(sheet.is_valid)
        self.assertEqual(len(sheet.shells()), 1)
        for face in sheet.faces():
            self.assertIn(face.geom_type, (GeomType.PLANE, GeomType.CYLINDER))

    def test_solid_punches_a_hole(self):
        punch = Pos(0, 0, -5) * Cylinder(4, 20)
        sheet = self.flanged(lambda bs: insert(punch, mode=Mode.SUBTRACT))

        self.assertSheetGeometry(sheet)
        self.assertEqual(sum(len(f.inner_wires()) for f in sheet.faces()), 1)
        self.assertAlmostEqual(sheet.area, self.flanged().area - pi * 16, 3)

    def test_solid_cuts_across_a_bend(self):
        """The cut splits the cylindrical face and both halves stay cylinders"""
        notch = Box(6, 30, 30)
        before = self.flanged()
        sheet = self.flanged(
            lambda bs: insert(
                Pos(0, self.bend_center(bs).Y, self.bend_center(bs).Z) * notch,
                mode=Mode.SUBTRACT,
            )
        )

        self.assertSheetGeometry(sheet)
        self.assertEqual(len(sheet.faces()), len(before.faces()) + 1)
        self.assertEqual(
            len(sheet.faces().filter_by(GeomType.CYLINDER)),
            len(before.faces().filter_by(GeomType.CYLINDER)) + 1,
        )
        self.assertLess(sheet.area, before.area)

    def test_solid_relief_notch_at_a_bend_end(self):
        notch = Box(6, 30, 30)
        sheet = self.flanged(
            lambda bs: insert(
                Pos(50, self.bend_center(bs).Y, self.bend_center(bs).Z) * notch,
                mode=Mode.SUBTRACT,
            )
        )

        self.assertSheetGeometry(sheet)
        self.assertLess(sheet.area, self.flanged().area)

    def test_cut_may_not_sever_the_sheet(self):
        sever = Pos(0, 0, -5) * Box(2, 200, 200)
        with self.assertRaisesRegex(ValueError, "connected shell"):
            self.flanged(lambda bs: insert(sever, mode=Mode.SUBTRACT))

    def test_solid_and_face_cutters_together(self):
        punch = Pos(0, 0, -5) * Cylinder(4, 20)
        circle = Pos(30, 0) * Circle(3).face()
        sheet = self.flanged(lambda bs: insert([circle, punch], mode=Mode.SUBTRACT))

        self.assertSheetGeometry(sheet)
        self.assertEqual(sum(len(f.inner_wires()) for f in sheet.faces()), 2)

    def test_solid_cutter_survives_thickening(self):
        punch = Pos(0, 0, -5) * Cylinder(4, 20)
        with BuildPart() as bp:
            with BuildSheet(thickness=1, bend_radius=2) as bs:
                with BuildSketch():
                    Rectangle(100, 60)
                flange(
                    bs.edges().filter_by(GeomType.LINE).sort_by(Axis.Y)[-1],
                    length=20,
                )
                insert(punch, mode=Mode.SUBTRACT)
            thicken()

        self.assertTrue(bp.part.is_valid)
        self.assertEqual(len(bp.part.solids()), 1)

    def test_solid_needs_subtract_mode(self):
        punch = Pos(0, 0, -5) * Cylinder(4, 20)
        for mode in (Mode.ADD, Mode.REPLACE):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "only with Mode.SUBTRACT"):
                    self.flanged(lambda bs: insert(punch, mode=mode))

    def test_face_cutter_coplanar_with_a_folded_wall(self):
        circle = Circle(3).face()

        def cut(bs):
            wall = max(bs.faces().filter_by(GeomType.PLANE), key=lambda f: f.center().Z)
            insert(Plane(wall) * circle, mode=Mode.SUBTRACT)

        sheet = self.flanged(cut)
        self.assertSheetGeometry(sheet)
        self.assertEqual(sum(len(f.inner_wires()) for f in sheet.faces()), 1)

    def test_face_cutter_matching_no_sheet_face_is_reported(self):
        """Previously a silent no-op"""
        orphan = Plane.XZ * Circle(3).face()
        with self.assertRaisesRegex(ValueError, "must be coplanar"):
            self.flanged(lambda bs: insert(orphan, mode=Mode.SUBTRACT))

    def test_part_objects_cut_as_solids(self):
        """Hole and friends work in BuildSheet now that Solids can cut"""
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            with GridLocations(50, 50, 2, 2):
                Hole(5)

        sheet = bs.sheet
        self.assertSheetGeometry(sheet)
        self.assertEqual(sum(len(f.inner_wires()) for f in sheet.faces()), 4)
        self.assertAlmostEqual(sheet.area, 100 * 60 - 4 * pi * 25, 5)

    def test_hole_through_a_flanged_sheet(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges().filter_by(GeomType.LINE).sort_by(Axis.Y)[-1],
                length=20,
            )
            with GridLocations(50, 50, 2, 2):
                Hole(5)

        self.assertSheetGeometry(bs.sheet)
        self.assertEqual(sum(len(f.inner_wires()) for f in bs.sheet.faces()), 4)

    def test_part_object_needs_subtract_mode(self):
        with self.assertRaisesRegex(ValueError, "only as cutters"):
            with BuildSheet(thickness=1) as bs:
                with BuildSketch():
                    Rectangle(100, 60)
                Box(10, 10, 20)

    def test_hole_without_a_sheet_reports_missing_depth(self):
        with self.assertRaisesRegex(ValueError, "No depth provided"):
            with BuildSheet(thickness=1):
                Hole(5)

    def test_holes_survive_thickening(self):
        with BuildPart() as bp:
            with BuildSheet(thickness=1, bend_radius=2) as bs:
                with BuildSketch():
                    Rectangle(100, 60)
                with GridLocations(50, 50, 2, 2):
                    Hole(5)
            thicken()

        self.assertTrue(bp.part.is_valid)
        self.assertAlmostEqual(bp.part.volume, 100 * 60 - 4 * pi * 25, 3)

    def test_repeated_face_cutter_is_accepted(self):
        circle = Circle(3).face()
        sheet = self.flanged(lambda bs: insert([circle, circle], mode=Mode.SUBTRACT))
        self.assertEqual(sum(len(f.inner_wires()) for f in sheet.faces()), 1)


class TestSketchObjectCutters(unittest.TestCase):
    """Sketch objects drawn in a BuildSheet trim the face they lie on, and
    never add to the sheet."""

    @staticmethod
    def flanged_tray() -> BuildSheet:
        bs = BuildSheet(thickness=1, bend_radius=2)
        bs.__enter__()
        with BuildSketch():
            Rectangle(100, 60)
        flange(bs.edges().sort_by(Axis.X)[-1], length=20)
        return bs

    def test_a_sketch_object_cuts_a_hole(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            with GridLocations(30, 30, 2, 2):
                Circle(3, mode=Mode.SUBTRACT)
        base = bs.sheet.faces()[0]
        self.assertEqual(len(base.inner_wires()), 4)
        self.assertAlmostEqual(base.area, 6000 - 4 * pi * 9, 4)
        self.assertTrue(materialize(bs).is_valid)

    def test_a_cutter_trims_the_face_it_is_drawn_on(self):
        bs = self.flanged_tray()
        with bs:
            wall = bs.flats().sort_by(Axis.Z)[-1]
            with Locations(Plane(wall)):
                Circle(3, mode=Mode.SUBTRACT)
        self.assertEqual(len(bs.sheet.flats().sort_by(Axis.Z)[-1].inner_wires()), 1)
        self.assertEqual(len(bs.sheet.flats().sort_by(Axis.Z)[0].inner_wires()), 0)

    def test_a_cutter_off_every_face_is_refused(self):
        # a slot drawn on the base plane but reaching past its edge trims the
        # base; one lying on no sheet face at all is refused, not ignored
        bs = self.flanged_tray()
        with bs:
            with Locations((50, 0)):
                Rectangle(20, 6, mode=Mode.SUBTRACT)
            self.assertEqual(len(bs.bends()), 1)
            self.assertAlmostEqual(bs.flats().sort_by(Axis.Z)[0].area, 6000 - 60, 4)
            with self.assertRaisesRegex(ValueError, "use a Solid to cut across"):
                with Locations(Plane.XY.offset(5)):
                    Circle(3, mode=Mode.SUBTRACT)

    def test_a_private_sketch_object_is_just_built(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            cutter = SlotCenterToCenter(20, 6, mode=Mode.PRIVATE)
            self.assertIsInstance(cutter, Sketch)
            self.assertEqual(len(bs.sheet.faces()[0].inner_wires()), 0)
            insert(cutter, mode=Mode.SUBTRACT)
        self.assertEqual(len(bs.sheet.faces()[0].inner_wires()), 1)

    def test_a_sketch_object_never_adds_material(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            for mode in (Mode.ADD, Mode.INTERSECT, Mode.REPLACE):
                with self.subTest(mode=mode):
                    with self.assertRaisesRegex(ValueError, "only as a cutter"):
                        Rectangle(10, 10, mode=mode)
            self.assertAlmostEqual(bs.sheet.faces()[0].area, 6000, 6)

    def test_a_cutter_needs_a_sheet(self):
        with BuildSheet(thickness=1):
            with self.assertRaisesRegex(RuntimeError, "Nothing to subtract"):
                Circle(3, mode=Mode.SUBTRACT)


class TestThickenReferenceSurface(unittest.TestCase):
    """Material is one solid whatever surface the shell represents"""

    @staticmethod
    def flanged():
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges().filter_by(GeomType.LINE).sort_by(Axis.Y)[-1],
                length=20,
            )
        return bs.sheet_local

    def test_every_reference_surface_gives_one_clean_solid(self):
        """MID and NEUTRAL used to fuse two thickened halves, which left the
        reference surface behind as interior faces"""
        sheet = self.flanged()
        counts = {}
        for surface in SheetSurface:
            with self.subTest(surface=surface):
                parameters = SheetMetalParameters(
                    thickness=1, bend_radius=2, sheet_surface=surface, k_factor=0.4
                )
                part = thicken(sheet, sheet_parameters=parameters)
                self.assertTrue(part.is_valid)
                self.assertEqual(len(part.solids()), 1)
                counts[surface] = len(part.faces())

        self.assertEqual(
            len(set(counts.values())),
            1,
            f"face counts differ by reference surface: {counts}",
        )

    def test_material_spans_the_reference_surface_for_mid(self):
        """A MID sheet carries half its thickness either side of the shell"""
        flat = Shell(Face.make_rect(100, 60))
        parameters = SheetMetalParameters(thickness=2, sheet_surface=SheetSurface.MID)
        box = thicken(flat, sheet_parameters=parameters).bounding_box()

        self.assertAlmostEqual(box.min.Z, -1, 5)
        self.assertAlmostEqual(box.max.Z, 1, 5)


class TestGenericOperations(unittest.TestCase):
    def test_chamfer_flange_vertices(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(bs.edges(), length=20, gaps=3.1)
            area_before = bs.sheet_local.area
            vertices = bs.faces().sort_by(Axis.Y).vertices().group_by(Axis.Z)[-1]
            result = chamfer(vertices, 10)

            self.assertIsInstance(result, Shell)
            self.assertLess(bs.sheet_local.area, area_before)
            self.assertTrue(bs.sheet_local.is_valid)
        self.assertTrue(materialize(bs).is_valid)

    def test_fillet_flange_vertices(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(bs.edges(), length=20, gaps=3.1)
            area_before = bs.sheet_local.area
            vertices = bs.faces().sort_by(Axis.Y).vertices().group_by(Axis.Z)[-1]
            result = fillet(vertices, 5)

            self.assertIsInstance(result, Shell)
            self.assertLess(bs.sheet_local.area, area_before)
            self.assertTrue(bs.sheet_local.is_valid)
        self.assertTrue(materialize(bs).is_valid)

    def test_algebra_chamfer_and_fillet_preserve_shell(self):
        for operation in (chamfer, fillet):
            with self.subTest(operation=operation.__name__):
                sheet = flange(
                    Rectangle(100, 60).edges(),
                    length=20,
                    radius=2,
                    gaps=3.1,
                    sheet_parameters=SheetMetalParameters(thickness=1),
                )
                vertices = (
                    sheet.faces().sort_by(Axis.Y)[-1].vertices().group_by(Axis.Z)[-1]
                )
                result = operation(vertices, 5)

                self.assertIsInstance(result, Shell)
                self.assertTrue(result.is_valid)
                self.assertLess(result.area, sheet.area)

    def test_algebra_chamfer_then_miter(self):
        sheet = flange(
            Rectangle(100, 60).edges(),
            length=20,
            radius=2,
            gaps=3.1,
            sheet_parameters=SheetMetalParameters(thickness=1),
        )
        sheet = chamfer(
            sheet.faces().sort_by(Axis.Y)[-1].vertices().group_by(Axis.Z)[-1],
            10,
        )
        result = miter(
            sheet.faces().sort_by(Axis.Y)[0].vertices().group_by(Axis.Z)[-1],
            20,
        )

        self.assertIsInstance(result, Shell)
        self.assertTrue(result.is_valid)

    def test_chamfer_and_fillet_reject_shared_vertices(self):
        for operation in (chamfer, fillet):
            with self.subTest(operation=operation.__name__):
                with BuildSheet(thickness=1, bend_radius=2) as bs:
                    with BuildSketch():
                        Rectangle(20, 10)
                    flange(right_edge(bs.sheet_local), length=5)
                    bend_vertex = (
                        bs.faces().filter_by(GeomType.CYLINDER)[0].vertices()[0]
                    )
                    with self.assertRaisesRegex(ValueError, "free boundary"):
                        operation(bend_vertex, 1)

    def test_mirror_preserves_sheet_normal(self):
        half = Face.make_rect(10, 10).translate((5, 0, 0))
        with BuildSheet(thickness=1) as bs:
            insert(half)
            result = mirror(half, about=Plane.YZ)

            self.assertIsInstance(result, Shell)
            self.assertAlmostEqual(result.area, 200, 5)
            self.assertGreater(result.face().normal_at().Z, 0)
        self.assertAlmostEqual(materialize(bs).volume, 200, 5)

    def test_split_sheet(self):
        for keep, expected_x in (
            (Keep.TOP, (0, 10)),
            (Keep.BOTTOM, (-10, 0)),
        ):
            with self.subTest(keep=keep):
                with BuildSheet(thickness=1) as bs:
                    with BuildSketch():
                        Rectangle(20, 10)
                    result = split(bisect_by=Plane.YZ, keep=keep)

                    self.assertIsInstance(result, Shell)
                    self.assertAlmostEqual(result.area, 100, 5)
                    self.assertAlmostEqual(
                        result.bounding_box().min.X, expected_x[0], 5
                    )
                    self.assertAlmostEqual(
                        result.bounding_box().max.X, expected_x[1], 5
                    )
                self.assertAlmostEqual(materialize(bs).volume, 100, 5)

    def test_split_sheet_validation_and_private_both(self):
        with BuildSheet(thickness=1) as builder:
            with BuildSketch():
                Rectangle(20, 10)
            face = builder.face()

            with self.assertRaisesRegex(ValueError, "Mode.REPLACE or Mode.PRIVATE"):
                split(face, bisect_by=Plane.YZ, mode=Mode.ADD)
            with self.assertRaisesRegex(ValueError, "only Face or Shell"):
                split(face.edges()[0], bisect_by=Plane.YZ)
            with self.assertRaisesRegex(ValueError, "current sheet"):
                split(Face.make_rect(5, 5), bisect_by=Plane.YZ)

            private_result = split(
                face,
                bisect_by=Plane.YZ,
                keep=Keep.BOTH,
                mode=Mode.PRIVATE,
            )
            self.assertIsInstance(private_result, Shell)
            self.assertAlmostEqual(private_result.area, face.area, 5)
            self.assertAlmostEqual(builder.sheet_local.area, face.area, 5)

            with patch.object(Face, "split", return_value=[face]):
                self.assertIsInstance(
                    split(face, bisect_by=Plane.YZ, mode=Mode.PRIVATE), Shell
                )
            with patch.object(Face, "split", return_value=Shell(face)):
                self.assertIsInstance(
                    split(face, bisect_by=Plane.YZ, mode=Mode.PRIVATE), Shell
                )
            with patch.object(Face, "split", return_value=None):
                with self.assertRaisesRegex(ValueError, "removed the entire sheet"):
                    split(face, bisect_by=Plane.YZ, mode=Mode.PRIVATE)


class TestFlange(unittest.TestCase):
    def test_outward_direction_handles_both_edge_orientations(self):
        face = Face.make_rect(20, 10)
        edges = list(face.edges())
        edges.append(edges[0].reversed())
        for edge in edges:
            outward, normal = _outward_direction(edge, face)
            self.assertFalse(
                face.is_inside(
                    edge.position_at(0.5) + outward * max(edge.length * 1e-5, 1e-5)
                )
            )
            self.assertAlmostEqual(normal.Z, 1, 6)

    def test_flange_surface_and_material(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            result = flange(right_edge(bs.sheet_local), length=10)
            self.assertIsInstance(result, Shell)
            self.assertEqual(len(result.faces().filter_by(GeomType.PLANE)), 2)
            self.assertEqual(len(result.faces().filter_by(GeomType.CYLINDER)), 1)

        sector = (pi / 4) * ((2 + 1) ** 2 - 2**2) * 60
        material = materialize(bs)
        self.assertAlmostEqual(material.volume, 6000 + sector + 600, 3)
        self.assertTrue(bs.sheet.is_valid)
        self.assertTrue(material.is_valid)
        bbox = material.bounding_box()
        self.assertAlmostEqual(bbox.max.Z, 12, 3)
        self.assertAlmostEqual(bbox.max.X, 53, 3)

    def test_positive_and_negative_direction(self):
        for angle in (90, -90):
            with self.subTest(angle=angle):
                with BuildSheet(thickness=1, bend_radius=2) as bs:
                    with BuildSketch():
                        Rectangle(20, 10)
                    flange(right_edge(bs.sheet_local), length=5, angle=angle)
                bbox = bs.sheet.bounding_box()
                if angle > 0:
                    self.assertGreater(bbox.max.Z, 0)
                    self.assertAlmostEqual(bbox.min.Z, 0, 5)
                else:
                    self.assertLess(bbox.min.Z, 0)
                    self.assertAlmostEqual(bbox.max.Z, 0, 5)

    def test_reference_surface_bend_radius(self):
        expected_positive = {
            SheetSurface.INSIDE: 2,
            SheetSurface.OUTSIDE: 3,
            SheetSurface.MID: 2.5,
            SheetSurface.NEUTRAL: 2.25,
        }
        expected_negative = {
            SheetSurface.INSIDE: 3,
            SheetSurface.OUTSIDE: 2,
            SheetSurface.MID: 2.5,
            SheetSurface.NEUTRAL: 2.75,
        }
        for angle, expected in ((90, expected_positive), (-90, expected_negative)):
            for sheet_surface, reference_radius in expected.items():
                with self.subTest(angle=angle, sheet_surface=sheet_surface):
                    with BuildSheet(
                        thickness=1,
                        bend_radius=2,
                        sheet_surface=sheet_surface,
                        k_factor=0.25,
                    ) as bs:
                        with BuildSketch():
                            Rectangle(20, 10)
                        flange(right_edge(bs.sheet_local), length=5, angle=angle)
                    cylinder = bs.sheet.faces().filter_by(GeomType.CYLINDER)[0]
                    self.assertAlmostEqual(cylinder.radius, reference_radius, 5)
                    self.assertTrue(materialize(bs).is_valid)

    def test_flange_gaps(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(right_edge(bs.sheet_local), length=10, gaps=(5, 10))

        trimmed = 60 - 5 - 10
        sector = (pi / 4) * ((2 + 1) ** 2 - 2**2) * trimmed
        self.assertAlmostEqual(materialize(bs).volume, 6000 + sector + 10 * trimmed, 3)

    def test_flange_multi_edge(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges().filter_by(GeomType.LINE),
                length=10,
                gaps=3.1,
            )

        self.assertEqual(len(bs.sheet.faces().filter_by(GeomType.CYLINDER)), 4)
        self.assertEqual(len(bs.sheet.faces().filter_by(GeomType.PLANE)), 5)
        self.assertTrue(materialize(bs).is_valid)

    def test_errors(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(20, 20)
            edge = right_edge(bs.sheet_local)
            with self.assertRaises(ValueError):
                flange(edge, length=0)
            with self.assertRaises(ValueError):
                flange(edge, length=5, angle=0)
            with self.assertRaises(ValueError):
                flange(edge, length=5, angle=271)
            with self.assertRaises(ValueError):
                flange(edge, length=5, radius=-1)
            with self.assertRaises(ValueError):
                flange(edge, length=5, gaps=15)
            with self.assertRaisesRegex(ValueError, "pair of numbers"):
                flange(edge, length=5, gaps=(1,))
            with self.assertRaisesRegex(ValueError, "pair of numbers"):
                flange(edge, length=5, gaps=(1, "2"))
            # a negative gap extends the bend past the edge, so it is allowed
            self.assertEqual(len(flange(edge, length=5, gaps=(-1, 0)).faces()), 3)

        with self.assertRaises(ValueError):
            flange([], length=5, sheet_parameters=SheetMetalParameters(thickness=1))
        with BuildSheet(thickness=1) as circular:
            with BuildSketch():
                Circle(10)
            with self.assertRaises(ValueError):
                flange(circular.edges()[0], length=5)

    def test_algebra_flange(self):
        sheet = Rectangle(100, 60)
        parameters = SheetMetalParameters(
            thickness=1,
            bend_radius=2,
            k_factor=0.4,
            sheet_surface=SheetSurface.OUTSIDE,
        )
        result = flange(right_edge(sheet), length=10, sheet_parameters=parameters)
        self.assertIsInstance(result, Shell)
        self.assertEqual(len(result.faces().filter_by(GeomType.CYLINDER)), 1)
        self.assertAlmostEqual(
            result.faces().filter_by(GeomType.CYLINDER)[0].radius, 3, 5
        )
        self.assertTrue(result.is_valid)

        with self.assertRaisesRegex(ValueError, "required in Algebra mode"):
            flange(right_edge(sheet), length=5)

    def test_algebra_flange_targets_and_validation(self):
        parameters = SheetMetalParameters(thickness=1)
        face = Face.make_rect(20, 10)
        result = flange(
            right_edge(face), length=5, radius=2, sheet_parameters=parameters
        )
        self.assertIsInstance(result, Shell)

        with self.assertRaisesRegex(ValueError, "Face, Sketch, or Shell"):
            flange(
                Edge.make_line((0, 0), (0, 10)),
                length=5,
                radius=2,
                sheet_parameters=parameters,
            )
        with self.assertRaisesRegex(TypeError, "SheetMetalParameters"):
            flange(right_edge(face), length=5, sheet_parameters="parameters")
        with self.assertRaises(TypeError):  # operations take no mode
            flange(
                right_edge(face),
                length=5,
                radius=2,
                sheet_parameters=parameters,
                mode=Mode.SUBTRACT,
            )

        shared_edge = next(
            edge
            for edge in result.edges().filter_by(GeomType.LINE)
            if len(topo_explore_connected_faces(edge, result)) == 2
        )
        with self.assertRaisesRegex(ValueError, "free sheet boundary"):
            flange(
                shared_edge,
                length=5,
                radius=2,
                sheet_parameters=parameters,
            )

    def test_builder_rejects_explicit_sheet_parameters(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(20, 20)
            with self.assertRaisesRegex(ValueError, "active BuildSheet"):
                flange(
                    right_edge(bs.sheet_local),
                    length=5,
                    sheet_parameters=SheetMetalParameters(thickness=1),
                )

    def test_coplanar_flanges_stay_separate_faces(self):
        """Flanges folded flat off adjacent walls overlap at the corners, and
        are sewn as the faces they are in Builder mode as in Algebra mode, so
        each corner can be mitered. The builder's coplanar merge is for sketch
        material arriving in pieces, not for an operation's output"""
        parameters = SheetMetalParameters(thickness=3, bend_radius=5)
        base = Shell([Rectangle(500, 500).face()])
        walls = flange(
            base.rims().filter_by(GeomType.LINE),
            220,
            gaps=1,
            sheet_parameters=parameters,
        )
        algebra = flange(
            walls.rims().group_by(Axis.Z)[-1], 25, gaps=1, sheet_parameters=parameters
        )

        with BuildSheet(thickness=3, bend_radius=5) as bs:
            with BuildSketch():
                Rectangle(500, 500)
            flange(bs.flats()[0].rims().filter_by(GeomType.LINE), 220, gaps=1)
            flange(bs.rims().group_by(Axis.Z)[-1], 25, gaps=1)
            self.assertEqual(len(bs.faces(Select.LAST)), 8)
            self.assertEqual(len(bs.flats().group_by(Axis.Z)[-1]), 4)
            outer = bs.rims().group_by(Axis.Z)[-1].filter_by(lambda e: e.length > 400)
            miter(outer.vertices(), 45)
        self.assertEqual(len(algebra.faces()), 17)
        self.assertEqual(len(algebra.flats().group_by(Axis.Z)[-1]), 4)
        self.assertEqual(len(bs.sheet.faces()), 17)
        mitered = bs.sheet.flats().group_by(Axis.Z)[-1]
        self.assertEqual(len(mitered), 4)
        for face in mitered:
            self.assertAlmostEqual(face.area, mitered[0].area, 5)
        self.assertTrue(bs.sheet.is_valid)


class TestFlangeNegativeGaps(unittest.TestCase):
    """A negative gap extends the bend and wall past the end of the edge"""

    @staticmethod
    def box(gaps, relieve=True):
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 100)
            flange(bs.rims(), 40, gaps=gaps)
            if relieve:
                corners = (
                    bs.flats().filter_by(Axis.Z).vertices().filter_by(Convexity.CONVEX)
                )
                corner_relief(corners, relief_type=ReliefType.ROUND, radius=5)
        return bs

    def test_a_wall_can_overhang_its_edge(self):
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 100)
            flange(bs.rims().sort_by(Axis.X)[-1], 40, gaps=-10)
            flat, _ = unfold()
        wall = bs.sheet.flats().sort_by(Axis.X)[-1]
        self.assertEqual(len(bs.sheet.faces()), 3)
        self.assertTrue(bs.sheet.is_valid)
        self.assertAlmostEqual(wall.bounding_box().size.Y, 120, 5)
        self.assertTrue(flat.is_valid)

    def test_a_closed_corner_with_a_clearance_and_a_relief(self):
        """Walls reaching to within a clearance of each other, the bends
        cleared by the relief, make a valid sheet that unfolds and thickens"""
        bs = self.box(gaps=-1.3)
        sheet = bs.sheet
        self.assertEqual(len(sheet.faces()), 9)
        self.assertTrue(sheet.is_valid)
        walls = sheet.flats().filter_by(Axis.Z, reverse=True)
        plus_x, plus_y = walls.sort_by(Axis.X)[-1], walls.sort_by(Axis.Y)[-1]
        self.assertAlmostEqual(plus_x.bounding_box().max.Y, 51.3, 5)
        # each wall stops 0.2 short of the other, so the ends are a diagonal apart
        self.assertAlmostEqual(plus_x.distance_to(plus_y), 0.2 * sqrt(2), 5)
        bends = sheet.faces().filter_by(GeomType.CYLINDER)
        self.assertEqual(
            len(bends.sort_by(Axis.X)[-1].intersect(bends.sort_by(Axis.Y)[-1]).edges()),
            0,
        )
        flat, _ = sheet.unfold(bs.sheet_parameters)
        self.assertTrue(flat.is_valid)
        with BuildPart() as bp:
            with BuildSheet(thickness=1.5, bend_radius=1.5) as inner:
                with BuildSketch():
                    Rectangle(100, 100)
                flange(inner.rims(), 40, gaps=-1.3)
                corners = (
                    inner.flats()
                    .filter_by(Axis.Z)
                    .vertices()
                    .filter_by(Convexity.CONVEX)
                )
                corner_relief(corners, relief_type=ReliefType.ROUND, radius=5)
            thicken()
        self.assertTrue(bp.part.is_valid)
        self.assertEqual(len(bp.part.solids()), 1)

    @staticmethod
    def doubled(flat) -> float:
        """How much of a flat pattern lies under more than one of its faces."""
        faces = flat.faces()
        union = faces[0].fuse(*faces[1:])
        return sum(precise_area(f) for f in faces) - precise_area(union)

    def test_flanges_extended_at_a_corner_are_mitered_on_the_blank(self):
        """Two flanges run past a corner would cover the same patch of the
        blank. Each is cut back to the bisector, so no material is there
        twice, and what is cut is the patch they shared"""
        allowance = pi / 2 * 2.25  # r=1.5, t=1.5, K=0.5
        # the shared patch is a kite: the gap squared times the tangent of
        # half the corner's angle
        for sides, shared in ((4, 1.3**2), (3, 1.3**2 * tan(radians(30)))):
            with self.subTest(sides=sides):
                with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
                    with BuildSketch():
                        RegularPolygon(60, sides)
                    base = bs.sheet.area
                    edge = bs.rims()[0].length
                    flange(bs.rims(), 40, gaps=-1.3)
                    flat, _ = unfold()
                self.assertTrue(bs.sheet.is_valid)
                self.assertAlmostEqual(self.doubled(flat), 0, 5)
                extended = sides * (edge + 2 * 1.3) * (allowance + 40)
                self.assertAlmostEqual(
                    precise_area(flat), base + extended - sides * shared, 4
                )

    def test_flanges_extended_toward_each_other_share_the_overlap(self):
        """Two flanges off edges in line, each run past its end into the
        other, are cut where they meet"""
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((0, 30)):
                    Rectangle(4, 10, mode=Mode.SUBTRACT)
            flange(bs.rims().group_by(Axis.Y)[-1], 20, gaps=(-3, -3))
            flat, _ = unfold()
        self.assertEqual(len(bs.bends()), 2)
        self.assertAlmostEqual(self.doubled(flat), 0, 5)

    def test_a_narrow_relief_runs_along_the_miter_through_the_bend(self):
        """A slot along the diagonal used to cut slivers off the doubled
        corner and was refused once it reached through the bend"""
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 100)
            flange(bs.rims(), 40, gaps=-1.3)
            corners = (
                bs.flats().filter_by(Axis.Z).vertices().filter_by(Convexity.CONVEX)
            )
            corner_relief(corners, relief_type=ReliefType.OBROUND, length=8, width=0.5)
            flat, _ = unfold()
        self.assertEqual(len(bs.sheet.faces()), 9)
        self.assertTrue(bs.sheet.is_valid)
        self.assertAlmostEqual(self.doubled(flat), 0, 5)

    def test_a_constant_width_relief_drops_what_it_cuts_free(self):
        """Formed, each mitered bend curls across the corner's mirror plane.
        The slot between the walls cuts those tips free, which used to be
        refused as a sheet in pieces; they fall out, and what is left of each
        flange keeps to its own side"""
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 100)
            flange(bs.rims(), 40, gaps=-1.4)
            crossing = self.across_the_miter(bs.sheet)
            corners = (
                bs.flats().filter_by(Axis.Z).vertices().filter_by(Convexity.CONVEX)
            )
            corner_relief(corners, relief_type=ReliefType.CONSTANT_WIDTH, depth=3)
            flat, _ = unfold()
        self.assertEqual(crossing, 2)
        self.assertEqual(self.across_the_miter(bs.sheet), 0)
        self.assertEqual(len(bs.sheet.faces()), 9)
        self.assertTrue(bs.sheet.is_valid)
        self.assertAlmostEqual(self.doubled(flat), 0, 5)

    @staticmethod
    def across_the_miter(sheet) -> int:
        """How many bends reach both sides of the mirror plane of the corner
        at (50, 50)."""
        count = 0
        for bend in sheet.faces().filter_by(GeomType.CYLINDER):
            sides = [v.X - v.Y for v in bend.vertices() if v.X > 49 and v.Y > 49]
            if sides and min(sides) < -1e-6 and max(sides) > 1e-6:
                count += 1
        return count

    def test_a_constant_width_relief_needs_a_gap_to_continue(self):
        bs = self.box(gaps=-1.5, relieve=False)
        corner = bs.flats().filter_by(Axis.Z).vertices().filter_by(Convexity.CONVEX)[0]
        with self.assertRaisesRegex(ValueError, "flanges touch at this corner"):
            corner_relief(
                corner,
                ReliefType.CONSTANT_WIDTH,
                depth=3,
                sheet_parameters=bs.sheet_parameters,
            )

    def test_walls_that_touch_close_the_sheet(self):
        """At exactly the radius the walls meet and are sewn together into a
        sharp corner with no bend in it, which the unfold refuses"""
        bs = self.box(gaps=-1.5)
        with self.assertRaisesRegex(ValueError, "joins two flats at 90° with no bend"):
            bs.sheet.unfold(bs.sheet_parameters)

    def test_a_set_back_bend_still_refuses_a_negative_gap(self):
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(100, 100)
            with self.assertRaisesRegex(ValueError, "leave gaps wider"):
                flange(bs.rims(), 40, gaps=-1, position=BendPosition.MATERIAL_INSIDE)


class TestFlangePosition(unittest.TestCase):
    """Where a flange's bend sits on the edge it grows from, and what that
    takes from the face behind the edge."""

    THICKNESS, RADIUS = 1, 2

    def flanged(self, position: BendPosition, angle: float = 90, **kwargs):
        with BuildSheet(thickness=self.THICKNESS, bend_radius=self.RADIUS) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                right_edge(bs.sheet_local),
                length=10,
                angle=angle,
                position=position,
                **kwargs,
            )
        return bs

    def setback(self, position: BendPosition) -> float:
        allowance = (self.RADIUS + 0.5 * self.THICKNESS) * pi / 2
        return {
            BendPosition.BEND_OUTSIDE: 0,
            BendPosition.CENTER: allowance / 2,
            BendPosition.MATERIAL_INSIDE: self.RADIUS,
            BendPosition.MATERIAL_OUTSIDE: self.RADIUS + self.THICKNESS,
        }[position]

    def test_the_bend_is_set_back_from_the_edge(self):
        for position in BendPosition:
            for angle in (90, -90):
                with self.subTest(position=position, angle=angle):
                    bs = self.flanged(position, angle)
                    base = bs.sheet.flats().sort_by(Axis.X)[0]
                    self.assertAlmostEqual(
                        base.bounding_box().max.X, 50 - self.setback(position), 6
                    )
                    self.assertEqual(len(bs.sheet.faces()), 3)
                    self.assertTrue(materialize(bs).is_valid)

    def test_the_mould_lines_land_on_the_edge(self):
        # the face was drawn to the corner of the part, so the wall's face on
        # that side stands exactly there, whichever way the flange folds
        for angle in (90, -90):
            with self.subTest(angle=angle):
                inside = materialize(self.flanged(BendPosition.MATERIAL_INSIDE, angle))
                self.assertAlmostEqual(inside.bounding_box().max.X, 51, 6)
                outside = materialize(
                    self.flanged(BendPosition.MATERIAL_OUTSIDE, angle)
                )
                self.assertAlmostEqual(outside.bounding_box().max.X, 50, 6)

    def test_the_blank_round_trips(self):
        allowance = (self.RADIUS + 0.5 * self.THICKNESS) * pi / 2
        for position in BendPosition:
            with self.subTest(position=position):
                bs = self.flanged(position)
                flat = unfold(bs.sheet, bs.sheet_parameters).flat
                length = 100 + 10 + allowance - self.setback(position)
                self.assertAlmostEqual(flat.bounding_box().size.X, length, 6)
                self.assertAlmostEqual(precise_area(flat), 60 * length, 4)

    def test_gaps_leave_the_face_beside_the_bend_alone(self):
        bs = self.flanged(BendPosition.MATERIAL_OUTSIDE, gaps=5)
        base = bs.sheet.flats().sort_by(Axis.X)[0]
        # the tabs beside the bend still reach the edge; only the bend's span
        # is notched back by the setback
        self.assertAlmostEqual(base.bounding_box().max.X, 50, 6)
        self.assertAlmostEqual(base.area, 6000 - 3 * 50, 6)
        self.assertAlmostEqual(bs.sheet.bends()[0].length, 50, 6)
        self.assertTrue(materialize(bs).is_valid)

    def test_the_outline_rolls_into_the_bend(self):
        with BuildSheet(thickness=1, bend_radius=5) as bs:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((47, 0)):
                    Circle(1, mode=Mode.SUBTRACT)
            # a 6 setback takes the face from x=44 on, hole and all
            flange(
                right_edge(bs.sheet_local),
                length=10,
                position=BendPosition.MATERIAL_OUTSIDE,
            )
        bend = bs.sheet.bends()[0]
        self.assertEqual(len(bend.inner_wires()), 1)
        self.assertEqual(len(bs.sheet.flats().sort_by(Axis.X)[0].inner_wires()), 0)
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        allowance = (5 + 0.5) * pi / 2
        self.assertAlmostEqual(precise_area(flat), 60 * (110 + allowance - 6) - pi, 4)
        self.assertTrue(materialize(bs).is_valid)

    def oblique(self, right=((100, 0),), **kwargs):
        """A face whose top rim slopes from (0, 70) to (100, 40), flanged
        along it; ``right`` is the outline from the origin round to the rim"""
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Polygon((0, 0), *right, (100, 40), (0, 70), align=None)
            rim = bs.edges().sort_by(Axis.Y)[-1]
            flange(rim, length=10, position=BendPosition.MATERIAL_OUTSIDE, **kwargs)
        return bs

    def test_a_rim_oblique_to_the_sides_leaves_no_sliver(self):
        """Squared off at the rim's ends, the strip a set back bend takes
        overhangs one side and stops short of the other, where a sliver of
        face would stand beside the bend; it runs to the face's outline at
        both ends instead"""
        bs = self.oblique()
        rim_length, setback = sqrt(100**2 + 30**2), 3
        base = bs.sheet.flats().sort_by(Axis.Z)[0]
        self.assertEqual(len(base.vertices()), 4)
        self.assertAlmostEqual(base.area, 100 * 55 - rim_length * setback, 6)
        self.assertEqual(len(bs.sheet.faces()), 3)
        self.assertTrue(materialize(bs).is_valid)
        # the blank is the face and the new material past its rim
        allowance = (2 + 0.5) * pi / 2
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        self.assertAlmostEqual(
            precise_area(flat), 100 * 55 + rim_length * (allowance - setback + 10), 4
        )

    def test_a_face_carrying_on_beside_the_bend_keeps_its_strip(self):
        """A gap, or a side leaning more than 45 degrees, is the face going
        on past the bend's end: what is beside the bend stays, for a relief"""
        rim_length, setback, gap = sqrt(100**2 + 30**2), 3, 5
        base = self.oblique(gaps=gap).sheet.flats().sort_by(Axis.Z)[0]
        self.assertAlmostEqual(
            base.area, 100 * 55 - (rim_length - 2 * gap) * setback, 6
        )
        # a side leaning 60 degrees from square to the rim keeps the corner
        along = Vector(100, -30).normalized()
        back = Vector(-30, -100).normalized()
        foot = (
            Vector(100, 40) + (back * cos(radians(60)) + along * sin(radians(60))) * 40
        )
        bs = self.oblique(right=((foot.X, 0), (foot.X, foot.Y)))
        base = bs.sheet.flats().sort_by(Axis.Z)[0]
        self.assertTrue(
            any((Vector(v) - Vector(100, 40)).length < 1e-6 for v in base.vertices())
        )

    def test_flanges_on_every_edge_share_the_face(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges(),
                length=10,
                gaps=3.1,
                position=BendPosition.MATERIAL_INSIDE,
            )
        self.assertEqual(len(bs.sheet.bends()), 4)
        self.assertEqual(len(bs.sheet.flats()), 5)
        base = bs.sheet.flats().sort_by(Axis.Z)[0]
        self.assertAlmostEqual(base.area, 6000 - 2 * 2 * (100 + 60 - 4 * 3.1), 6)
        material = materialize(bs)
        self.assertTrue(material.is_valid)
        self.assertAlmostEqual(material.bounding_box().max.X, 51, 6)

    def test_bends_that_would_take_the_same_material_are_refused(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            with self.assertRaisesRegex(ValueError, "gaps wider than 2"):
                flange(bs.edges(), length=10, position=BendPosition.MATERIAL_INSIDE)
            # enough of a gap for the two strips to miss each other
            flange(
                bs.edges(), length=10, gaps=2.5, position=BendPosition.MATERIAL_INSIDE
            )
        self.assertEqual(len(bs.sheet.bends()), 4)

    def test_a_face_shorter_than_the_setback_cannot_hold_the_bend(self):
        with BuildSheet(thickness=1, bend_radius=10) as bs:
            with BuildSketch():
                Rectangle(4, 60)
            with self.assertRaisesRegex(ValueError, "does not fit"):
                flange(
                    right_edge(bs.sheet_local),
                    length=10,
                    position=BendPosition.MATERIAL_OUTSIDE,
                )

    def test_validation(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            edge = right_edge(bs.sheet_local)
            with self.assertRaisesRegex(ValueError, "mould line"):
                flange(
                    edge, length=10, angle=180, position=BendPosition.MATERIAL_INSIDE
                )
            with self.assertRaisesRegex(TypeError, "BendPosition"):
                flange(edge, length=10, position="inside")
            # a 180 fold has no corner to place, but the bend still has a middle
            flange(edge, length=10, angle=180, position=BendPosition.CENTER)
        self.assertEqual(len(bs.sheet.bends()), 1)

    def test_algebra_mode_and_selection(self):
        parameters = SheetMetalParameters(thickness=1, bend_radius=2)
        result = flange(
            right_edge(Rectangle(100, 60)),
            length=10,
            position=BendPosition.MATERIAL_INSIDE,
            sheet_parameters=parameters,
        )
        self.assertIsInstance(result, Shell)
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(
            result.flats().sort_by(Axis.X)[0].bounding_box().max.X, 48, 6
        )
        self.assertEqual(len(result.rims()), 6)
        self.assertEqual(len(result.fold_lines()), 0)


class TestLengthFrom(unittest.TestCase):
    """Where a flange's length is measured from: the tangent line or one of
    the virtual sharps the drawing dimensions to."""

    def flanged(self, length_from: LengthFrom, angle: float = 90, **kwargs):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                right_edge(bs.sheet_local),
                length=10,
                angle=angle,
                length_from=length_from,
                **kwargs,
            )
        return bs

    def test_the_wall_ends_the_length_from_the_sharp(self):
        # The material lies below the reference surface, z in [-1, 0]. Folded up,
        # the inner faces meet at z=0, the outer at z=-1 and the tangent line is
        # z=2; folded down the sheet's other face is inside the bend, so the
        # inner faces meet at z=-1, the outer at z=0 and the tangent line is z=-3
        expected = {
            90: (12, 10, 9),
            -90: (13, 11, 10),
        }
        origins = (
            LengthFrom.TANGENT,
            LengthFrom.INNER_SHARP,
            LengthFrom.OUTER_SHARP,
        )
        for angle, tops in expected.items():
            for length_from, top in zip(origins, tops):
                with self.subTest(angle=angle, length_from=length_from):
                    material = materialize(self.flanged(length_from, angle))
                    bbox = material.bounding_box()
                    reach = bbox.max.Z if angle > 0 else -bbox.min.Z
                    self.assertAlmostEqual(reach, top, 6)
                    self.assertTrue(material.is_valid)

    def test_an_acute_fold_takes_the_sharp_from_its_tangent(self):
        bs = self.flanged(LengthFrom.OUTER_SHARP, angle=60)
        wall = bs.sheet.flats().sort_by(Axis.Z)[-1]
        self.assertAlmostEqual(wall.area / 60, 10 - 3 * tan(radians(30)), 6)
        bs = self.flanged(LengthFrom.INNER_SHARP, angle=60)
        wall = bs.sheet.flats().sort_by(Axis.Z)[-1]
        self.assertAlmostEqual(wall.area / 60, 10 - 2 * tan(radians(30)), 6)

    def test_drawing_dimensions_on_both_sides_of_the_bend(self):
        # the plate is drawn to the outer corner and the wall measured from it,
        # so the part is exactly 50 wide and 10 tall as the drawing says
        bs = self.flanged(
            LengthFrom.OUTER_SHARP, position=BendPosition.MATERIAL_OUTSIDE
        )
        bbox = materialize(bs).bounding_box()
        self.assertAlmostEqual(bbox.max.X, 50, 6)
        self.assertAlmostEqual(bbox.max.Z, 9, 6)
        self.assertAlmostEqual(bbox.min.Z, -1, 6)

    def test_validation(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            edge = right_edge(bs.sheet_local)
            with self.assertRaisesRegex(ValueError, "no wall"):
                flange(edge, length=3, length_from=LengthFrom.OUTER_SHARP)
            with self.assertRaisesRegex(ValueError, "mould line"):
                flange(edge, length=10, angle=180, length_from=LengthFrom.INNER_SHARP)
            with self.assertRaisesRegex(TypeError, "LengthFrom"):
                flange(edge, length=10, length_from="sharp")
            # a wall just longer than the setback is a wall
            flange(edge, length=3.001, length_from=LengthFrom.OUTER_SHARP)
        self.assertEqual(len(bs.sheet.flats()), 2)


class TestLengthMode(unittest.TestCase):
    """Which side of the triangle a wall makes with its face the length is:
    the wall, its height above the face or its run along it."""

    def flanged(self, length: float, length_mode: LengthMode, angle: float, **kwargs):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                right_edge(bs.sheet_local),
                length=length,
                angle=angle,
                length_mode=length_mode,
                **kwargs,
            )
        return bs

    def wall_of(self, bs: BuildSheet) -> float:
        # the wall is the smaller flat, whichever way it folds
        return bs.sheet.flats().sort_by(Face.area)[0].area / 60

    def test_the_height_and_run_are_the_sides_of_the_walls_triangle(self):
        # a 60 degree wall of 10 stands 10 sin 60 high and reaches 10 cos 60
        wall = self.wall_of(self.flanged(10, LengthMode.DIAGONAL, 60))
        for length_mode, side in (
            (LengthMode.VERTICAL, 10 * sin(radians(60))),
            (LengthMode.HORIZONTAL, 10 * cos(radians(60))),
        ):
            for angle in (60, -60):
                with self.subTest(length_mode=length_mode, angle=angle):
                    bs = self.flanged(side, length_mode, angle)
                    self.assertAlmostEqual(self.wall_of(bs), wall, 6)

    def test_a_square_wall_is_its_own_height(self):
        wall = self.wall_of(self.flanged(10, LengthMode.DIAGONAL, 90))
        self.assertAlmostEqual(
            self.wall_of(self.flanged(10, LengthMode.VERTICAL, 90)), wall, 6
        )

    def test_a_drawings_height_between_outside_faces(self):
        # the plate's outside face is at z=-1 and its sharp corner on the edge
        # at x=50; the wall's outside face stands 10 above the plate and the
        # square-cut end of the wall carries its inside face half a thickness
        # higher, to 9.5, and reaches 10 / tan 60 along the plate
        bs = self.flanged(
            10,
            LengthMode.VERTICAL,
            60,
            position=BendPosition.MATERIAL_OUTSIDE,
            length_from=LengthFrom.OUTER_SHARP,
        )
        bbox = materialize(bs).bounding_box()
        self.assertAlmostEqual(bbox.max.Z, 9 + cos(radians(60)), 6)
        self.assertAlmostEqual(bbox.max.X, 50 + 10 / tan(radians(60)), 6)

    def test_a_wall_leaning_back_still_has_a_run(self):
        # at 120 degrees the wall leans back over the plate; its run is taken
        # as a size, whichever way it goes
        wall = self.wall_of(self.flanged(10, LengthMode.DIAGONAL, 120))
        bs = self.flanged(10 * cos(radians(60)), LengthMode.HORIZONTAL, 120)
        self.assertAlmostEqual(self.wall_of(bs), wall, 6)

    def test_validation(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            edge = right_edge(bs.sheet_local)
            with self.assertRaisesRegex(ValueError, "no height"):
                flange(edge, length=10, angle=180, length_mode=LengthMode.VERTICAL)
            with self.assertRaisesRegex(ValueError, "no run"):
                flange(edge, length=10, angle=90, length_mode=LengthMode.HORIZONTAL)
            with self.assertRaisesRegex(TypeError, "LengthMode"):
                flange(edge, length=10, length_mode="vertical")
        self.assertEqual(len(bs.sheet.flats()), 1)


class TestJog(unittest.TestCase):
    """Stepping a sheet sideways through two opposite bends."""

    THICKNESS, RADIUS = 1, 2

    def parameters(self) -> SheetMetalParameters:
        return SheetMetalParameters(thickness=self.THICKNESS, bend_radius=self.RADIUS)

    def jogged(self, offset: float, angle: float = 90, **kwargs) -> BuildSheet:
        """A 100 x 60 plate split down the middle and jogged along the split."""
        with BuildSheet(thickness=self.THICKNESS, bend_radius=self.RADIUS) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            split(bs.faces()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            line = bs.flats().sort_by(Axis.X)[0].fold_lines()[0]
            jog(line, offset=offset, angle=angle, **kwargs)
        return bs

    def test_the_far_flat_steps_by_the_offset(self):
        for offset in (10, -10):
            for angle in (90, 60, 120):
                with self.subTest(offset=offset, angle=angle):
                    bs = self.jogged(offset, angle)
                    flats = bs.sheet.flats().sort_by(Axis.X)
                    self.assertEqual(len(flats), 3)
                    self.assertEqual(len(bs.sheet.bends()), 2)
                    self.assertAlmostEqual(flats[0].center().Z, 0, 6)
                    self.assertAlmostEqual(flats[-1].center().Z, offset, 6)
                    self.assertAlmostEqual(flats[-1].normal_at().Z, 1, 6)
                    self.assertTrue(materialize(bs).is_valid)

    def test_the_run_makes_up_what_the_bends_do_not_climb(self):
        # both bends of a square jog climb one reference radius each, 2 for the
        # bend toward the normal and 3 for the one away from it
        bs = self.jogged(10)
        run = bs.sheet.flats().sort_by(Axis.X)[1]
        self.assertAlmostEqual(run.area / 60, 10 - (2 + 3), 6)
        self.assertAlmostEqual(abs(run.normal_at().X), 1, 6)
        # at 60 degrees the bends climb (2 + 3)(1 - cos 60) and the run the rest
        run = self.jogged(10, 60).sheet.flats().sort_by(Axis.X)[1]
        self.assertAlmostEqual(
            run.area / 60, (10 - 5 * (1 - cos(radians(60)))) / sin(radians(60)), 6
        )

    def test_the_blank_round_trips(self):
        for offset, angle in ((10, 90), (-10, 60), (10, 120)):
            with self.subTest(offset=offset, angle=angle):
                bs = self.jogged(offset, angle)
                flat = unfold(bs.sheet, bs.sheet_parameters).flat
                self.assertAlmostEqual(flat.bounding_box().size.X, 100, 6)
                self.assertAlmostEqual(precise_area(flat), 6000, 4)

    def test_the_far_flat_is_carried_not_turned(self):
        # what the far flat gives up to the bends and the run, less how far the
        # jog carries across, is how much it is drawn back
        bs = self.jogged(10)
        allowance = (self.RADIUS + 0.5 * self.THICKNESS) * pi / 2
        consumed = 2 * allowance + 5
        reach = 2 + 3
        far = bs.sheet.flats().sort_by(Axis.X)[-1]
        self.assertAlmostEqual(far.bounding_box().max.X, 50 + reach - consumed, 6)
        self.assertAlmostEqual(far.bounding_box().min.X, reach, 6)

    def test_a_jog_carries_what_is_attached(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            split(bs.flats().sort_by(Axis.Z)[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            line = bs.flats().sort_by(Axis.X)[0].fold_lines()[0]
            jog(line, offset=10)
        wall = bs.sheet.flats().sort_by(Axis.Z)[-1]
        self.assertAlmostEqual(wall.bounding_box().min.Z, 10 + 2, 6)
        self.assertEqual(len(bs.sheet.bends()), 3)
        self.assertTrue(materialize(bs).is_valid)

    def test_position_sets_the_first_bend_back(self):
        bs = self.jogged(10, position=BendPosition.MATERIAL_INSIDE)
        near = bs.sheet.flats().sort_by(Axis.X)[0]
        self.assertAlmostEqual(near.bounding_box().max.X, -2, 6)
        self.assertAlmostEqual(bs.sheet.flats().sort_by(Axis.X)[-1].center().Z, 10, 6)
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        self.assertAlmostEqual(precise_area(flat), 6000, 4)

    def test_a_jog_off_a_free_edge_is_a_stepped_flange(self):
        allowance = (self.RADIUS + 0.5 * self.THICKNESS) * pi / 2
        for position, setback in (
            (BendPosition.BEND_OUTSIDE, 0),
            (BendPosition.MATERIAL_INSIDE, 2),
        ):
            with self.subTest(position=position):
                with BuildSheet(thickness=1, bend_radius=2) as bs:
                    with BuildSketch():
                        Rectangle(100, 60)
                    jog(
                        right_edge(bs.sheet_local),
                        offset=10,
                        length=15,
                        gaps=5,
                        position=position,
                    )
                self.assertEqual(len(bs.sheet.bends()), 2)
                self.assertEqual(len(bs.sheet.flats()), 3)
                far = bs.sheet.flats().sort_by(Axis.X)[-1]
                self.assertAlmostEqual(far.center().Z, 10, 6)
                self.assertAlmostEqual(
                    far.bounding_box().max.X, 50 - setback + 5 + 15, 6
                )
                self.assertAlmostEqual(far.bounding_box().size.Y, 50, 6)
                flat = unfold(bs.sheet, bs.sheet_parameters).flat
                self.assertAlmostEqual(
                    precise_area(flat),
                    6000 + 50 * (2 * allowance + 5 + 15 - setback),
                    4,
                )
                self.assertTrue(materialize(bs).is_valid)

    def test_algebra_mode(self):
        halves = Shell._make_sheet(
            [Pos(-25, 0) * Face.make_rect(50, 60), Pos(25, 0) * Face.make_rect(50, 60)]
        )
        line = halves.flats().sort_by(Axis.X)[0].fold_lines()[0]
        result = jog(line, offset=8, sheet_parameters=self.parameters())
        self.assertIsInstance(result, Shell)
        self.assertEqual(len(result.bends()), 2)
        self.assertAlmostEqual(result.flats().sort_by(Axis.X)[-1].center().Z, 8, 6)
        stepped = jog(
            right_edge(halves), offset=8, length=10, sheet_parameters=self.parameters()
        )
        self.assertEqual(len(stepped.bends()), 2)
        self.assertAlmostEqual(stepped.bounding_box().max.X, 50 + 5 + 10, 6)
        with self.assertRaisesRegex(ValueError, "required in Algebra mode"):
            jog(line, offset=8)

    def test_validation(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            rim = right_edge(bs.sheet_local)
            with self.assertRaisesRegex(ValueError, "positive length"):
                jog(rim, offset=10)
            with self.assertRaisesRegex(ValueError, "non-zero"):
                jog(rim, offset=0, length=10)
            with self.assertRaisesRegex(ValueError, "in \\(0, 180\\)"):
                jog(rim, offset=10, angle=-90, length=10)
            with self.assertRaisesRegex(ValueError, "offset must exceed"):
                jog(rim, offset=1, length=10)
            with self.assertRaisesRegex(ValueError, "at least one edge"):
                jog([], offset=10, length=10)
            with self.assertRaisesRegex(TypeError, "BendPosition"):
                jog(rim, offset=10, length=10, position="inside")
            split(bs.faces()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            line = bs.flats().sort_by(Axis.X)[0].fold_lines()[0]
            with self.assertRaisesRegex(ValueError, "not a fold line"):
                jog(line, offset=10, length=10)
            with self.assertRaisesRegex(ValueError, "not a fold line"):
                jog(line, offset=10, gaps=2)
            with self.assertRaisesRegex(ValueError, "selected through a face"):
                jog(bs.fold_lines()[0], offset=10)
            with self.assertRaisesRegex(ValueError, "single fold line"):
                jog([line, right_edge(bs.sheet_local)], offset=10)
            with self.assertRaisesRegex(ValueError, "does not fit"):
                jog(line, offset=200)
            with self.assertRaisesRegex(ValueError, "must be straight"):
                jog(Edge.make_circle(5), offset=10, length=10)


class TestUnfoldOperation(unittest.TestCase):
    """The operation supplies the parameters the bare method leaves optional"""

    @staticmethod
    def flanged(k_factor=0.4):
        parameters = SheetMetalParameters(thickness=1, bend_radius=2, k_factor=k_factor)
        base = Rectangle(100, 60).face()
        sheet = flange(
            Shell([base]).edges().filter_by(Axis.X).sort_by(Axis.Y)[-1],
            length=20,
            sheet_parameters=parameters,
        )
        return sheet, parameters

    def test_matches_the_method_given_parameters(self):
        sheet, parameters = self.flanged()
        self.assertAlmostEqual(
            unfold(sheet, sheet_parameters=parameters).flat.area,
            sheet.unfold(parameters).flat.area,
            5,
        )

    def test_algebra_mode_requires_parameters(self):
        """Without them the method would develop at the geometric radius,
        giving a pattern that folds back to the wrong part"""
        sheet, _ = self.flanged()
        with self.assertRaisesRegex(ValueError, "required in Algebra mode"):
            unfold(sheet)

    def test_builder_mode_supplies_parameters(self):
        with BuildSheet(thickness=1, bend_radius=2, k_factor=0.4) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(bs.edges().filter_by(GeomType.LINE).sort_by(Axis.Y)[-1], length=20)
            flat = unfold().flat

        sheet, parameters = self.flanged()
        self.assertAlmostEqual(flat.area, sheet.unfold(parameters).flat.area, 5)

    def test_builder_mode_rejects_explicit_parameters(self):
        _, parameters = self.flanged()
        with self.assertRaisesRegex(ValueError, "supplied by the active"):
            with BuildSheet(thickness=1, bend_radius=2) as bs:
                with BuildSketch():
                    Rectangle(100, 60)
                unfold(sheet_parameters=parameters)

    def test_input_validation(self):
        _, parameters = self.flanged()
        with self.assertRaisesRegex(ValueError, "requires a sheet Shell"):
            unfold()
        with self.assertRaisesRegex(ValueError, "takes a sheet Shell"):
            unfold(Face.make_rect(10, 10), sheet_parameters=parameters)
        with self.assertRaisesRegex(ValueError, "empty sheet Shell"):
            unfold(Shell(), sheet_parameters=parameters)

    def test_flat_pattern_lands_on_plane_xy(self):
        """Each face is developed in the parameter space of a Plane.XY surface,
        so the pattern is built there rather than transformed there afterwards -
        the traversal root only sets connectivity order, not the result plane"""
        sheet, parameters = self.flanged()
        reference = unfold(sheet, sheet_parameters=parameters).flat

        placements = {
            "translated": Pos(500, 300, 200) * sheet,
            "rotated": Rot(30, 40, 50) * sheet,
            "both": Pos(10, 20, 30) * Rot(15, 25, 35) * sheet,
        }
        for label, placed in placements.items():
            with self.subTest(placement=label):
                flat = unfold(placed, sheet_parameters=parameters).flat
                box = flat.bounding_box()
                self.assertAlmostEqual(box.size.Z, 0, 5)
                self.assertAlmostEqual(box.min.Z, 0, 5)
                # the pattern is normalized, not left where the shell sat
                self.assertAlmostEqual(flat.area, reference.area, 5)
                self.assertAlmostEqual(box.min.X, reference.bounding_box().min.X, 5)

    def test_align_places_the_pattern_within_plane_xy(self):
        sheet, parameters = self.flanged()
        loose = unfold(sheet, sheet_parameters=parameters).flat.bounding_box()

        cornered = unfold(
            sheet, sheet_parameters=parameters, align=Align.MIN
        ).flat.bounding_box()
        self.assertAlmostEqual(cornered.min.X, 0, 5)
        self.assertAlmostEqual(cornered.min.Y, 0, 5)
        self.assertAlmostEqual(cornered.size.X, loose.size.X, 5)
        self.assertAlmostEqual(cornered.size.Y, loose.size.Y, 5)

        centred = unfold(
            sheet, sheet_parameters=parameters, align=Align.CENTER
        ).flat.bounding_box()
        self.assertAlmostEqual(centred.center().X, 0, 5)
        self.assertAlmostEqual(centred.center().Y, 0, 5)

        mixed = unfold(
            sheet, sheet_parameters=parameters, align=(Align.MIN, Align.CENTER)
        ).flat.bounding_box()
        self.assertAlmostEqual(mixed.min.X, 0, 5)
        self.assertAlmostEqual(mixed.center().Y, 0, 5)

    def test_align_defaults_to_leaving_the_pattern_in_place(self):
        """Align.NONE keeps the pattern registered with the source sheet"""
        sheet, parameters = self.flanged()
        default = unfold(sheet, sheet_parameters=parameters).flat.bounding_box()
        explicit = unfold(
            sheet, sheet_parameters=parameters, align=Align.NONE
        ).flat.bounding_box()
        as_none = unfold(
            sheet, sheet_parameters=parameters, align=None
        ).flat.bounding_box()

        for other in (explicit, as_none):
            self.assertAlmostEqual(other.min.X, default.min.X, 5)
            self.assertAlmostEqual(other.min.Y, default.min.Y, 5)
        self.assertNotAlmostEqual(default.min.X, 0, 5)

    def test_a_shell_of_bends_alone_cannot_be_unfolded(self):
        """The development is seeded from a planar face"""
        arc = Edge.make_circle(20, Plane.XY, 0, 120)
        rolled = Shell([Face.extrude(arc, (0, 0, 40))])
        _, parameters = self.flanged()
        with self.assertRaisesRegex(ValueError, "at least one planar face"):
            unfold(rolled, sheet_parameters=parameters)

    def test_a_flange_into_a_hole_unfolds_into_it(self):
        """A hole's flange folds inward, so it develops into the hole rather
        than back over the sheet - which the plate's centre of mass, sitting
        inside the hole, is no guide to."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((25, 0)):
                    Rectangle(25, 25, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges(), length=10, gaps=3.5)
            flat = unfold().flat

        plate = max(flat.faces(), key=lambda f: f.area)
        for face in flat.faces():
            if face.is_same(plate):
                continue
            box = face.bounding_box()
            self.assertGreaterEqual(box.min.X, 12.5 - 1e-6)
            self.assertLessEqual(box.max.X, 37.5 + 1e-6)
            self.assertGreaterEqual(box.min.Y, -12.5 - 1e-6)
            self.assertLessEqual(box.max.Y, 12.5 + 1e-6)

        part = thicken(builder.sheet_local, sheet_parameters=builder.sheet_parameters)
        self.assertAlmostEqual(part.volume, flat.area, 6)

    def test_flat_pattern_area_times_thickness_is_the_volume(self):
        """Exact only at k=0.5, where the neutral and mid surfaces coincide"""
        sheet, parameters = self.flanged(k_factor=0.5)
        self.assertAlmostEqual(
            thicken(sheet, sheet_parameters=parameters).volume,
            unfold(sheet, sheet_parameters=parameters).flat.area * parameters.thickness,
            5,
        )


def precise_area(shape) -> float:
    """Area integrated to 1e-9; the default integrator loses ~1e-4 on B-spline
    bounded faces, which the rolled bend faces are."""
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape.wrapped, props, 1e-9)
    return props.Mass()


class TestUnfoldFaceMap(unittest.TestCase):
    """Each face of the pattern says what it developed from"""

    @staticmethod
    def two_flanges():
        """A base with a flange folded up on +X and one folded down on -X"""
        with BuildSheet(thickness=1, bend_radius=2, k_factor=0.4) as bs:
            with BuildSketch():
                Rectangle(40, 30)
            flange(bs.rims().sort_by(Axis.X)[-1], length=10, angle=90)
            flange(bs.rims().sort_by(Axis.X)[0], length=10, angle=-90)
            output = unfold(align=Align.MIN)
        return bs, output

    def test_every_face_has_an_entry_naming_its_source(self):
        bs, (flat, face_map) = self.two_flanges()
        self.assertIsInstance(flat, Shell)
        self.assertEqual(len(face_map), 5)
        self.assertTrue(all(face in face_map for face in flat.faces()))
        for face in flat.faces():
            sheet_face = face_map[face].sheet_face
            self.assertTrue(any(sheet_face.is_same(f) for f in bs.sheet_local.faces()))
        self.assertEqual(sum(face_map[face].is_bend for face in flat.faces()), 2)

        base = face_map[flat.faces().sort_by(Face.area)[-1]]
        self.assertFalse(base.is_bend)
        self.assertEqual(base.angle, 0)
        self.assertIsNone(base.bend_line)
        self.assertFalse(base.up)

        stranger = Face.make_rect(1, 1)
        self.assertNotIn(stranger, face_map)
        self.assertIsNone(face_map.get(stranger))
        self.assertNotIn("not a face", face_map)

    def test_a_bend_carries_its_angle_radii_line_and_direction(self):
        _, (flat, face_map) = self.two_flanges()
        strips = [face for face in flat.faces() if face_map[face].is_bend]
        up = [face_map[s] for s in strips if face_map[s].up]
        down = [face_map[s] for s in strips if not face_map[s].up]
        self.assertEqual((len(up), len(down)), (1, 1))
        for strip in strips:
            record = face_map[strip]
            self.assertAlmostEqual(record.angle, 90, 5)
            self.assertAlmostEqual(record.inside_radius, 2, 5)
            self.assertAlmostEqual(record.neutral_radius, 2.4, 5)
            # the bend line runs down the middle of the strip, on the pattern
            self.assertAlmostEqual(record.bend_line.length, 30, 5)
            self.assertAlmostEqual(record.bend_line.center(), strip.center(), 5)
        # the flange folded up is the one on +X
        self.assertGreater(up[0].bend_line.center().X, down[0].bend_line.center().X)

    def test_the_lookup_survives_moving_the_pattern(self):
        _, (flat, face_map) = self.two_flanges()
        moved = Pos(5, 7, 0) * flat
        self.assertTrue(all(face in face_map for face in moved.faces()))

    def test_the_map_copies_and_pickles(self):
        """copy, deepcopy and pickle rebuild a dict subclass through
        __setitem__, which on a FaceMap expects a Face; the map rebuilds from
        its stored keys instead and still answers for the pattern's faces"""
        _, (flat, face_map) = self.two_flanges()
        for name, duplicate in (
            ("copy", copy.copy(face_map)),
            ("deepcopy", copy.deepcopy(face_map)),
            ("pickle", pickle.loads(pickle.dumps(face_map))),
        ):
            with self.subTest(name):
                self.assertIsInstance(duplicate, FaceMap)
                self.assertIsNot(duplicate, face_map)
                self.assertEqual(len(duplicate), len(face_map))
                for face in flat.faces():
                    self.assertIn(face, duplicate)
                    self.assertEqual(duplicate[face].is_bend, face_map[face].is_bend)
        # a shallow copy shares the records, a deep copy does not
        face = flat.faces()[0]
        self.assertIs(copy.copy(face_map)[face], face_map[face])
        self.assertIsNot(copy.deepcopy(face_map)[face], face_map[face])

    def test_bend_lines_follow_the_alignment(self):
        sheet, parameters = TestUnfoldOperation.flanged()
        loose = unfold(sheet, sheet_parameters=parameters)
        cornered = unfold(sheet, sheet_parameters=parameters, align=Align.MIN)
        shift = cornered.flat.bounding_box().min - loose.flat.bounding_box().min
        self.assertGreater(shift.length, 1)
        loose_lines = [r.bend_line for r in loose.face_map.values() if r.is_bend]
        cornered_lines = [r.bend_line for r in cornered.face_map.values() if r.is_bend]
        self.assertEqual(len(loose_lines), 1)
        self.assertEqual(len(cornered_lines), 1)
        self.assertAlmostEqual(
            loose_lines[0].center() + shift, cornered_lines[0].center(), 5
        )

    def test_a_zero_k_factor_unfold_reports_the_source_radius(self):
        """With a K-factor of zero a bend develops at its inside radius, here
        the radius of its reference face, and the record reports that for both"""
        sheet, parameters = TestUnfoldOperation.flanged()
        geometric = SheetMetalParameters(
            thickness=parameters.thickness,
            k_factor=0,
            sheet_surface=SheetSurface.INSIDE,
        )
        _, faces = sheet.unfold(geometric)
        (record,) = [r for r in faces.values() if r.is_bend]
        self.assertAlmostEqual(record.inside_radius, 2, 5)
        self.assertAlmostEqual(record.neutral_radius, 2, 5)

    def test_the_bend_line_spans_the_material_and_crosses_holes(self):
        """The bend line is one physical line: it ends where the strip's
        material ends, square or not, and a hole across the bend interrupts
        the strip but not the line"""

        def bend_record(cutter=None, position=BendPosition.BEND_OUTSIDE, outline=None):
            with BuildSheet(thickness=1, bend_radius=10) as bs:
                with BuildSketch():
                    if outline is None:
                        Rectangle(40, 30)
                    else:
                        outline()
                flange(bs.rims().sort_by(Axis.Y)[0], length=10, position=position)
                if cutter is not None:
                    cutter()
                flat, face_map = unfold()
            (strip,) = [f for f in flat.faces() if face_map[f].is_bend]
            return strip, face_map[strip].bend_line

        # the bend is on the -Y edge at y=-15, its arc centred at (x, -15, 10);
        # a cylinder at 45 degrees through the arc cuts a hole in the 40 wide
        # strip. It is placed a little off the arc's middle so that its own
        # seam edge does not land on the bend's mid-line and split the face
        def one_hole():
            with Locations(Pos(0, -22.4, 2.6)):
                Cylinder(3, 40, rotation=(45, 0, 0), mode=Mode.SUBTRACT)

        def two_holes():
            with Locations(Pos(-8, -22.4, 2.6), Pos(8, -22.4, 2.6)):
                Cylinder(2.5, 40, rotation=(45, 0, 0), mode=Mode.SUBTRACT)

        def end_notch():
            with Locations(Pos(19, -22.4, 2.6)):
                Cylinder(3, 40, rotation=(45, 0, 0), mode=Mode.SUBTRACT)

        strip, line = bend_record()
        self.assertAlmostEqual(line.length, 40, 5)

        for name, cutter, holes in (
            ("one hole", one_hole, 1),
            ("two holes", two_holes, 2),
        ):
            with self.subTest(name):
                strip, line = bend_record(cutter)
                self.assertEqual(len(strip.inner_wires()), holes)
                self.assertIsInstance(line, Edge)
                # the line still runs the full width, over the holes
                self.assertAlmostEqual(line.length, 40, 5)
                self.assertGreater(len(line.intersect(strip).edges()), holes)
                for t in (0, 1):
                    self.assertLess(strip.distance_to(line.position_at(t)), 1e-6)

        strip, line = bend_record(end_notch)
        self.assertEqual(len(strip.inner_wires()), 0)
        self.assertLess(line.length, 40 - 2)  # stops at the notch
        for t in (0, 1):
            self.assertLess(strip.distance_to(line.position_at(t)), 1e-6)

        # a set-back bend takes its strip out of a trapezoid, so the strip's
        # ends are oblique and the line is shorter than the cylinder's span
        strip, line = bend_record(
            position=BendPosition.MATERIAL_INSIDE,
            outline=lambda: Trapezoid(40, 30, 60),
        )
        self.assertLess(line.length, 40)
        self.assertGreater(line.length, 36)
        for t in (0, 1):
            self.assertLess(strip.distance_to(line.position_at(t)), 1e-6)


class TestBendOutline(unittest.TestCase):
    """The strip a bend consumes rolls up with whatever the blank's outline does
    across it, so folding is an isometry of the blank: the folded NEUTRAL shell
    has the blank's area, and unfolding any surface gives the blank back."""

    @staticmethod
    def outlines() -> dict[str, Sketch]:
        with BuildSketch() as plain:
            Rectangle(40, 40)
        with BuildSketch() as tapered:
            Polygon((-20, -20), (20, -20), (14, 20), (-14, 20), align=None)
        with BuildSketch() as rounded:
            Rectangle(40, 40)
            fillet(rounded.vertices().sort_by_distance((20, -20, 0))[0], 20)
        with BuildSketch() as notched:
            Rectangle(40, 40)
            with Locations((20, 0)):
                Circle(3, mode=Mode.SUBTRACT)
        with BuildSketch() as holed:
            Rectangle(40, 40)
            Circle(1, mode=Mode.SUBTRACT)
        return {
            "plain": plain.sketch,
            "tapered": tapered.sketch,
            "rounded": rounded.sketch,
            "notched": notched.sketch,
            "holed": holed.sketch,
        }

    @staticmethod
    def fold(blank: Sketch, angle: float, surface: SheetSurface) -> BuildSheet:
        with BuildSheet(
            thickness=1, bend_radius=2, k_factor=0.4, sheet_surface=surface
        ) as sheet:
            insert(blank, mode=Mode.REPLACE)
            split(sheet.faces()[0], bisect_by=Plane.XZ, keep=Keep.BOTH)
            fold_line = (
                sheet.faces()
                .sort_by(Axis.Y)[-1]
                .edges()
                .filter_by(Axis.X)
                .sort_by(Axis.Y)[0]
            )
            bend(fold_line, angle=angle, position=BendPosition.CENTER)
        return sheet

    def test_folding_is_an_isometry_of_the_blank(self):
        """Only the NEUTRAL surface bent toward its normal is the neutral fibre
        itself, so only there does the folded shell keep the blank's area."""
        for name, blank in self.outlines().items():
            with self.subTest(outline=name):
                sheet = self.fold(blank, 90, SheetSurface.NEUTRAL)
                self.assertTrue(sheet.sheet.is_valid)
                self.assertAlmostEqual(precise_area(sheet.sheet), blank.area, 6)

    def test_unfolding_returns_the_blank(self):
        """Every surface, both directions."""
        for name, blank in self.outlines().items():
            for surface in (SheetSurface.MID, SheetSurface.INSIDE):
                for angle in (90, -90):
                    with self.subTest(outline=name, surface=surface, angle=angle):
                        sheet = self.fold(blank, angle, surface)
                        self.assertTrue(sheet.sheet.is_valid)
                        flat = unfold(sheet.sheet, sheet.sheet_parameters).flat
                        self.assertAlmostEqual(precise_area(flat), blank.area, 6)

    def test_the_outline_lands_on_the_bend(self):
        holed = self.fold(self.outlines()["holed"], 90, SheetSurface.NEUTRAL).sheet
        # the hole was entirely inside the strip, so it is a hole in the bend
        (bend_face,) = holed.bends()
        self.assertEqual(len(bend_face.inner_wires()), 1)
        self.assertAlmostEqual(bend_face.inner_wires()[0].length, 2 * pi, 4)
        # a plain strip's bend keeps exact lines along the axis and arcs about it
        plain = self.fold(self.outlines()["plain"], 90, SheetSurface.NEUTRAL).sheet
        kinds = sorted(e.geom_type.name for e in plain.bends()[0].edges())
        self.assertEqual(kinds, ["CIRCLE", "CIRCLE", "LINE", "LINE"])
        # a tapered strip rolls into a bend whose ends are not arcs
        tapered = self.fold(self.outlines()["tapered"], 90, SheetSurface.NEUTRAL).sheet
        kinds = sorted(e.geom_type.name for e in tapered.bends()[0].edges())
        self.assertEqual(kinds, ["BSPLINE", "BSPLINE", "LINE", "LINE"])


class TestFoldExtent(unittest.TestCase):
    """A fold happens beside its line. The face across the line is sorted by
    what each piece is joined to: a blank widening past the line swings whole,
    a body a tear has freed swings whole from either side, and only material
    that would have to stay flat and swing at once is refused."""

    # the tab of tabbed_body, split at X=10
    SPLIT = Face.extrude(Line((10, 40, -1), (10, 50, -1)), (0, 0, 2))

    @staticmethod
    def body_and_tab(tab_width: float = 20, head: float = 0) -> Sketch:
        """A 60 x 40 body with a tab on its right side from Y=10, and a wider
        head past the tab if ``head`` is given."""
        with BuildSketch() as blank:
            Rectangle(60, 40, align=Align.MIN)
            with Locations((60, 10)):
                Rectangle(tab_width, 20, align=Align.MIN)
            if head:
                with Locations((60 + tab_width, 0)):
                    Rectangle(head, 40, align=Align.MIN)
        return blank.sketch

    @staticmethod
    def tabbed_body(joined_from: float) -> Sketch:
        """A 40 x 40 body with a 30 x 10 tab on top, joined to the body only
        from X=joined_from to X=30."""
        with BuildSketch() as blank:
            Rectangle(40, 40, align=Align.MIN)
            with Locations((0, 40)):
                Rectangle(30, 10, align=Align.MIN)
            with Locations((0, 39)):
                Rectangle(joined_from, 1, align=Align.MIN, mode=Mode.SUBTRACT)
        return blank.sketch

    def test_a_set_back_bend_takes_only_the_strip_beside_its_line(self):
        with BuildSheet(thickness=1, bend_radius=1) as bs:
            insert(self.body_and_tab(), mode=Mode.REPLACE)
            split(bisect_by=Plane.YZ.offset(60), keep=Keep.BOTH)
            body = bs.flats().sort_by(Axis.X)[0]
            bend(body.fold_lines()[0], 90, position=BendPosition.MATERIAL_INSIDE)
            (bend_face,) = bs.bends()
            box = bend_face.bounding_box()
            self.assertAlmostEqual(box.min.Y, 10, 5)
            self.assertAlmostEqual(box.max.Y, 30, 5)
            # the body keeps its corners beside the strip
            base = bs.flats().sort_by(Axis.Z)[0]
            self.assertAlmostEqual(base.bounding_box().max.X, 60, 5)
            self.assertTrue(base.is_inside((59.5, 5, 0)))
        self.assertTrue(bs.sheet.is_valid)

    def test_a_jog_takes_only_the_strip_beside_its_line(self):
        with BuildSheet(thickness=1, bend_radius=1) as bs:
            insert(self.body_and_tab(), mode=Mode.REPLACE)
            split(bisect_by=Plane.YZ.offset(60), keep=Keep.BOTH)
            body = bs.flats().sort_by(Axis.X)[0]
            jog(body.fold_lines()[0], offset=5, position=BendPosition.MATERIAL_INSIDE)
            self.assertEqual(len(bs.bends()), 2)
            for bend_face in bs.bends():
                box = bend_face.bounding_box()
                self.assertAlmostEqual(box.min.Y, 10, 5)
                self.assertAlmostEqual(box.max.Y, 30, 5)
        self.assertTrue(bs.sheet.is_valid)

    def test_a_far_face_widening_past_the_bend_swings_whole(self):
        with BuildSheet(thickness=1, bend_radius=1) as bs:
            insert(self.body_and_tab(tab_width=10, head=20), mode=Mode.REPLACE)
            split(bisect_by=Plane.YZ.offset(60), keep=Keep.BOTH)
            bend(bs.flats().sort_by(Axis.X)[0].fold_lines()[0], 90)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            self.assertAlmostEqual(abs(wall.normal_at().X), 1, 6)
            box = wall.bounding_box()
            self.assertAlmostEqual(box.min.Y, 0, 5)
            self.assertAlmostEqual(box.max.Y, 40, 5)
        self.assertTrue(bs.sheet.is_valid)

    def test_a_freed_tab_folds_the_same_from_either_side(self):
        """Which side is held is a frame of reference, not a different fold."""
        for held in ("tab", "body"):
            with self.subTest(held=held):
                with BuildSheet(thickness=1, bend_radius=1) as bs:
                    insert(self.tabbed_body(joined_from=20), mode=Mode.REPLACE)
                    blank_area = bs.sheet.area
                    split(bisect_by=self.SPLIT, keep=Keep.BOTH)
                    flats = bs.flats()
                    face = (
                        flats.sort_by(Axis.Y)[-1]
                        if held == "tab"
                        else max(flats, key=lambda f: f.area)
                    )
                    bend(
                        face.fold_lines()[0], 90, position=BendPosition.MATERIAL_INSIDE
                    )
                    (bend_face,) = bs.bends()
                    box = bend_face.bounding_box()
                    self.assertAlmostEqual(box.min.Y, 40, 5)
                    self.assertAlmostEqual(box.max.Y, 50, 5)
                    self.assertEqual(len(bs.flats()), 2)
                self.assertTrue(bs.sheet.is_valid)
                flat = unfold(bs.sheet, bs.sheet_parameters).flat
                self.assertAlmostEqual(precise_area(flat), blank_area, 6)

    def test_material_hinged_behind_the_line_stays_and_is_kept(self):
        """Held by the tab, a body still joined beside the line folds across,
        and what lies behind the line stays flat rather than being lost."""
        with BuildSheet(thickness=1, bend_radius=1) as bs:
            insert(self.tabbed_body(joined_from=11), mode=Mode.REPLACE)
            blank_area = bs.sheet.area
            split(bisect_by=self.SPLIT, keep=Keep.BOTH)
            tab = bs.flats().sort_by(Axis.Y)[-1]
            bend(tab.fold_lines()[0], 90, position=BendPosition.MATERIAL_INSIDE)
            (bend_face,) = bs.bends()
            box = bend_face.bounding_box()
            self.assertAlmostEqual(box.min.Y, 0, 5)
            self.assertAlmostEqual(box.max.Y, 50, 5)
        self.assertTrue(bs.sheet.is_valid)
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        self.assertAlmostEqual(precise_area(flat), blank_area, 6)

    def test_a_fold_that_would_tear_the_sheet_is_refused(self):
        """The same, with a wall along the bottom joining what must stay flat
        to what swings."""
        with BuildSheet(thickness=1, bend_radius=1) as bs:
            insert(self.tabbed_body(joined_from=11), mode=Mode.REPLACE)
            flange(bs.edges().sort_by(Axis.Y)[0], length=5)
            split(bisect_by=self.SPLIT, keep=Keep.BOTH)
            tab = bs.flats().sort_by(Axis.Y)[-1]
            with self.assertRaisesRegex(ValueError, "would tear"):
                bend(tab.fold_lines()[0], 90)

    def test_a_cut_out_on_the_line_folds_on_both_sides_of_it(self):
        """A hole or slot that divides the strip leaves the line in two
        stretches. Either one names the fold, and the sheet folds along both
        rather than tearing along the one not selected."""
        cases = (
            ("hole", BendPosition.CENTER, lambda: Circle(5, mode=Mode.SUBTRACT)),
            (
                "slot",
                BendPosition.BEND_OUTSIDE,
                lambda: Rectangle(30, 4, mode=Mode.SUBTRACT),
            ),
        )
        for name, position, cut_out in cases:
            for stretch in (0, 1):
                with self.subTest(cut_out=name, stretch=stretch):
                    with BuildSheet(thickness=1, bend_radius=4) as bs:
                        with BuildSketch():
                            Rectangle(60, 30)
                            cut_out()
                        blank_area = bs.sheet.area
                        split(bs.flats()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
                        lines = bs.flats().sort_by(Axis.X)[0].fold_lines()
                        self.assertEqual(len(lines), 2)
                        bend(lines[stretch], 90, position=position)
                        lower, upper = bs.bends().sort_by(Axis.Y)
                        self.assertAlmostEqual(lower.bounding_box().min.Y, -15, 5)
                        self.assertAlmostEqual(upper.bounding_box().max.Y, 15, 5)
                        self.assertAlmostEqual(lower.area, upper.area, 5)
                    self.assertTrue(bs.sheet.is_valid)
                    flat = unfold(bs.sheet, bs.sheet_parameters).flat
                    self.assertAlmostEqual(precise_area(flat), blank_area, 6)

    def test_a_jog_folds_on_both_sides_of_a_cut_out_on_its_line(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
                Rectangle(40, 6, mode=Mode.SUBTRACT)
            blank_area = bs.sheet.area
            split(bs.flats()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            jog(bs.flats().sort_by(Axis.X)[0].fold_lines()[0], offset=10)
            self.assertEqual(len(bs.bends()), 4)  # two bends, each side of the slot
        self.assertTrue(bs.sheet.is_valid)
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        self.assertAlmostEqual(precise_area(flat), blank_area, 6)


class TestStaleSelections(unittest.TestCase):
    """Every operation resews the shell, so a selection made before one is stale
    afterwards; the next operation says so instead of failing on geometry."""

    def test_a_stale_rim_is_named_as_stale(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            rim = wall.rims().sort_by(Axis.Z)[-1]
            miter(rim.vertices(), 10)  # rebuilds the wall, and its rim with it
            with self.assertRaisesRegex(ValueError, "not part of the current sheet"):
                flange(rim, length=5)
            with self.assertRaisesRegex(ValueError, "not part of the current sheet"):
                miter(rim.vertices(), 10)
            # the same selection made again is fine
            fresh = bs.flats().sort_by(Axis.Z)[-1].rims().sort_by(Axis.Z)[-1]
            flange(fresh, length=5)
            self.assertEqual(len(bs.bends()), 2)


class TestSheetSelectors(unittest.TestCase):
    """fold_lines() and rims() name the edges the sheet operations work on."""

    def test_fold_lines_and_rims_of_a_split_sheet(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(40, 100)
            split(bs.faces()[0], bisect_by=Plane.XZ, keep=Keep.BOTH)
            self.assertEqual(len(bs.fold_lines()), 1)
            self.assertAlmostEqual(bs.fold_lines()[0].length, 40, 6)
            self.assertEqual(len(bs.rims()), 6)
        sheet = bs.sheet
        self.assertEqual(len(sheet.fold_lines()), 1)
        self.assertEqual(len(sheet.rims()), 6)
        # every fold line belongs to two flats, so through a flat it is that flat's
        for flat in sheet.flats():
            self.assertEqual(len(flat.fold_lines()), 1)
            self.assertEqual(len(flat.rims()), 3)

    def test_a_flange_leaves_no_fold_line_and_new_rims(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            self.assertEqual(len(bs.fold_lines()), 0)
            # three free edges of the base, three of the wall; the bend's are not rims
            self.assertEqual(len(bs.rims()), 6)
            self.assertEqual(len(bs.rims(Select.LAST)), 3)
            self.assertTrue(all(e.center().X > 20 for e in bs.rims(Select.LAST)))

    def test_bend_in_builder_mode_through_a_flat(self):
        """The fold line taken through the flat that stays is all bend needs."""
        with BuildSheet(
            thickness=1, bend_radius=1, sheet_surface=SheetSurface.NEUTRAL
        ) as bs:
            with BuildSketch():
                Rectangle(10, 5)
            split(bs.faces()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            near = bs.flats().sort_by(Axis.X)[0]
            bend(near.fold_lines()[0], angle=90)
            self.assertEqual(len(bs.bends()), 1)
            self.assertEqual(len(bs.flats()), 2)
            # the near flat stayed where it was and the far one swung up
            self.assertAlmostEqual(bs.flats().sort_by(Axis.Z)[0].normal_at().Z, 1, 6)
            self.assertAlmostEqual(
                abs(bs.flats().sort_by(Axis.Z)[-1].normal_at().X), 1, 6
            )
        self.assertTrue(bs.sheet.is_valid)

    def test_last_is_what_the_operation_made_or_moved(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(
                bs.edges().sort_by(Axis.X)[-1],
                length=10,
                position=BendPosition.MATERIAL_INSIDE,
            )
            # the bend and its wall; the base was only notched, so it is not
            # last but the notch's edges are
            self.assertEqual(len(bs.faces(Select.LAST)), 2)
            self.assertEqual(len(bs.bends(Select.LAST)), 1)
            self.assertTrue(all(f.center().X > 45 for f in bs.faces(Select.LAST)))
            with Locations((0, 0)):
                Hole(3)
            # a hole makes no face, only an edge that no input had
            self.assertEqual(len(bs.faces(Select.LAST)), 0)
            self.assertEqual(len(bs.edges(Select.LAST)), 1)
            self.assertEqual(len(bs.edges(Select.NEW)), 1)
            self.assertEqual(bs.edges(Select.LAST)[0].geom_type, GeomType.CIRCLE)
            split(bs.flats().sort_by(Axis.Z)[0], bisect_by=Plane.XZ, keep=Keep.BOTH)
            # the halves are the flat trimmed, not new faces, so what the split
            # made is the pair of cut edges, one on each half
            self.assertEqual(len(bs.faces(Select.LAST)), 0)
            self.assertEqual(len(bs.flats(Select.LAST)), 0)
            self.assertEqual(len(bs.edges(Select.LAST)), 2)
            self.assertEqual(len(bs.edges(Select.NEW)), 2)
            self.assertTrue(
                all(e.geom_type == GeomType.LINE for e in bs.edges(Select.LAST))
            )

    def test_a_bend_moves_the_far_side_and_leaves_the_near_side(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            split(bs.faces()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            flange(bs.rims().sort_by(Axis.X)[-1], length=10)
            bend(bs.flats().sort_by(Axis.X)[0].fold_lines()[0], angle=30)
            last = bs.faces(Select.LAST)
            self.assertEqual(len(last), 4)  # the bend, the far flat, its bend and wall
            self.assertFalse(any(f.center().X < 0 for f in last))
            self.assertEqual(len(bs.faces()), 5)

    def test_a_relief_reshapes_faces_without_making_them_last(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            flange(bs.edges(), length=20, gaps=3.1)
            base = bs.faces().sort_by(Axis.Z)[0]
            corner_relief(
                base.vertices().group_by(Vertex(0, 0, 0).distance_to)[-1],
                ReliefType.ROUND,
                radius=3,
            )
            self.assertEqual(len(bs.faces(Select.LAST)), 0)
            self.assertGreater(len(bs.edges(Select.LAST)), 0)

    def test_a_fold_line_survives_a_later_operation(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            split(bs.faces()[0], bisect_by=Plane.YZ, keep=Keep.BOTH)
            self.assertEqual(len(bs.fold_lines()), 1)
            # material arriving merges into what it touches, but a seam already
            # in the sheet is kept: it may be the fold line it is here
            flange(bs.rims().sort_by(Axis.Y)[-1], length=10)
            self.assertEqual(len(bs.fold_lines()), 1)
            bend(bs.flats().sort_by(Axis.X)[0].fold_lines()[0], angle=90)
            self.assertEqual(len(bs.bends()), 2)

    def test_a_sheet_of_one_flat_answers(self):
        """A lone flat is the whole sheet, so every edge is a rim, holes included"""
        with BuildSheet(thickness=3 * MM, bend_radius=5 * MM) as sheet:
            with BuildSketch():
                Rectangle(200, 300)
                with GridLocations(20, 20, 5, 5):
                    Circle(5, mode=Mode.SUBTRACT)
            flat = sheet.flats()[0]
            self.assertEqual(len(flat.rims()), 4 + 25)
            self.assertEqual(len(flat.rims()), len(sheet.rims()))
            self.assertEqual(len(flat.rims().filter_by(GeomType.CIRCLE)), 25)
            self.assertEqual(len(flat.fold_lines()), 0)

    def test_a_face_not_taken_from_a_sheet_cannot_answer(self):
        with self.assertRaisesRegex(ValueError, "not selected from a sheet"):
            Face.make_rect(1, 1).fold_lines()
        with self.assertRaisesRegex(ValueError, "not selected from a sheet"):
            Face.make_rect(1, 1).rims()


class TestBendAllowance(unittest.TestCase):
    """What a bend takes out of the flat is the neutral arc, for every surface
    and both directions, and unfold gives exactly that back."""

    RADIUS, THICKNESS, K = 2, 3, 0.33

    def folded(self, surface: SheetSurface, angle: float) -> BuildSheet:
        with BuildSheet(
            thickness=self.THICKNESS,
            bend_radius=self.RADIUS,
            k_factor=self.K,
            sheet_surface=surface,
        ) as builder:
            with BuildSketch():
                Rectangle(40, 100)
            split(builder.faces()[0], bisect_by=Plane.XZ, keep=Keep.BOTH)
            fold_line = (
                builder.faces()
                .sort_by(Axis.Y)[-1]
                .edges()
                .filter_by(Axis.X)
                .sort_by(Axis.Y)[0]
            )
            bend(fold_line, angle=angle, position=BendPosition.CENTER)
        return builder

    def test_the_legs_share_what_the_allowance_leaves(self):
        allowance = (self.RADIUS + self.K * self.THICKNESS) * pi / 2
        for surface in SheetSurface:
            for angle in (90, -90):
                with self.subTest(surface=surface, angle=angle):
                    sheet = self.folded(surface, angle).sheet
                    legs = sheet.faces().filter_by(GeomType.PLANE)
                    self.assertEqual(len(legs), 2)
                    for leg in legs:
                        self.assertAlmostEqual(leg.area / 40, (100 - allowance) / 2, 6)
                    # the bend itself is drawn at the reference surface's radius
                    self.assertAlmostEqual(
                        sheet.bends()[0].radius,
                        reference_radius(self.RADIUS, sheet_parameters(surface), angle),
                        6,
                    )

    def test_the_blank_round_trips(self):
        for surface in SheetSurface:
            for angle in (90, -90):
                with self.subTest(surface=surface, angle=angle):
                    builder = self.folded(surface, angle)
                    flat = unfold(builder.sheet, builder.sheet_parameters).flat
                    self.assertAlmostEqual(flat.area, 40 * 100, 6)
                    self.assertAlmostEqual(flat.bounding_box().size.Y, 100, 6)


def sheet_parameters(surface: SheetSurface) -> SheetMetalParameters:
    """The parameters TestBendAllowance folds with."""
    return SheetMetalParameters(
        thickness=TestBendAllowance.THICKNESS,
        bend_radius=TestBendAllowance.RADIUS,
        k_factor=TestBendAllowance.K,
        sheet_surface=surface,
    )


class TestUnfold(unittest.TestCase):
    def test_a_sharp_fold_is_refused(self):
        """#1528: two flats meeting at an angle with no bend between them
        would be hinged at their edge and the pattern cut short"""
        base = Face.make_rect(30, 40).moved(Pos(15, 0, 0))
        wall = Face.make_rect(40, 25, Plane.YZ).moved(Pos(0, 0, 12.5))
        sheet = Shell([base, wall])
        with self.assertRaisesRegex(
            ValueError, r"edge at \(0.0, 0.0, 0.0\) joins two flats at 90° with no bend"
        ):
            unfold(sheet, SheetMetalParameters(thickness=1.5, k_factor=0.4))

        with BuildPart() as bracket:
            Box(30, 40, 1.5, align=(Align.MIN, Align.CENTER, Align.MIN))
            Box(1.5, 40, 25, align=(Align.MIN, Align.CENTER, Align.MIN))
        surface, _, thickness = sheet_shells(bracket.part)
        with self.assertRaisesRegex(ValueError, "give the fold a bend radius"):
            unfold(
                surface,
                SheetMetalParameters(
                    thickness=thickness, sheet_surface=SheetSurface.INSIDE
                ),
            )

    def test_a_wall_leaving_its_bend_early_is_refused(self):
        """#1528: an L whose wall leaves the bend 15° short of its tangent
        folds through the missing angle at the wall's edge"""
        with BuildPart() as part:
            with BuildSketch(Plane.XZ):
                with BuildLine():
                    Line((-30, 0), (0, 0))
                    arc = CenterArc((0, 2), 2, 270, 90)
                    turn = radians(90 - 15)
                    Line(arc @ 1, (arc @ 1) + Vector(cos(turn), sin(turn)) * 25)
                    offset(amount=1.5, side=Side.RIGHT)
                make_face()
            extrude(amount=20, both=True)
        surface, _, thickness = sheet_shells(part.part)
        with self.assertRaisesRegex(ValueError, "joins a flat to a bend 11.33° off"):
            unfold(
                surface,
                SheetMetalParameters(
                    thickness=thickness, k_factor=0.4, sheet_surface=SheetSurface.INSIDE
                ),
            )

    def test_a_tangent_wall_still_unfolds(self):
        """The same L with the wall leaving at the tangent is a plain bend"""
        with BuildPart() as part:
            with BuildSketch(Plane.XZ):
                with BuildLine():
                    Line((-30, 0), (0, 0))
                    arc = CenterArc((0, 2), 2, 270, 90)
                    Line(arc @ 1, (arc @ 1) + Vector(0, 25))
                    offset(amount=1.5, side=Side.RIGHT)
                make_face()
            extrude(amount=20, both=True)
        surface, _, thickness = sheet_shells(part.part)
        flat, face_map = unfold(
            surface,
            SheetMetalParameters(
                thickness=thickness, k_factor=0.4, sheet_surface=SheetSurface.INSIDE
            ),
        )
        self.assertEqual(sum(face_map[f].is_bend for f in flat.faces()), 1)
        self.assertAlmostEqual(
            flat.bounding_box().size.X, 30 + 25 + radians(90) * 2.6, 4
        )

    def test_neutral_axis_development(self):
        """All reference surfaces produce the same neutral development, and so
        do both bend directions: the neutral fibre is k*t from the inside of the
        bend whichever face that is."""
        for angle, neutral_radius in ((90, 2.25), (-90, 2.25)):
            expected_area = 100 + 50 + 10 * neutral_radius * pi / 2
            for sheet_surface in SheetSurface:
                with self.subTest(angle=angle, sheet_surface=sheet_surface):
                    parameters = SheetMetalParameters(
                        thickness=1,
                        k_factor=0.25,
                        sheet_surface=sheet_surface,
                    )
                    sheet = Rectangle(10, 10)
                    sheet = flange(
                        right_edge(sheet),
                        length=5,
                        angle=angle,
                        radius=2,
                        sheet_parameters=parameters,
                    )

                    neutral = sheet.unfold(parameters).flat

                    self.assertTrue(neutral.is_valid)
                    self.assertAlmostEqual(neutral.area, expected_area, 5)
                    self.assertAlmostEqual(neutral.bounding_box().size.Z, 0, 5)

    def test_validation(self):
        parameters = SheetMetalParameters(thickness=1)
        with self.assertRaisesRegex(ValueError, "non-empty Shell"):
            Shell().unfold(parameters)
        with self.assertRaisesRegex(TypeError, "SheetMetalParameters"):
            Shell(Rectangle(10, 10).face()).unfold("parameters")
        with self.assertRaisesRegex(ValueError, "planes and cylinders"):
            Solid.make_sphere(10).shell().unfold(parameters)

    def test_the_parameters_are_required(self):
        """A pattern developed without parameters would not fold back to the
        part, so the method refuses to make one"""
        sheet = Shell(Rectangle(10, 10).face())
        with self.assertRaises(TypeError):
            sheet.unfold()  # pylint: disable=no-value-for-parameter
        with self.assertRaisesRegex(TypeError, "SheetMetalParameters"):
            sheet.unfold(None)


class TestMiter(unittest.TestCase):
    @staticmethod
    def flange_rim(sheet: Shell) -> Edge:
        """Return the free rim of the single flange in the test sheet."""
        wall = sheet.faces().filter_by(GeomType.PLANE).sort_by(Axis.Z)[-1]
        return wall.edges().sort_by(Axis.Z)[-1]

    def test_positive_miter_trims_flange(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(20, 10)
            flange(right_edge(bs.sheet_local), length=5, gaps=1)
            area_before = bs.sheet_local.area
            rim = self.flange_rim(bs.sheet_local)
            result = miter(rim.vertices(), angle=10)

            self.assertIsInstance(result, Shell)
            expected_removed = 5**2 * tan(radians(10))
            self.assertAlmostEqual(area_before - result.area, expected_removed, 5)
            self.assertEqual(
                len(result.faces().filter_by(GeomType.CYLINDER)),
                1,
            )
            self.assertTrue(result.is_valid)
        material = materialize(bs)
        self.assertTrue(material.is_valid)
        self.assertEqual(len(material.solids()), 1)

    def test_negative_miter_extends_flange(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(20, 10)
            flange(right_edge(bs.sheet_local), length=5, gaps=1)
            area_before = bs.sheet_local.area
            rim = self.flange_rim(bs.sheet_local)
            result = miter(rim.vertices(), angle=-10)

            expected_added = 5**2 * tan(radians(10))
            self.assertAlmostEqual(result.area - area_before, expected_added, 5)
            self.assertTrue(result.is_valid)

    def test_algebra_miter(self):
        parameters = SheetMetalParameters(thickness=1)
        sheet = Rectangle(20, 10)
        flanged = flange(
            right_edge(sheet),
            length=5,
            radius=2,
            gaps=1,
            sheet_parameters=parameters,
        )
        rim = self.flange_rim(flanged)
        result = miter(rim.vertices()[0], angle=10)

        self.assertIsInstance(result, Shell)
        self.assertLess(result.area, flanged.area)
        self.assertTrue(result.is_valid)

    @staticmethod
    def hole_walls(gaps: float = 3.5, length: float = 10) -> BuildSheet:
        """Four flanges folded into a square hole, each with an 18 long rim."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((25, 0)):
                    Rectangle(25, 25, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges(), length=length, gaps=gaps)
        return builder

    @staticmethod
    def hole_wall_faces(builder: BuildSheet) -> ShapeList[Face]:
        """The four walls around the hole."""
        return (
            builder.flats()
            .filter_by(Axis.Z, reverse=True)
            .sort_by_distance((25, 0, 0))[0:4]
        )

    def test_miters_that_pass_each_other_meet_instead(self):
        """A miter cuts back from the rim and leaves the bend edge alone, so
        taking more than the rim is long runs out of rim rather than flange -
        the two cuts meet inside it and what is left is a triangle."""
        for angle, apex in ((40, None), (45, 9.0), (60, 18 / (2 * tan(radians(60))))):
            with self.subTest(angle=angle):
                builder = self.hole_walls()
                with builder:
                    corners = (
                        self.hole_wall_faces(builder).vertices().group_by(Axis.Z)[-1]
                    )
                    miter(corners, angle)
                wall = self.hole_wall_faces(builder)[0]
                self.assertTrue(builder.sheet_local.is_valid)
                if apex is None:
                    self.assertEqual(len(wall.vertices()), 4)
                else:
                    self.assertEqual(len(wall.vertices()), 3)
                    self.assertAlmostEqual(wall.area, 18 * apex / 2, 6)

    def test_a_miter_keeps_the_rest_of_the_outline(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            fillet(wall.vertices().group_by(Axis.Z)[-1].sort_by(Axis.Y)[0], 3)
            with BuildSketch(Plane(bs.flats().sort_by(Axis.Z)[-1]), mode=Mode.SUBTRACT):
                Circle(2)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            miter(wall.vertices().group_by(Axis.Z)[-1].sort_by(Axis.Y)[-1], 20)
        wall = bs.sheet.flats().sort_by(Axis.Z)[-1]
        # the filleted corner and the hole survive; only the mitered side moved
        self.assertEqual(len(wall.edges().filter_by(GeomType.CIRCLE)), 2)
        self.assertEqual(len(wall.inner_wires()), 1)
        self.assertTrue(bs.sheet.is_valid)

    def test_a_miter_across_a_hole_is_refused(self):
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            with BuildSketch(Plane(wall), mode=Mode.SUBTRACT):
                with Locations((-7, 0)):
                    Circle(2)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            with self.assertRaisesRegex(ValueError, "across a hole"):
                miter(wall.vertices().group_by(Axis.Z)[-1], 40)

    def test_a_lone_miter_leaves_through_the_far_side(self):
        """With no miter at the other end the cut runs past the rim entirely
        and out through the side beyond it, which is a triangle as well."""
        builder = self.hole_walls()
        with builder:
            corner = self.hole_wall_faces(builder)[0].vertices().group_by(Axis.Z)[-1][0]
            miter(corner, 70)
        wall = self.hole_wall_faces(builder)[0]
        self.assertEqual(len(wall.vertices()), 3)
        self.assertAlmostEqual(wall.area, 18 * (18 / tan(radians(70))) / 2, 6)
        self.assertTrue(builder.sheet_local.is_valid)

    def test_a_triangular_flange_still_forms(self):
        builder = self.hole_walls()
        with builder:
            corners = self.hole_wall_faces(builder).vertices().group_by(Axis.Z)[-1]
            miter(corners, 45)
        parameters = builder.sheet_parameters
        part = thicken(builder.sheet_local, sheet_parameters=parameters)
        flat = unfold(builder.sheet_local, sheet_parameters=parameters).flat
        self.assertTrue(part.is_valid)
        self.assertAlmostEqual(part.volume, flat.area, 6)

    def test_through_bend_carries_the_cut_to_the_fold_line(self):
        """A mitered corner is one straight cut across the whole flange in the
        flat pattern, bend included - so the bend loses its own triangle and
        the wall becomes a trapezoid rather than losing a corner."""
        allowance = (2 + 0.5) * pi / 2  # neutral radius times a right angle
        slope = tan(radians(30))
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(60, 40)
            flange(builder.edges().filter_by(Axis.X).sort_by(Axis.Y)[0], length=15)
            rim = (
                builder.flats()
                .filter_by(Axis.Z, reverse=True)[0]
                .edges()
                .sort_by(Axis.Z)[-1]
            )
            miter(rim.vertices(), 30, through_bend=True)
        parameters = builder.sheet_parameters
        flat = unfold(builder.sheet_local, sheet_parameters=parameters).flat

        square = 2400 + 60 * allowance + 900  # base, bend and wall untrimmed
        per_end = (
            allowance**2 * slope / 2 + (allowance + (allowance + 15)) * 15 * slope / 2
        )
        self.assertAlmostEqual(square - flat.area, 2 * per_end, 5)
        part = thicken(builder.sheet_local, sheet_parameters=parameters)
        self.assertAlmostEqual(part.volume, flat.area, 3)

    def test_an_extending_miter_widens_the_bend(self):
        """A flared flange: the bend's far edge grows by the reach at each end,
        its fold line stays, and the wall meets it without a step."""
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(40, 20)
            flange(bs.edges().sort_by(Axis.X)[-1], length=10)
            wall = bs.flats().sort_by(Axis.Z)[-1]
            miter(wall.vertices().group_by(Axis.Z)[-1], -20, through_bend=True)
        self.assertTrue(bs.sheet.is_valid)
        bend = bs.bends()[0]
        allowance = (2 + 0.5) * pi / 2
        reach = allowance * tan(radians(20))
        lengths = sorted(e.length for e in bend.edges())
        self.assertAlmostEqual(lengths[-1], 20 + 2 * reach, 5)  # the far tangent
        self.assertAlmostEqual(lengths[-2], 20, 5)  # the fold line
        # the sides run across the bend on the reference surface, where the arc
        # is the surface's, and along it by the reach
        surface_arc = bend.radius * pi / 2
        for side in lengths[:2]:
            self.assertAlmostEqual(side, sqrt(surface_arc**2 + reach**2), 5)
        wall = bs.flats().sort_by(Axis.Z)[-1]
        self.assertEqual(len(wall.edges()), 4)  # no steps at the tangent
        # in the flat pattern the miter is one straight cut from rim to blank
        # edge: the cut across the bend and the cut across the wall line up
        flat = unfold(bs.sheet, bs.sheet_parameters).flat
        # (the bend's developed cut edges come back as splines, so no type filter)
        sloped = [
            e
            for e in flat.edges()
            if 1e-6 < abs((e % 0.5).dot(Vector(1, 0, 0))) < 1 - 1e-6
        ]
        self.assertEqual(len(sloped), 4)  # two per mitered end
        for edge in sloped:
            partners = [
                other
                for other in sloped
                if other is not edge and edge.distance_to(other) < 1e-6
            ]
            self.assertEqual(len(partners), 1)
            self.assertAlmostEqual((edge % 0.5).cross(partners[0] % 0.5).length, 0, 6)

    def test_without_through_bend_the_bend_is_untouched(self):
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(60, 40)
            flange(builder.edges().filter_by(Axis.X).sort_by(Axis.Y)[0], length=15)
            before = builder.bends()[0].area
            rim = (
                builder.flats()
                .filter_by(Axis.Z, reverse=True)[0]
                .edges()
                .sort_by(Axis.Z)[-1]
            )
            miter(rim.vertices(), 30)
        self.assertAlmostEqual(builder.bends()[0].area, before, 6)

    def test_mitered_bends_let_hole_flanges_meet(self):
        """Cut through the bends and four flanges folded into a hole come to a
        point at each corner, so the flat pattern no longer overlaps itself and
        needs no gap to hold them apart."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((25, 0)):
                    Rectangle(25, 25, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges(), length=6, gaps=0)
            walls = (
                builder.flats()
                .filter_by(Axis.Z, reverse=True)
                .sort_by_distance((25, 0, 0))[0:4]
            )
            miter(walls.vertices().group_by(Axis.Z)[-1], 45, through_bend=True)
            flat = unfold().flat

        self.assertTrue(builder.sheet_local.is_valid)
        pieces = sorted(flat.faces(), key=lambda f: -f.area)[1:]
        for index, first in enumerate(pieces):
            for second in pieces[index + 1 :]:
                common = first.intersect(second)
                shared = 0.0 if common is None else sum(f.area for f in common.faces())
                self.assertAlmostEqual(shared, 0.0, 6)

    def test_through_bend_needs_sheet_parameters_in_algebra_mode(self):
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(60, 40)
            flange(builder.edges().filter_by(Axis.X).sort_by(Axis.Y)[0], length=15)
        rim = self.flange_rim(builder.sheet_local)
        with self.assertRaisesRegex(ValueError, "sheet_parameters is required"):
            miter(rim.vertices()[0], 30, through_bend=True)

    def test_algebra_miter_rejects_vertices_from_different_shells(self):
        parameters = SheetMetalParameters(thickness=1)
        sheets = [
            flange(
                right_edge(Rectangle(20, 10)),
                length=5,
                radius=2,
                gaps=1,
                sheet_parameters=parameters,
            )
            for _ in range(2)
        ]
        vertices = [self.flange_rim(sheet).vertices()[0] for sheet in sheets]
        with self.assertRaisesRegex(ValueError, "same sheet Shell"):
            miter(vertices, angle=10)
        with self.assertRaisesRegex(ValueError, "belong to a sheet Shell"):
            miter(Vertex(0, 0, 0), angle=10)

    def test_validation(self):
        with self.assertRaisesRegex(ValueError, "at least one vertex"):
            miter([])
        with self.assertRaisesRegex(ValueError, "only Vertices"):
            miter(Edge.make_line((0, 0), (1, 0)))
        with BuildSheet(thickness=1, bend_radius=2) as bs:
            with BuildSketch():
                Rectangle(20, 10)
            flange(right_edge(bs.sheet_local), length=5, gaps=1)
            rim = self.flange_rim(bs.sheet_local)
            with self.assertRaisesRegex(ValueError, "strictly between"):
                miter(rim.vertices()[0], angle=90)
            base_vertex = bs.faces().sort_by(Axis.X)[0].vertices()[0]
            with self.assertRaisesRegex(ValueError, "free flange rim endpoint"):
                miter(base_vertex, angle=10)

            vertex = rim.vertices()[0]

            def hide_free_edges(edge, target):
                adjacent = topo_explore_connected_faces(edge, target)
                if len(adjacent) == 1 and any(
                    vertex.is_same(candidate) for candidate in edge.vertices()
                ):
                    return [adjacent[0], adjacent[0]]
                return adjacent

            with patch(
                "build123d.operations_sheet.topo_explore_connected_faces",
                side_effect=hide_free_edges,
            ):
                with self.assertRaisesRegex(ValueError, "free flange rim endpoint"):
                    miter(vertex, angle=10)


class TestHem(unittest.TestCase):
    def test_hem_types(self):
        cases = (
            (HemType.FLAT, {"width": 8}, 3),
            (HemType.OPEN, {"width": 8, "opening": 2}, 3),
            (HemType.ROLLED, {"radius": 3, "roll_angle": 270}, 2),
            (HemType.TEARDROP, {"width": 12, "radius": 3}, 3),
        )
        for hem_type, kwargs, face_count in cases:
            with self.subTest(hem_type=hem_type):
                with BuildSheet(thickness=1, bend_radius=2) as bs:
                    with BuildSketch():
                        Rectangle(100, 60)
                    result = hem(
                        right_edge(bs.sheet_local), hem_type=hem_type, **kwargs
                    )
                    self.assertIsInstance(result, Shell)
                self.assertEqual(len(bs.sheet.faces()), face_count)
                self.assertEqual(len(bs.sheet.faces().filter_by(GeomType.CYLINDER)), 1)
                self.assertTrue(bs.sheet.is_valid)
                material = materialize(bs)
                self.assertTrue(material.is_valid)
                self.assertGreater(material.volume, 6000)

    def test_open_and_rolled_material_volume(self):
        with BuildSheet(thickness=1) as open_hem:
            with BuildSketch():
                Rectangle(100, 60)
            hem(right_edge(open_hem.sheet_local), HemType.OPEN, width=8, opening=2)
        open_sector = (pi / 2) * (2**2 - 1**2) * 60
        self.assertAlmostEqual(
            materialize(open_hem).volume, 6000 + open_sector + 360, 3
        )

        with BuildSheet(thickness=1, bend_radius=3) as rolled_hem:
            with BuildSketch():
                Rectangle(100, 60)
            hem(right_edge(rolled_hem.sheet_local), HemType.ROLLED, roll_angle=270)
        rolled_sector = (radians(270) / 2) * ((3 + 1) ** 2 - 3**2) * 60
        self.assertAlmostEqual(materialize(rolled_hem).volume, 6000 + rolled_sector, 3)

    def test_algebra_hem(self):
        sheet = Shell(Face.make_rect(100, 60))
        result = hem(
            right_edge(sheet),
            HemType.OPEN,
            width=8,
            opening=2,
            sheet_parameters=SheetMetalParameters(thickness=1),
        )
        self.assertIsInstance(result, Shell)
        self.assertEqual(len(result.faces()), 3)

        rolled = hem(
            right_edge(sheet),
            HemType.ROLLED,
            roll_angle=270,
            sheet_parameters=SheetMetalParameters(thickness=1, bend_radius=3),
        )
        self.assertAlmostEqual(
            rolled.faces().filter_by(GeomType.CYLINDER)[0].radius, 3, 5
        )

        with self.assertRaisesRegex(ValueError, "required in Algebra mode"):
            hem(right_edge(sheet), HemType.OPEN, width=8, opening=2)

    def test_profile_parameter_validation(self):
        with BuildSheet(thickness=1) as bs:
            with BuildSketch():
                Rectangle(100, 60)
            edge = right_edge(bs.sheet_local)

            with self.assertRaisesRegex(ValueError, "only accepts width"):
                hem(edge, HemType.FLAT, width=8, opening=1)
            with self.assertRaisesRegex(ValueError, "positive opening"):
                hem(edge, HemType.OPEN, width=8)
            with self.assertRaisesRegex(ValueError, "positive opening"):
                hem(edge, HemType.OPEN, width=8, opening=0)
            with self.assertRaisesRegex(ValueError, "width and opening"):
                hem(edge, HemType.OPEN, width=8, opening=2, radius=1)
            with self.assertRaisesRegex(ValueError, "doesn't accept roll_angle"):
                hem(
                    edge,
                    HemType.TEARDROP,
                    width=12,
                    radius=3,
                    roll_angle=270,
                )
            with self.assertRaisesRegex(ValueError, "radius and roll_angle"):
                hem(edge, HemType.ROLLED, width=8)
            with self.assertRaisesRegex(ValueError, "width is required"):
                hem(edge, HemType.FLAT)
            with self.assertRaisesRegex(ValueError, "width is required"):
                hem(edge, HemType.OPEN, opening=2)
            with self.assertRaisesRegex(ValueError, "width is required"):
                hem(edge, HemType.TEARDROP, radius=3)
            with self.assertRaisesRegex(ValueError, "radius and roll_angle"):
                hem(edge, HemType.ROLLED, opening=1)

        with self.assertRaisesRegex(ValueError, "at least one edge"):
            hem([], HemType.FLAT, width=8, sheet_parameters=SheetMetalParameters(1))

    def test_unknown_hem_type(self):
        face = Face.make_rect(20, 10)
        with self.assertRaisesRegex(ValueError, "Unknown hem type"):
            hem(
                right_edge(face),
                "invalid",
                width=8,
                sheet_parameters=SheetMetalParameters(1),
            )


class TestHemParameters(unittest.TestCase):
    def test_flat_uses_minimum_radius(self):
        leg, bend_angle, bend_radius = _hem_parameters(
            HemType.FLAT, 1, 8, 0, None, None
        )
        self.assertAlmostEqual(leg, 8 - (1 + MIN_BEND_RADIUS), 6)
        self.assertAlmostEqual(bend_angle, 180, 6)
        self.assertAlmostEqual(bend_radius, MIN_BEND_RADIUS, 6)

    def test_open(self):
        leg, bend_angle, bend_radius = _hem_parameters(
            HemType.OPEN, 1, 8, 2, None, None
        )
        self.assertAlmostEqual(leg, 6, 6)
        self.assertAlmostEqual(bend_angle, 180, 6)
        self.assertAlmostEqual(bend_radius, 1, 6)

    def test_rolled_default_max_angle(self):
        leg, bend_angle, bend_radius = _hem_parameters(
            HemType.ROLLED, 1, None, 0, 3, None
        )
        self.assertAlmostEqual(leg, 0, 6)
        self.assertAlmostEqual(bend_angle, 270 + degrees(asin(3 / 4)), 6)
        self.assertAlmostEqual(bend_radius, 3, 6)

    def test_teardrop_residual(self):
        thickness, radius, width = 1.0, 3.0, 12.0
        leg, bend_angle, _ = _hem_parameters(
            HemType.TEARDROP, thickness, width, 0, radius, None
        )
        theta = radians(bend_angle - 180) / 2
        residual = leg - width + (radius + thickness) + thickness * sin(2 * theta)
        self.assertAlmostEqual(residual, 0, 6)

    def test_errors(self):
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.OPEN, 1, 8, -1, None, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.OPEN, 1, None, 1, None, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.FLAT, 1, 0.5, 0, None, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.ROLLED, 1, None, 0, None, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.ROLLED, 1, None, 0, 3, 0)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.ROLLED, 1, None, 0, 3, 350)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.TEARDROP, 1, 12, 0, None, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.TEARDROP, 1, 12, -1, 3, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.TEARDROP, 1, None, 0, 3, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.TEARDROP, 1, 3, 0, 3, None)
        with self.assertRaises(ValueError):
            _hem_parameters(HemType.TEARDROP, 1, 8, 3, 3, None)
        with self.assertRaisesRegex(ValueError, "Unknown hem type"):
            _hem_parameters("invalid", 1, 8, 0, None, None)

        self.assertEqual(
            _hem_parameters(HemType.TEARDROP, 1, 8, 1, 3, None),
            (2, 270.0, 3),
        )
        self.assertEqual(
            _hem_parameters(HemType.TEARDROP, 1, 12, 6, 3, None),
            _hem_parameters(HemType.OPEN, 1, 8, 6, None, None),
        )
        leg, angle, radius = _hem_parameters(HemType.TEARDROP, 1, 12, 1, 3, None)
        self.assertGreater(leg, 0)
        self.assertGreater(angle, 180)
        self.assertEqual(radius, 3)


class TestExcludedOperations(unittest.TestCase):
    def test_make_brake_formed_not_available_in_build_sheet(self):
        with self.assertRaises(RuntimeError):
            with BuildSheet(thickness=1):
                make_brake_formed(
                    thickness=1,
                    station_widths=30,
                    line=Polyline((0, 0), (20, 0), (20, 15)),
                )


class TestCornerRelief(unittest.TestCase):
    """Corner relief where two bends meet."""

    PARAMETERS = SheetMetalParameters(thickness=1, bend_radius=2)
    SCALE = 2 / 2.5  # reference radius over neutral radius, k = 0.5

    @classmethod
    def blank_removed(cls, before: Shell, after: Shell) -> float:
        """How much the blank loses - where a relief is laid out."""
        return (
            unfold(before, sheet_parameters=cls.PARAMETERS).flat.area
            - unfold(after, sheet_parameters=cls.PARAMETERS).flat.area
        )

    @staticmethod
    def two_flange_sheet() -> BuildSheet:
        """A base with two adjoining walls, so two bends share a corner."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            edges = builder.edges().filter_by(GeomType.LINE)
            flange(
                [edges.sort_by(Axis.Y)[-1], edges.sort_by(Axis.X)[-1]],
                length=20,
            )
        return builder

    @staticmethod
    def shared_corner(sheet: Shell) -> Vertex:
        """The vertex where the two bends meet."""
        return min(
            sheet.vertices(),
            key=lambda vertex: (Vector(vertex) - Vector(50, 30, 0)).length,
        )

    def test_round_removes_three_quarters_of_a_circle(self):
        """A relief is laid out on the blank, so that is where it is a circle -
        three quarters of one, the fourth quadrant lying past both bends. On
        the sheet the parts that cross a bend read smaller, since the blank is
        longer than the surface it rolls onto."""
        sheet = self.two_flange_sheet().sheet_local
        result = corner_relief(
            self.shared_corner(sheet),
            ReliefType.ROUND,
            radius=3.0,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertIsInstance(result, Shell)
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(self.blank_removed(sheet, result), 0.75 * pi * 3**2, 5)
        quarter = pi * 3**2 / 4
        self.assertAlmostEqual(
            sheet.area - result.area, quarter * (1 + 2 * self.SCALE), 5
        )

    def test_relief_carries_on_into_the_flanges(self):
        """A relief wide enough to pass through a bend is still a hole on the
        blank, so it carries on into the flange beyond the bend rather than
        stopping at the bend's far tangent line."""
        sheet = self.two_flange_sheet().sheet_local
        walls = sheet.faces().filter_by(GeomType.PLANE).sort_by(Face.area)[:2]
        result = corner_relief(
            self.shared_corner(sheet),
            ReliefType.ROUND,
            radius=6.0,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(self.blank_removed(sheet, result), 0.75 * pi * 6**2, 4)
        after = result.faces().filter_by(GeomType.PLANE).sort_by(Face.area)[:2]
        for wall, cut in zip(walls, after):
            self.assertLess(cut.area, wall.area - 1.0)

    def test_bends_of_different_width(self):
        """A shallow bend is narrower on the blank than a right-angle one, so
        a small relief may pass through one bend and not the other; each
        flange is cut from where its own bend ends."""
        sheet = flange(
            Rectangle(60, 40).edges().sort_by(Axis.X)[0],
            length=15,
            angle=45,
            sheet_parameters=self.PARAMETERS,
        )
        sheet = flange(
            sheet.flats().sort_by(Axis.Z)[0].edges().sort_by(Axis.Y)[0],
            length=15,
            angle=90,
            sheet_parameters=self.PARAMETERS,
        )
        corner = min(
            sheet.flats().sort_by(Axis.Z)[0].vertices(),
            key=lambda vertex: (Vector(vertex) - Vector(-30, -20, 0)).length,
        )
        for radius in (1.0, 2.0, 3.0):
            with self.subTest(radius=radius):
                result = corner_relief(
                    corner,
                    ReliefType.ROUND,
                    radius=radius,
                    sheet_parameters=self.PARAMETERS,
                )
                self.assertTrue(result.is_valid)
                self.assertAlmostEqual(
                    self.blank_removed(sheet, result), 0.75 * pi * radius**2, 4
                )

    def test_square_removes_three_quarters_of_a_square(self):
        sheet = self.two_flange_sheet().sheet_local
        result = corner_relief(
            self.shared_corner(sheet),
            ReliefType.SQUARE,
            size=5.0,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertAlmostEqual(self.blank_removed(sheet, result), 0.75 * 5.0**2, 5)

    def test_relief_keeps_its_shape_on_the_blank(self):
        """A shape laid out on the blank comes out its own size there. These
        two sit symmetrically about the corner, so exactly three quarters of
        each lies on material - the fourth quadrant is past both bends."""
        sheet = self.two_flange_sheet().sheet_local
        corner = self.shared_corner(sheet)
        for relief_type, kwargs, area in (
            (ReliefType.ROUND, {"radius": 3.0}, pi * 3.0**2),
            (ReliefType.SQUARE, {"size": 5.0}, 5.0**2),
        ):
            with self.subTest(relief_type=relief_type):
                result = corner_relief(
                    corner, relief_type, **kwargs, sheet_parameters=self.PARAMETERS
                )
                self.assertAlmostEqual(
                    self.blank_removed(sheet, result), 0.75 * area, 4
                )

    def test_constant_width_continues_the_flange_gap(self):
        """Its width is measured from the part, not supplied, and the gap
        stays constant through the bends rather than pinching."""
        sheet = self.two_flange_sheet().sheet_local
        corner = self.shared_corner(sheet)
        result = corner_relief(
            corner,
            ReliefType.CONSTANT_WIDTH,
            depth=6.0,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertTrue(result.is_valid)

        # every flank lies in one of the two planes offset from the corner's
        # mirror plane by half the flange gap
        base = max(sheet.faces().filter_by(GeomType.PLANE), key=lambda f: f.area)
        parameters = self.two_flange_sheet().sheet_parameters
        at = _corner_at(sheet, base, Vector(corner), parameters)
        normal, gap = at.mirror_normal, _flange_gap(sheet, at)
        flanks = 0
        for edge in result.edges():
            if len(topo_explore_connected_faces(edge, result)) != 1:
                continue
            if edge.distance_to(Vector(corner)) > 12:
                continue
            offsets = [
                (Vector(edge @ (index / 20)) - Vector(corner)).dot(normal)
                for index in range(21)
            ]
            if max(offsets) - min(offsets) > 1e-6:
                continue
            flanks += 1
            self.assertAlmostEqual(abs(offsets[0]), gap / 2, 6)
        self.assertEqual(flanks, 6)

    @staticmethod
    def gapped_sheet(gap: float) -> BuildSheet:
        """Four walls set back from each other, so every corner is open."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            flange(builder.edges(), length=20, gaps=gap)
        return builder

    def test_round_relief_on_a_gapped_corner(self):
        """With gaps the flanges no longer meet, so the relief also has the
        two gap strips to miss. Compared against the closed form: three
        quarters of the circle less the part of each strip inside it."""
        for gap in (2.0, 3.1):
            with self.subTest(gap=gap):
                radius = 3.0
                sheet = self.gapped_sheet(gap).sheet_local
                corner = min(
                    sheet.faces().sort_by(Axis.Z)[0].vertices(),
                    key=lambda v: (Vector(v) - Vector(-50, -30, 0)).length,
                )
                result = corner_relief(
                    corner,
                    ReliefType.ROUND,
                    radius=radius,
                    sheet_parameters=self.PARAMETERS,
                )
                self.assertTrue(result.is_valid)

                reach = min(gap, radius)
                strip = (
                    reach * sqrt(radius**2 - reach**2)
                    + radius**2 * asin(reach / radius)
                ) / 2
                self.assertAlmostEqual(
                    self.blank_removed(sheet, result),
                    0.75 * pi * radius**2 - 2 * strip,
                    5,
                )

    @staticmethod
    def hole_sheet(gaps: float = 3.0) -> BuildSheet:
        """A plate with a flanged hole, so two bends meet at a corner the
        sheet wraps around rather than stops at."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                Rectangle(40, 20, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0].edges()
            flange(
                [hole.sort_by(Axis.X)[0], hole.sort_by(Axis.Y)[0]],
                length=15,
                gaps=gaps,
            )
        return builder

    @staticmethod
    def hole_corner(sheet: Shell) -> Vertex:
        """The corner of the hole where the two flanges meet."""
        base = sheet.flats().sort_by(Axis.Z)[0]
        return min(
            base.vertices(), key=lambda v: (Vector(v) - Vector(-20, -10, 0)).length
        )

    def test_relief_at_a_corner_the_sheet_wraps_around(self):
        """Around a hole the sheet fills three quadrants instead of one, and
        both bends unroll into the fourth, so the cut lands on one face."""
        for relief_type, kwargs, area in (
            (ReliefType.ROUND, {"radius": 1.5}, 0.75 * pi * 1.5**2),
            (ReliefType.SQUARE, {"size": 2.0}, 0.75 * 2.0**2),
        ):
            with self.subTest(relief_type=relief_type):
                sheet = self.hole_sheet().sheet_local
                corner = self.hole_corner(sheet)
                self.assertEqual(corner.convexity, Convexity.CONCAVE)
                result = corner_relief(
                    corner, relief_type, **kwargs, sheet_parameters=self.PARAMETERS
                )
                self.assertTrue(result.is_valid)
                self.assertAlmostEqual(sheet.area - result.area, area, 6)

    def test_a_wrapped_corner_relief_still_unfolds(self):
        """Cutting a face leaves the curves either side of the cut stopping a
        fraction of a micron apart - their shared vertex says otherwise, but
        developing the face walks the curves. A bend cut at both ends carries
        two such joins, so all four corners are relieved here rather than one.
        """
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((25, 0)):
                    Rectangle(25, 25, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges(), length=10, radius=1, gaps=0.5)
            miter(
                builder.flats()
                .filter_by(Axis.Z, reverse=True)
                .sort_by_distance((25, 0, 0))[0:4]
                .vertices()
                .group_by(Axis.Z)[-1],
                45,
                through_bend=True,
            )
            corners = (
                builder.flats()
                .sort_by(Axis.Z)[0]
                .vertices()
                .filter_by(Convexity.CONCAVE)
                .sort_by_distance((25, 0, 0))[0:4]
            )
            self.assertEqual(len(corners), 4)
            corner_relief(corners[0], ReliefType.ROUND, radius=1.0)
            corner_relief(corners[1], ReliefType.SQUARE, size=2.0)
            corner_relief(corners[2:4], ReliefType.OBROUND, length=4.0, width=2.0)
        parameters = builder.sheet_parameters
        part = thicken(builder.sheet_local, sheet_parameters=parameters)
        for sheet in (builder.sheet_local, builder.sheet):
            flat = sheet.unfold(parameters).flat
            self.assertTrue(flat.is_valid)
            self.assertAlmostEqual(part.volume, flat.area, 3)

    def test_a_wrapped_corner_relief_can_reach_past_the_gaps(self):
        """Both bends unroll into the quadrant past the corner, so a relief
        reaching past the gaps their flanges leave takes a bite out of each."""
        sheet = self.hole_sheet().sheet_local
        result = corner_relief(
            self.hole_corner(sheet),
            ReliefType.ROUND,
            radius=5,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertTrue(result.is_valid)
        before = sorted(f.area for f in sheet.faces().filter_by(GeomType.CYLINDER))
        after = sorted(f.area for f in result.faces().filter_by(GeomType.CYLINDER))
        for was, now in zip(before, after):
            self.assertLess(now, was - 1)
        flat = result.unfold(self.PARAMETERS).flat
        self.assertTrue(flat.is_valid)
        self.assertAlmostEqual(
            flat.area, thicken(result, sheet_parameters=self.PARAMETERS).volume, 3
        )
        with self.assertRaisesRegex(ValueError, "wraps around this corner"):
            corner_relief(
                self.hole_corner(sheet),
                ReliefType.CONSTANT_WIDTH,
                depth=2,
                sheet_parameters=self.PARAMETERS,
            )

    @staticmethod
    def mitered_hole_sheet() -> BuildSheet:
        """Four flanges folded into a hole and mitered through their bends,
        so they come to a point at each corner with no gap between them."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                with Locations((25, 0)):
                    Rectangle(25, 25, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges(), length=6, gaps=0)
            walls = (
                builder.flats()
                .filter_by(Axis.Z, reverse=True)
                .sort_by_distance((25, 0, 0))[0:4]
            )
            miter(walls.vertices().group_by(Axis.Z)[-1], 45, through_bend=True)
        return builder

    def test_relief_across_a_mitered_wrapped_corner(self):
        """Mitering the bends brings them to a point together, so they meet
        along a seam in the blank rather than covering the same ground - and a
        relief can be divided between them along it. The blank is whole around
        such a corner, so the whole profile lands on material."""
        for radius in (1.0, 2.0, 3.0):
            with self.subTest(radius=radius):
                sheet = self.mitered_hole_sheet().sheet_local
                corner = min(
                    sheet.flats().sort_by(Axis.Z)[0].vertices(),
                    key=lambda v: (Vector(v) - Vector(12.5, -12.5, 0)).length,
                )
                result = corner_relief(
                    corner,
                    ReliefType.ROUND,
                    radius=radius,
                    sheet_parameters=self.PARAMETERS,
                )
                self.assertTrue(result.is_valid)
                # three quadrants of sheet plus one shared by the two bends
                self.assertAlmostEqual(
                    sheet.area - result.area,
                    pi * radius**2 * (0.75 + 0.25 * self.SCALE),
                    4,
                )

    def test_obround_lies_along_the_diagonal_into_the_base(self):
        """The slot is long on the corner's diagonal, so its round end reaches
        half its length into the base - further than a circle of its width."""
        length, width = 12.0, 5.0
        with BuildSheet(thickness=1, bend_radius=2) as tray:
            with BuildSketch():
                Rectangle(60, 40)
            flange(tray.rims(), length=15, gaps=3.1)
            base = tray.flats().sort_by(Axis.Z)[0]
            corners = base.vertices().filter_by(Convexity.CONVEX)
            self.assertEqual(len(corners), 4)
            result = corner_relief(
                corners, ReliefType.OBROUND, length=length, width=width
            )
        self.assertTrue(result.is_valid)
        after = result.flats().sort_by(Axis.Z)[0]
        margin = 0.3
        for corner in corners:
            corner = Vector(corner)
            toward = base.center() - corner
            inward = Vector(copysign(1, toward.X), copysign(1, toward.Y), 0)
            inward = inward.normalized()
            for reach, material in (
                (width / 2 + margin, False),
                (length / 2 - margin, False),
                (length / 2 + margin, True),
            ):
                with self.subTest(corner=tuple(corner), reach=reach):
                    point = corner + inward * reach
                    self.assertEqual(after.distance_to(point) < 1e-6, material)

    def test_a_wrapped_corner_relief_survives_forming(self):
        builder = self.hole_sheet()
        with builder:
            corner_relief(
                self.hole_corner(builder.sheet_local), ReliefType.ROUND, radius=1.5
            )
        parameters = builder.sheet_parameters
        flat = unfold(builder.sheet_local, sheet_parameters=parameters).flat
        part = thicken(builder.sheet_local, sheet_parameters=parameters)
        self.assertAlmostEqual(part.volume, flat.area, 6)

    def test_corner_vertex_is_removed(self):
        """A relief that leaves the corner in place has not opened it."""
        sheet = self.two_flange_sheet().sheet_local
        corner = Vector(self.shared_corner(sheet))
        result = corner_relief(
            self.shared_corner(sheet),
            ReliefType.ROUND,
            radius=3.0,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertFalse(
            any((Vector(v) - corner).length < TOLERANCE for v in result.vertices())
        )

    def test_offset_moves_the_relief_along_the_miter_line(self):
        """The distance is measured from the corner along the bisector of the
        two bends, whatever angle the corner makes, and a negative one goes
        into the base"""
        for sides in (3, 4, 6):
            with self.subTest(sides=sides):
                with BuildSheet(thickness=1, bend_radius=2) as builder:
                    with BuildSketch():
                        RegularPolygon(40, sides)
                    flange(builder.rims(), 10, gaps=3)
                    base = builder.flats().filter_by(Axis.Z)[0]
                    corner = base.vertices().sort_by(Axis.X)[-1]
                    corner_relief(corner, ReliefType.ROUND, radius=1, offset=-5)
                    (hole,) = builder.flats().filter_by(Axis.Z)[0].inner_wires()
                # the corner is at (40, 0) and its bisector is the X axis
                self.assertAlmostEqual(hole.bounding_box().center(), (35, 0, 0), 5)
                # moved clear of the corner, the relief leaves it in place
                self.assertTrue(
                    any(
                        (Vector(v) - Vector(40, 0, 0)).length < TOLERANCE
                        for v in builder.sheet.vertices()
                    )
                )

    def test_a_relief_keeps_its_shape_and_place_at_any_corner_angle(self):
        """The corner is laid out on the blank's own square axes, so a relief
        is the same shape on the blank whatever angle the corner makes, on
        the base, across the bends and into the flanges, and an offset is a
        true distance along the miter either way"""

        def blank(flat: Shell):
            faces = flat.faces()
            return faces[0].fuse(*faces[1:])

        for sides in (3, 6):
            for offset in (-3, 0, 2):
                with self.subTest(sides=sides, offset=offset):
                    with BuildSheet(thickness=1, bend_radius=2) as builder:
                        with BuildSketch():
                            RegularPolygon(40, sides)
                        flange(builder.rims(), 12, gaps=3)
                        before = blank(unfold().flat)
                        base = builder.flats().filter_by(Axis.Z)[0]
                        corner = base.vertices().sort_by(Axis.X)[-1]
                        corner_relief(corner, ReliefType.ROUND, radius=7, offset=offset)
                        after = blank(unfold().flat)
                    # the corner is at (40, 0) and its miter is the X axis
                    expected = before - Pos(40 + offset, 0) * Circle(7)
                    self.assertAlmostEqual(after.area, expected.area, 3)
                    self.assertAlmostEqual((after - expected).area, 0, 3)

    def test_an_offset_relief_sits_on_the_miter_of_a_closed_corner(self):
        """Between two flanges closed over a corner, a relief moved halfway
        along their miter lies wholly in the two bends: the blank loses the
        whole circle and the base nothing"""
        with BuildSheet(thickness=1.5, bend_radius=1.5) as builder:
            with BuildSketch():
                Rectangle(100, 100)
            flange(builder.rims(), 40, gaps=-1.3)
            before = precise_area(unfold().flat)
            base = builder.flats().filter_by(Axis.Z)[0]
            corners = base.vertices().filter_by(Convexity.CONVEX)
            corner_relief(
                corners, ReliefType.ROUND, radius=0.3, offset=1.3 * sqrt(2) / 2
            )
            after = precise_area(unfold().flat)
            self.assertAlmostEqual(
                builder.flats().filter_by(Axis.Z)[0].area, base.area, 6
            )
        self.assertTrue(builder.sheet.is_valid)
        self.assertAlmostEqual(before - after, 4 * pi * 0.3**2, 4)

    def test_offset_is_refused_where_it_means_nothing(self):
        sheet = self.two_flange_sheet().sheet_local
        corner = self.shared_corner(sheet)
        with self.assertRaisesRegex(ValueError, "does not accept offset"):
            corner_relief(
                corner,
                ReliefType.CONSTANT_WIDTH,
                depth=2,
                offset=1,
                sheet_parameters=self.PARAMETERS,
            )
        # past both bends with no flange there, the relief has nothing to cut
        with self.assertRaisesRegex(ValueError, "removed nothing"):
            corner_relief(
                corner,
                ReliefType.ROUND,
                radius=1,
                offset=30,
                sheet_parameters=self.PARAMETERS,
            )

    def test_builder_mode(self):
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            edges = builder.edges().filter_by(GeomType.LINE)
            flange(
                [edges.sort_by(Axis.Y)[-1], edges.sort_by(Axis.X)[-1]],
                length=20,
            )
            before = builder.sheet_local.area
            corner = self.shared_corner(builder.sheet_local)
            corner_relief(corner, ReliefType.ROUND, radius=3.0)
        quarter = pi * 3**2 / 4
        self.assertAlmostEqual(
            before - builder.sheet_local.area, quarter * (1 + 2 * self.SCALE), 5
        )

    def test_requires_a_vertex(self):
        with self.assertRaisesRegex(ValueError, "at least one vertex"):
            corner_relief(sheet_parameters=self.PARAMETERS)

    def test_takes_only_vertices(self):
        sheet = self.two_flange_sheet().sheet_local
        with self.assertRaisesRegex(ValueError, "only Vertices"):
            corner_relief(
                sheet.edges()[0],
                ReliefType.ROUND,
                radius=3.0,
                sheet_parameters=self.PARAMETERS,
            )

    def test_parameters_are_checked_per_type(self):
        sheet = self.two_flange_sheet().sheet_local
        corner = self.shared_corner(sheet)
        with self.assertRaisesRegex(ValueError, "radius is required"):
            corner_relief(corner, ReliefType.ROUND, sheet_parameters=self.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "must be positive"):
            corner_relief(
                corner, ReliefType.ROUND, radius=-1.0, sheet_parameters=self.PARAMETERS
            )
        with self.assertRaisesRegex(ValueError, "does not accept"):
            corner_relief(
                corner,
                ReliefType.SQUARE,
                size=5.0,
                depth=1.0,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "length must exceed width"):
            corner_relief(
                corner,
                ReliefType.OBROUND,
                length=3.0,
                width=8.0,
                sheet_parameters=self.PARAMETERS,
            )

    def test_corner_must_have_two_bends(self):
        sheet = self.two_flange_sheet().sheet_local
        opposite = min(
            sheet.vertices(),
            key=lambda vertex: (Vector(vertex) - Vector(-50, -30, 0)).length,
        )
        with self.assertRaisesRegex(ValueError, "expected 2"):
            corner_relief(
                opposite, ReliefType.ROUND, radius=3.0, sheet_parameters=self.PARAMETERS
            )


class TestCornerFill(unittest.TestCase):
    """Closing the corner that flanges built up beside each other leave open."""

    GAP = 0.15 * sqrt(2)  # what the tray's flange gaps leave between its walls

    @staticmethod
    def wall_ends(bs: BuildSheet) -> ShapeList[Edge]:
        """The upright ends of the tray's upper walls, two at each corner."""
        return bs.rims().filter_by(Axis.Z).filter_by(lambda e: e.center().Z > 30)

    @classmethod
    def stepped_tray(
        cls, long_step: float = 20, short_step: float = 50, angle: float = 90
    ) -> BuildSheet:
        """A tray whose walls step outward half way up, by more at its ends
        than along its sides, which leaves every corner open above the step."""
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(97, 197)
            flange(bs.rims(), 25, gaps=-0.9 * bs.bend_radius)
            corners = bs.flats().filter_by(Axis.Z).vertices()
            corner_relief(
                corners.filter_by(Convexity.CONVEX),
                relief_type=ReliefType.CONSTANT_WIDTH,
                depth=3,
            )
            for axis, step in ((Axis.Y, long_step), (Axis.X, short_step)):
                rims = bs.rims().filter_by(axis)
                jog(
                    rims.filter_by(lambda e: abs(e.center().Z - 26.5) < 1e-6),
                    -step,
                    angle=angle,
                    length=25,
                )
        return bs

    @classmethod
    def filled(cls, *args, **kwargs) -> tuple[Shell, Shell, BuildSheet]:
        """The tray before and after its corners are filled."""
        bs = cls.stepped_tray(*args)
        before = bs.sheet_local
        with bs:
            corner_fill(cls.wall_ends(bs), **kwargs)
        return before, bs.sheet_local, bs

    @staticmethod
    def across_the_corner(sheet: Shell) -> list[tuple[Face, Face]]:
        """The faces of the +X and +Y sides that face each other, level by level."""
        long_side = [
            f for f in sheet.faces() if f.center().X > 50 and abs(f.center().Y) < 1
        ]
        short_side = [
            f for f in sheet.faces() if f.center().Y > 100 and abs(f.center().X) < 1
        ]
        return [
            (face, other)
            for face in long_side
            for other in short_side
            if face.geom_type == other.geom_type
            and abs(face.center().Z - other.center().Z) < 0.5
        ]

    def test_the_flange_gap_carries_on_up_the_corner(self):
        before, after, bs = self.filled()
        # the opening above the step is as wide as the steps themselves
        self.assertGreater(
            max(a.distance_to(b) for a, b in self.across_the_corner(before)), 20
        )
        pairs = self.across_the_corner(after)
        self.assertEqual(len(pairs), 4)  # two bends, the step and the upper wall
        for face, other in pairs:
            self.assertAlmostEqual(face.distance_to(other), self.GAP, 5)
        # every face only grew: nothing was added to or taken from the sheet
        self.assertEqual(len(after.faces()), len(before.faces()))
        self.assertGreater(after.area, before.area)
        self.assertTrue(after.is_valid)

    def test_steps_of_different_widths_meet_on_the_diagonal(self):
        _, after, _ = self.filled()
        step = next(
            face
            for face, _ in self.across_the_corner(after)
            if face.geom_type == GeomType.PLANE and abs(face.normal_at().Z) > 0.5
        )
        # from where the inner fold lines cross, (53, 103), to where the outer
        # ones do, (68.5, 148.5) - and its mirror image at the step's other end
        for diagonal in (Vector(15.5, 45.5), Vector(15.5, -45.5)):
            slanted = [
                edge
                for edge in step.edges()
                if edge.tangent_at().cross(diagonal).length < 1e-6
            ]
            self.assertEqual(len(slanted), 1)

    def test_a_filled_tray_unfolds_and_thickens(self):
        _, after, bs = self.filled()
        flat, _ = unfold(after, sheet_parameters=bs.sheet_parameters)
        self.assertEqual(len(flat.faces()), len(after.faces()))
        self.assertTrue(flat.is_valid)
        part = materialize(bs)
        self.assertTrue(part.is_valid)
        self.assertEqual(len(part.solids()), 1)

    def test_a_gap_can_be_given(self):
        _, after, _ = self.filled(gap=1.0)
        for face, other in self.across_the_corner(after):
            if face.geom_type == GeomType.PLANE:
                self.assertAlmostEqual(face.distance_to(other), 1.0, 5)

    def test_corners_are_filled_one_pair_of_edges_at_a_time(self):
        before, after, _ = self.filled()
        bs = self.stepped_tray()
        with bs:
            ends = self.wall_ends(bs)
            corner_fill(ends.filter_by(lambda e: e.center().X > 0 and e.center().Y > 0))
        self.assertAlmostEqual(
            4 * (bs.sheet_local.area - before.area), after.area - before.area, 4
        )

    def test_the_ends_of_the_steps_fill_only_up_to_the_steps(self):
        bs = self.stepped_tray()
        with bs:
            steps = bs.rims().filter_by(Plane.XY)
            corner_fill(steps.filter_by(lambda e: abs(e.center().Z - 29.5) < 1e-6))
        for face, other in self.across_the_corner(bs.sheet_local):
            if face.center().Z < 29.6:  # the step and the bend below it
                self.assertAlmostEqual(face.distance_to(other), self.GAP, 5)
            else:  # the bend above the step and the upper wall stay open
                self.assertGreater(face.distance_to(other), 20)

    def test_algebra_mode(self):
        before, after, _ = self.filled()
        parameters = SheetMetalParameters(thickness=1.5, bend_radius=1.5)
        sheet = flange(
            Rectangle(97, 197).edges(), 25, gaps=-1.35, sheet_parameters=parameters
        )
        for axis, step in ((Axis.Y, 20), (Axis.X, 50)):
            rims = sheet.rims().filter_by(axis)
            sheet = jog(
                rims.filter_by(lambda e: abs(e.center().Z - 26.5) < 1e-6),
                -step,
                length=25,
                sheet_parameters=parameters,
            )
        ends = sheet.rims().filter_by(Axis.Z).filter_by(lambda e: e.center().Z > 30)
        result = corner_fill(ends)
        self.assertIsInstance(result, Shell)
        self.assertAlmostEqual(result.area - sheet.area, after.area - before.area, 4)

    def test_inclined_steps_meet_along_their_hip(self):
        _, after, bs = self.filled(20, 20, 60)
        pairs = self.across_the_corner(after)
        self.assertEqual(len(pairs), 4)
        for face, other in pairs:
            self.assertAlmostEqual(face.distance_to(other), self.GAP, 5)
        self.assertTrue(materialize(bs).is_valid)

    def test_sides_that_step_through_different_heights_are_refused(self):
        # inclined steps of different widths end at different heights, so the
        # fold lines either side of the corner no longer meet
        bs = self.stepped_tray(20, 30, 45)
        with bs, self.assertRaisesRegex(ValueError, "same heights"):
            corner_fill(self.wall_ends(bs))

    def test_edges_that_do_not_face_each_other_are_refused(self):
        bs = self.stepped_tray()
        with bs:
            ends = self.wall_ends(bs)
            with self.assertRaisesRegex(ValueError, "face exactly one other"):
                corner_fill(ends[:3])  # one end is left without its partner
            with self.assertRaisesRegex(ValueError, "face exactly one other"):
                # the top rims run along the fold lines and are not ends
                corner_fill(bs.rims().filter_by(Plane.XY).group_by(Axis.Z)[-1])
            with self.assertRaisesRegex(ValueError, "face exactly one other"):
                # the flanges off the base have nothing below them to carry on
                corner_fill(bs.rims().filter_by(Axis.Z).group_by(Axis.Z)[0])
            with self.assertRaisesRegex(ValueError, "gap must be positive"):
                corner_fill(ends, gap=0)

    def test_only_the_free_edges_of_flats_are_taken(self):
        bs = self.stepped_tray()
        with bs:
            with self.assertRaisesRegex(ValueError, "at least one pair"):
                corner_fill([])
            with self.assertRaisesRegex(ValueError, "takes only Edges"):
                corner_fill([self.wall_ends(bs)[0], bs.flats()[0]])
            with self.assertRaisesRegex(ValueError, "free edges of flats"):
                # the ends of the bends are free, but not edges of a flat
                corner_fill(bs.bends().edges().filter_by(GeomType.CIRCLE)[:2])
            with self.assertRaisesRegex(ValueError, "free edges of flats"):
                corner_fill(bs.fold_lines()[:2] or bs.bends()[0].edges())

    def test_flanges_whose_ends_are_not_parallel_need_a_gap(self):
        # a mitered wall end leaves a gap that widens up the corner, so there
        # is no one gap to carry on above it
        with BuildSheet(thickness=1.5, bend_radius=1.5) as bs:
            with BuildSketch():
                Rectangle(97, 197)
            flange(bs.rims(), 25, gaps=2)
            wall_top = bs.rims().filter_by(Axis.Y).sort_by(Axis.X)[-1]
            miter(wall_top.vertices().sort_by(Axis.Y)[-1], 20)
            for axis, step in ((Axis.Y, 20), (Axis.X, 50)):
                rims = bs.rims().filter_by(axis)
                jog(
                    rims.filter_by(lambda e: abs(e.center().Z - 26.5) < 1e-6),
                    -step,
                    length=25,
                )
            ends = self.wall_ends(bs).filter_by(
                lambda e: e.center().X > 0 and e.center().Y > 0
            )
            with self.assertRaisesRegex(ValueError, "not parallel.*give a gap"):
                corner_fill(ends)
            corner_fill(ends, gap=1)
        self.assertTrue(bs.sheet_local.is_valid)
        walls = [
            face
            for face in bs.flats()
            if face.center().Z > 35 and face.center().X > 0 and face.center().Y > 0
        ]
        self.assertEqual(len(walls), 2)
        self.assertAlmostEqual(walls[0].distance_to(walls[1]), 1, 5)


class TestBendRelief(unittest.TestCase):
    """Relief where a bend ends inside the sheet."""

    PARAMETERS = SheetMetalParameters(thickness=1, bend_radius=2)
    SCALE = 2 / 2.5  # reference radius over neutral radius, k = 0.5

    @classmethod
    def blank_removed(cls, before: Shell, after: Shell) -> float:
        """How much the blank loses - where a relief is laid out."""
        return (
            unfold(before, sheet_parameters=cls.PARAMETERS).flat.area
            - unfold(after, sheet_parameters=cls.PARAMETERS).flat.area
        )

    @staticmethod
    def tab_sheet(gap: float = 2.0) -> BuildSheet:
        """Two walls held back from the ends of their edges, so all four
        bends stop inside the blank without meeting another bend."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            flange(builder.edges().filter_by(Axis.X), length=20, gaps=gap)
        return builder

    @staticmethod
    def bends(sheet: Shell) -> ShapeList[Face]:
        """The bend faces of a sheet."""
        return sheet.faces().filter_by(GeomType.CYLINDER)

    def test_notches_reach_the_material_past_each_bend_end(self):
        """Four bend ends stop inside the blank, and each takes a notch of
        its own out of the face the sheet carries on into."""
        depth, width = 4.0, 1.5
        sheet = self.tab_sheet().sheet_local
        for relief_type, area in (
            (ReliefType.SQUARE, depth * width),
            (ReliefType.OBROUND, width * (depth - width / 2) + pi * width**2 / 8),
        ):
            with self.subTest(relief_type=relief_type):
                result = bend_relief(
                    self.bends(sheet),
                    relief_type,
                    depth=depth,
                    width=width,
                    sheet_parameters=self.PARAMETERS,
                )
                self.assertTrue(result.is_valid)
                self.assertAlmostEqual(sheet.area - result.area, 4 * area, 6)

    def test_round_is_a_hole_centred_on_the_end_of_the_fold_line(self):
        """A quarter of it lies past both the bend end and the fold line,
        where the blank has nothing to remove. It is a circle on the blank, so
        the quarter that crosses the bend reads smaller on the sheet."""
        radius = 1.5
        sheet = self.tab_sheet().sheet_local
        result = bend_relief(
            self.bends(sheet),
            ReliefType.ROUND,
            radius=radius,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertTrue(result.is_valid)
        self.assertAlmostEqual(
            self.blank_removed(sheet, result), 4 * 0.75 * pi * radius**2, 5
        )
        quarter = pi * radius**2 / 4
        self.assertAlmostEqual(
            sheet.area - result.area, 4 * quarter * (2 + self.SCALE), 6
        )

    def test_relief_survives_developing(self):
        """A relief cut in the flat pattern removes the same area folded."""
        sheet = self.tab_sheet().sheet_local
        # a K-factor of zero develops each bend at the radius of the shell
        # itself, so areas on the pattern and on the shell can be compared
        geometric = SheetMetalParameters(thickness=1, bend_radius=2, k_factor=0)
        for relief_type, kwargs in (
            (ReliefType.ROUND, {"radius": 1.5}),
            (ReliefType.SQUARE, {"depth": 3.0, "width": 1.5}),
            (ReliefType.OBROUND, {"depth": 3.0, "width": 1.5}),
        ):
            with self.subTest(relief_type=relief_type):
                result = bend_relief(
                    self.bends(sheet),
                    relief_type,
                    **kwargs,
                    sheet_parameters=self.PARAMETERS,
                )
                self.assertAlmostEqual(
                    sheet.area - result.area,
                    sheet.unfold(geometric).flat.area
                    - result.unfold(geometric).flat.area,
                    6,
                )

    def test_sizes_default_to_the_bend_and_the_thickness(self):
        """The notch reaches a bend radius plus a thickness past the fold
        line and is one thickness wide."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            flange(builder.edges().filter_by(Axis.X), length=20, gaps=2)
            before = builder.sheet_local.area
            bend_relief(self.bends(builder.sheet_local), ReliefType.SQUARE)
        removed = before - builder.sheet_local.area
        self.assertAlmostEqual(removed, 4 * (2 + 1) * 1, 6)

    def test_ends_that_reach_the_edge_of_the_blank_are_left_alone(self):
        """Without gaps the bends run the full width, so nothing needs
        relief and the selection acts as a filter rather than an error."""
        sheet = self.tab_sheet(gap=0).sheet_local
        result = bend_relief(
            self.bends(sheet),
            ReliefType.SQUARE,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertAlmostEqual(sheet.area, result.area, 9)

    def test_relief_on_a_flange_around_a_hole(self):
        """A fold line on the boundary of a hole has the sheet on the far side
        of it from the middle of the face, which is no guide to where the
        material is."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
                Rectangle(40, 20, mode=Mode.SUBTRACT)
            hole = builder.flats().sort_by(Axis.Z)[0].inner_wires()[0]
            flange(hole.edges().sort_by(Axis.X)[0], length=15, angle=45, gaps=3)
            before = builder.sheet_local.area
            bend_relief(builder.bends().sort_by(Face.length)[0], ReliefType.SQUARE)
        removed = before - builder.sheet_local.area
        self.assertAlmostEqual(removed, 2 * (2 + 1) * 1, 6)
        self.assertTrue(builder.sheet_local.is_valid)

    def test_overlapping_reliefs_are_a_corner(self):
        """Where two gapped flanges meet, the bend ends are close enough that
        their notches overlap and cut the corner of the sheet loose - one
        corner relief does the job of both."""
        with BuildSheet(thickness=1, bend_radius=2) as builder:
            with BuildSketch():
                Rectangle(100, 60)
            flange(builder.edges(), length=20, gaps=2)
            with self.assertRaisesRegex(ValueError, "separates part of the face"):
                bend_relief(self.bends(builder.sheet_local), ReliefType.SQUARE)

    def test_relief_wider_than_the_material_takes_the_corner_off(self):
        """A notch wider than the sheet past the bend end runs out through the
        edge of the blank, taking the corner with it."""
        sheet = self.tab_sheet(gap=2).sheet_local
        result = bend_relief(
            self.bends(sheet),
            ReliefType.SQUARE,
            depth=3,
            width=5,
            sheet_parameters=self.PARAMETERS,
        )
        self.assertTrue(result.is_valid)
        # four bend ends, each notch clipped to the 2 wide gap
        self.assertAlmostEqual(sheet.area - result.area, 4 * 3 * 2, 6)
        self.assertEqual(len(result.faces()), len(sheet.faces()))

    def test_input_validation(self):
        sheet = self.tab_sheet().sheet_local
        bends = self.bends(sheet)
        with self.assertRaisesRegex(ValueError, "at least one bend face"):
            bend_relief(sheet_parameters=self.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "only Faces"):
            bend_relief(
                sheet.edges()[0],
                ReliefType.SQUARE,
                depth=3,
                width=1,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "only cylindrical"):
            bend_relief(
                sheet.faces().filter_by(GeomType.PLANE)[0],
                ReliefType.SQUARE,
                depth=3,
                width=1,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "use corner_relief"):
            bend_relief(
                bends,
                ReliefType.CONSTANT_WIDTH,
                depth=3,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "does not accept radius"):
            bend_relief(
                bends, ReliefType.SQUARE, radius=2.0, sheet_parameters=self.PARAMETERS
            )
        with self.assertRaisesRegex(ValueError, "width must be positive"):
            bend_relief(
                bends,
                ReliefType.SQUARE,
                depth=3,
                width=-1,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "half the width"):
            bend_relief(
                bends,
                ReliefType.OBROUND,
                depth=1,
                width=4,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "sheet_parameters is required"):
            bend_relief(bends, ReliefType.SQUARE)

    def test_relief_at_every_bend_position(self):
        """A flange pulled back from the blank's edge leaves a strip of base
        beside each bend end; the notch takes that strip as well as its depth."""
        expected_setback = {
            BendPosition.BEND_OUTSIDE: 0.0,
            BendPosition.MATERIAL_INSIDE: 2 * tan(radians(45)),
            BendPosition.MATERIAL_OUTSIDE: (2 + 1) * tan(radians(45)),
            BendPosition.CENTER: (2 + 0.5) * pi / 2 / 2,
        }
        for position, setback in expected_setback.items():
            with self.subTest(position=position):
                with BuildSheet(thickness=1, bend_radius=2) as sheet:
                    with BuildSketch():
                        Rectangle(60, 40)
                    flange(
                        sheet.rims().sort_by(Axis.Y)[-1],
                        length=15,
                        position=position,
                        gaps=10,
                    )
                    before = unfold().flat.area
                    bend_relief(
                        sheet.bends()[0],
                        relief_type=ReliefType.SQUARE,
                        depth=3,
                        width=2,
                    )
                    after = unfold().flat.area
                self.assertTrue(sheet.sheet.is_valid)
                # two notches, each width wide and depth plus the setback deep
                self.assertAlmostEqual(before - after, 2 * 2 * (3 + setback), 3)


class TestBend(unittest.TestCase):
    """Folding a sheet along an edge it already carries."""

    PARAMETERS = SheetMetalParameters(
        thickness=1, bend_radius=1, sheet_surface=SheetSurface.NEUTRAL
    )
    ARC = pi / 2 * 1.5  # a 90 degree bend on the neutral surface, r=1, t=1

    @staticmethod
    def blank(cuts, width, depth=5.0) -> Shell:
        """A flat blank already divided along the lines it folds on.

        How a blank comes to carry those edges - imported with the outline, or
        marked on a sketch - is not this operation's business, so the tests
        sew one directly.
        """
        bounds = [0.0] + list(cuts) + [width]
        return Shell(
            [
                Face(
                    Plane.XY
                    * Pos(near, 0)
                    * Rectangle(
                        far - near, depth, align=(Align.MIN, Align.CENTER)
                    ).wire()
                )
                for near, far in zip(bounds, bounds[1:])
            ]
        )

    @classmethod
    def fold_line(cls, sheet: Shell, face: Face) -> Edge | None:
        """An edge of a face shared with a coplanar neighbour."""
        del sheet  # the face knows its sheet through the route it was selected by
        lines = face.fold_lines()
        return lines[0] if lines else None

    @classmethod
    def leftmost_fold(cls, sheet: Shell) -> tuple:
        """The foldable face nearest the origin, and its fold line."""
        face = min(
            (
                f
                for f in sheet.faces().filter_by(GeomType.PLANE)
                if cls.fold_line(sheet, f)
            ),
            key=lambda f: f.center().X,
        )
        return face, cls.fold_line(sheet, face)

    def test_the_bend_takes_its_own_width_from_the_sheet(self):
        """The sheet keeps the length it was drawn with: the strip the bend
        rolls up is exactly its arc on the reference surface."""
        sheet = self.blank([5.0], 10.0)
        face, line = self.leftmost_fold(sheet)
        result = bend(line, angle=90, radius=1, sheet_parameters=self.PARAMETERS)
        self.assertTrue(result.is_valid)
        legs = sorted(
            f.area / 5 for f in result.faces() if f.geom_type == GeomType.PLANE
        )
        arcs = [f.area / 5 for f in result.faces() if f.geom_type == GeomType.CYLINDER]
        self.assertAlmostEqual(arcs[0], self.ARC, 6)
        self.assertAlmostEqual(legs[-1], 5.0, 6)
        self.assertAlmostEqual(legs[0], 5.0 - self.ARC, 6)
        self.assertAlmostEqual(result.area / 5, 10.0, 6)

    def test_the_face_the_edge_came_from_is_the_one_that_stays(self):
        """An edge lies between two faces; the one it was selected from is
        what says which side holds still, and nothing is inferred from which
        side happens to be bigger."""
        for keep, expected in (("near", 3.0), ("far", 7.0)):
            with self.subTest(keep=keep):
                sheet = self.blank([3.0], 10.0)
                chooser = min if keep == "near" else max
                face = chooser(sheet.faces(), key=lambda f: f.center().X)
                result = bend(
                    self.fold_line(sheet, face),
                    angle=90,
                    radius=1,
                    sheet_parameters=self.PARAMETERS,
                )
                flat = [
                    f
                    for f in result.faces()
                    if f.geom_type == GeomType.PLANE and abs(f.center().Z) < 1e-9
                ]
                self.assertEqual(len(flat), 1)
                self.assertAlmostEqual(flat[0].area / 5, expected, 6)

    def test_position_moves_the_bend_along_the_line(self):
        """Each position names a feature of the formed bend that lands on the
        line, which sets how far back its near tangent sits."""
        for position, setback in (
            (BendPosition.BEND_OUTSIDE, 0.0),
            (BendPosition.MATERIAL_INSIDE, 1.0 * tan(radians(45))),
            (BendPosition.CENTER, pi / 2 * 1.5 / 2),
            (BendPosition.MATERIAL_OUTSIDE, 2.0 * tan(radians(45))),
        ):
            with self.subTest(position=position):
                sheet = self.blank([5.0], 10.0)
                face, line = self.leftmost_fold(sheet)
                result = bend(
                    line,
                    angle=90,
                    radius=1,
                    position=position,
                    sheet_parameters=self.PARAMETERS,
                )
                fixed = [
                    f
                    for f in result.faces()
                    if f.geom_type == GeomType.PLANE and abs(f.center().Z) < 1e-9
                ]
                self.assertAlmostEqual(fixed[0].area / 5, 5.0 - setback, 6)
                self.assertAlmostEqual(result.area / 5, 10.0, 6)

    def test_folds_chain_and_carry_what_is_attached(self):
        """A fold leaves the sheet's remaining fold lines alone, so the next
        one has something to work with, and swings everything beyond it."""
        sheet = self.blank([8.0, 16.0, 24.0], 32.0)
        for angle in (90, -90, 90):
            face, line = self.leftmost_fold(sheet)
            sheet = bend(line, angle=angle, radius=1, sheet_parameters=self.PARAMETERS)
        self.assertTrue(sheet.is_valid)
        self.assertEqual(len(sheet.faces()), 7)
        self.assertAlmostEqual(sheet.area / 5, 32.0, 6)
        part = thicken(sheet, sheet_parameters=self.PARAMETERS)
        self.assertAlmostEqual(
            part.volume, sheet.unfold(sheet_parameters=self.PARAMETERS).flat.area, 6
        )

    def test_input_validation(self):
        sheet = self.blank([5.0], 10.0)
        face, line = self.leftmost_fold(sheet)
        free = next(
            edge
            for edge in face.edges()
            if len(topo_explore_connected_faces(edge, sheet)) == 1
            and abs(edge.length - 5.0) < 1e-9
        )
        with self.assertRaisesRegex(ValueError, "requires a bend_line"):
            bend()
        with self.assertRaisesRegex(ValueError, "not selected through a face"):
            bend(
                Edge.make_line((5, -2.5, 0), (5, 2.5, 0)),
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "shared with exactly one other face"):
            bend(free, sheet_parameters=self.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "non-zero"):
            bend(line, angle=0, sheet_parameters=self.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "does not fit"):
            bend(line, angle=90, radius=4, sheet_parameters=self.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "never meet"):
            bend(
                line,
                angle=180,
                position=BendPosition.MATERIAL_INSIDE,
                sheet_parameters=self.PARAMETERS,
            )
        with self.assertRaisesRegex(ValueError, "sheet_parameters is required"):
            bend(line)

    def test_the_face_is_found_through_a_wire_too(self):
        """The face is the innermost one on the route, however many steps the
        selection took to reach the edge."""
        sheet = self.blank([5.0], 10.0)
        face = min(sheet.faces(), key=lambda f: f.center().X)
        line = min(
            (
                edge
                for edge in face.outer_wire().edges()
                if len(topo_explore_connected_faces(edge, sheet)) == 2
            ),
            key=lambda edge: edge.length,
        )
        self.assertEqual([type(s) for s in line.topo_path], [Shell, Face, Wire])
        result = bend(line, angle=90, radius=1, sheet_parameters=self.PARAMETERS)
        flat = [
            f
            for f in result.faces()
            if f.geom_type == GeomType.PLANE and abs(f.center().Z) < 1e-9
        ]
        self.assertAlmostEqual(flat[0].area / 5, 5.0, 6)

    def test_an_edge_without_a_face_behind_it_is_reported(self):
        """Taken off the sheet rather than through a face, an edge says
        nothing about which side stays put - and the topology cannot say
        either, since both faces are equally its own. Selecting the same edge
        through a face is the answer, and it is no more work."""
        sheet = self.blank([5.0], 10.0)
        loose = min(
            (
                edge
                for edge in sheet.edges()
                if len(topo_explore_connected_faces(edge, sheet)) == 2
            ),
            key=lambda edge: edge.length,
        )
        self.assertFalse(any(isinstance(step, Face) for step in loose.topo_path))
        with self.assertRaisesRegex(ValueError, "not selected through a face"):
            bend(loose, sheet_parameters=self.PARAMETERS)

    def test_an_edge_of_a_bend_cannot_name_the_fixed_side(self):
        """The face on the route has to be flat to fold about."""
        sheet = self.blank([5.0], 10.0)
        _, line = self.leftmost_fold(sheet)
        folded = bend(line, angle=90, radius=1, sheet_parameters=self.PARAMETERS)
        cylinder = folded.faces().filter_by(GeomType.CYLINDER)[0]
        tangent = cylinder.edges().filter_by(GeomType.LINE)[0]
        with self.assertRaisesRegex(ValueError, "selected through a planar face"):
            bend(tangent, sheet_parameters=self.PARAMETERS)

    def test_a_bend_cannot_be_folded_again(self):
        sheet = self.blank([5.0], 10.0)
        face, line = self.leftmost_fold(sheet)
        folded = bend(line, angle=90, radius=1, sheet_parameters=self.PARAMETERS)
        base = min(folded.faces().filter_by(GeomType.PLANE), key=lambda f: f.center().X)
        tangent = next(
            edge
            for edge in base.edges()
            if len(topo_explore_connected_faces(edge, folded)) == 2
        )
        with self.assertRaisesRegex(ValueError, "already bent"):
            bend(tangent, sheet_parameters=self.PARAMETERS)


class TestSheetShells(unittest.TestCase):
    """sheet_shells takes a sheet-metal solid apart into its two surfaces."""

    @staticmethod
    def bracket() -> Part:
        """A one-way bent part with a relief, a hole and a hem."""
        with BuildPart() as part:
            with BuildSheet(thickness=1.5, bend_radius=2) as sheet:
                with BuildSketch():
                    Rectangle(60, 40)
                    with Locations((-15, 0)):
                        Circle(4, mode=Mode.SUBTRACT)
                # the hole's edge is a rim too, and cannot be flanged
                flange(sheet.rims().filter_by(GeomType.LINE), length=20, gaps=3.1)
                base = sheet.flats().sort_by(Axis.Z)[0]
                corner_relief(
                    base.vertices().filter_by(Convexity.CONVEX),
                    ReliefType.ROUND,
                    radius=3,
                )
                rims = sheet.rims().filter_by(GeomType.LINE).group_by(Axis.Z)[-1]
                hem(rims.sort_by(Axis.X)[-1], width=6)
            thicken()
        return part.part

    @staticmethod
    def free_edges(shell: Shell) -> ShapeList[Edge]:
        """The boundary edges of an open shell."""
        return ShapeList(
            edge
            for edge in shell.edges()
            if len(topo_explore_connected_faces(edge, shell)) == 1
        )

    def test_plate(self):
        larger, smaller, thickness = sheet_shells(Box(40, 30, 2))
        self.assertAlmostEqual(thickness, 2, 6)
        self.assertAlmostEqual(larger.area, 1200, 6)
        self.assertAlmostEqual(smaller.area, 1200, 6)
        self.assertEqual(len(larger.faces()), 1)
        self.assertEqual(len(smaller.faces()), 1)

    def test_extruded_profile(self):
        """Along an extruded profile every sheet face measures the length of
        the part, so more faces share that than the thickness; taking them
        away leaves the two ends, which are not the sheet's surfaces"""
        profile = Rectangle(40, 20) - Pos(0, 2) * Rectangle(36, 20)
        channel = extrude(profile.face(), 300)
        larger, smaller, thickness = sheet_shells(channel)
        self.assertAlmostEqual(thickness, 2, 6)
        self.assertEqual(len(larger.faces()), 3)
        self.assertEqual(len(smaller.faces()), 3)
        self.assertAlmostEqual(larger.area, (40 + 2 * 20) * 300, 4)
        self.assertAlmostEqual(smaller.area, (36 + 2 * 18) * 300, 4)

    def test_narrower_than_thick(self):
        """A width smaller than the thickness that several faces share is
        passed over, since its faces do not separate two surfaces"""
        slots = [Pos(19, y, 0) * Box(4, 0.5, 2) for y in (-8, 0, 8)]
        larger, smaller, thickness = sheet_shells(Box(40, 30, 2) - slots)
        self.assertAlmostEqual(thickness, 2, 6)
        self.assertAlmostEqual(larger.area, 1200 - 3 * 1.5, 4)
        self.assertAlmostEqual(smaller.area, larger.area, 4)

    def test_given_thickness(self):
        """A known thickness is used as given, with nothing searched for"""
        part = self.bracket()
        found = sheet_shells(part)
        given = sheet_shells(part, thickness=1.5)
        self.assertEqual(given[2], 1.5)
        self.assertAlmostEqual(given[0].area, found[0].area, 6)
        self.assertAlmostEqual(given[1].area, found[1].area, 6)
        # a plate is a sheet three ways; only being told picks the others
        larger, smaller, thickness = sheet_shells(Box(40, 30, 2), thickness=30)
        self.assertEqual(thickness, 30)
        self.assertAlmostEqual(larger.area, 80, 6)
        self.assertAlmostEqual(smaller.area, 80, 6)
        # the wrong thickness is refused rather than replaced by a found one
        with self.assertRaisesRegex(ValueError, "1.2 apart form"):
            sheet_shells(part, thickness=1.2)
        with self.assertRaisesRegex(ValueError, "thickness must be positive"):
            sheet_shells(part, thickness=0)

    def test_bends_settle_the_thickness(self):
        """A bend's two surfaces are coaxial cylinders a thickness apart; a
        rolled tube has no flat but its ends, which measure its length"""
        larger, smaller, thickness = sheet_shells(Cylinder(20, 100) - Cylinder(18, 100))
        self.assertAlmostEqual(thickness, 2, 6)
        self.assertAlmostEqual(larger.area, 2 * pi * 20 * 100, 4)
        self.assertAlmostEqual(smaller.area, 2 * pi * 18 * 100, 4)
        # a counterbore's cylinders are coaxial too, but end to end
        plate = Box(40, 30, 3) - Cylinder(3, 3) - Pos(0, 0, 1) * Cylinder(6, 1)
        self.assertEqual(_bend_pairs(plate.faces()), [])

    def test_a_face_pairs_with_the_first_face_behind_it(self):
        """A channel's wall is a sheet thick, though its shadow goes on across
        the web to the slot walls a hair further and the far wall beyond"""
        profile = Rectangle(110, 60, align=(Align.CENTER, Align.MIN)) - Rectangle(
            90, 60, align=(Align.CENTER, Align.MIN)
        ).moved(Pos(0, 10))
        channel = extrude(profile.face(), 300)
        slots = [
            extrude(
                Plane.XZ.offset(-20)
                * SlotOverall(24, 8, rotation=90).face().moved(Pos(x, z)),
                40,
            )
            for x in (-40, 40)
            for z in (50, 150, 250)
        ]
        larger, smaller, thickness = sheet_shells(channel - slots)
        self.assertAlmostEqual(thickness, 10, 6)
        self.assertEqual(len(larger.faces()), 3)
        self.assertEqual(len(smaller.faces()), 3)
        self.assertAlmostEqual(
            larger.area, (110 + 2 * 60) * 300 - 6 * (16 * 8 + pi * 16), 4
        )

    def test_thickness_is_as_measured(self):
        """A sixteenth of an inch, which does not round to three places"""
        _, _, thickness = sheet_shells(Box(40, 30, 1.5875))
        self.assertAlmostEqual(thickness, 1.5875, 6)

    def test_bracket(self):
        part = self.bracket()
        larger, smaller, thickness = sheet_shells(part)
        self.assertAlmostEqual(thickness, 1.5, 4)
        self.assertTrue(larger.is_valid and smaller.is_valid)
        self.assertGreater(larger.area, smaller.area)
        # the two surfaces mirror each other, and the rest is thickness
        self.assertEqual(len(larger.faces()), len(smaller.faces()))
        thickness_faces = [
            f
            for f in part.faces()
            if all(not f.is_same(g) for g in larger.faces() + smaller.faces())
        ]
        self.assertEqual(
            len(part.faces()), 2 * len(larger.faces()) + len(thickness_faces)
        )
        self.assertGreater(len(thickness_faces), 0)
        # the surfaces are open only where a thickness face joins them
        thick_edges = {hash(e) for f in thickness_faces for e in f.edges()}
        for shell in (larger, smaller):
            free = self.free_edges(shell)
            self.assertTrue(free)
            self.assertTrue(all(hash(e) in thick_edges for e in free))
        # a part bent one way: the larger surface is outside the smaller one
        outer, inner = larger.bounding_box(), smaller.bounding_box()
        self.assertGreater(outer.size.X, inner.size.X)
        self.assertGreater(outer.size.Z, inner.size.Z)

    def test_solid_and_part_agree(self):
        part = self.bracket()
        from_part = sheet_shells(part)
        from_solid = sheet_shells(part.solid())
        self.assertAlmostEqual(from_part[2], from_solid[2], 6)
        self.assertAlmostEqual(from_part[0].area, from_solid[0].area, 6)

    def test_reference_shell_unfolds(self):
        """A recovered surface is a usable reference shell."""
        part = self.bracket()
        larger, smaller, thickness = sheet_shells(part)
        parameters = SheetMetalParameters(
            thickness=thickness, sheet_surface=SheetSurface.INSIDE
        )
        flat = unfold(smaller, sheet_parameters=parameters).flat
        self.assertTrue(flat.is_valid)
        self.assertTrue(all(f.is_planar for f in flat.faces()))

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "one solid"):
            sheet_shells(Box(1, 1, 1) + Pos(5, 0, 0) * Box(1, 1, 1))
        # a cube's faces all pair at the same distance, into one surface; a
        # sphere has no pair at all
        with self.assertRaisesRegex(ValueError, "not the two sides"):
            sheet_shells(Box(10, 10, 10))
        with self.assertRaisesRegex(ValueError, "no pair of faces"):
            sheet_shells(Sphere(5))
        with self.assertRaisesRegex(ValueError, "tolerance"):
            sheet_shells(Box(40, 30, 2), tolerance=0)


if __name__ == "__main__":
    unittest.main()
