"""

build123d common tests

name: test_build_common.py
by:   Gumyr
date: July 25th 2022

desc: Unit tests for the build123d common module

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
from math import pi
from scipy.linalg import norm as scipy_norm
from scipy.spatial.transform import Rotation as scipy_Rotation
from build123d import *
from build123d import flatten_sequence
from build123d.build_common import BaseObject, BaseObjectMeta, Builder, LocationList


class ContextProbe(BaseObject):
    """Record contexts visible during an isolated object construction."""

    def __init__(self, nested=False, fail=False):
        self.object_context = self._get_object_context()
        self.builder_context = Builder._get_context(log=False)
        self.explicit_builder_context = Builder._get_context(self, log=False)
        self.location_context = LocationList._get_context()
        self.object_locations = self._get_object_locations()
        if nested:
            with BuildPart() as internal_builder:
                self.child = ContextProbe()
                self.internal_builder_after_child = Builder._get_context(log=False)
            self.internal_builder = internal_builder
            self.object_context_after_child = self._get_object_context()
        else:
            self.child = None
        if fail:
            raise RuntimeError("probe failure")


def _assertTupleAlmostEquals(self, expected, actual, places, msg=None):
    """Check Tuples"""
    for i, j in zip(actual, expected):
        self.assertAlmostEqual(i, j, places, msg=msg)


unittest.TestCase.assertTupleAlmostEquals = _assertTupleAlmostEquals


class TestFlattenSequence(unittest.TestCase):
    """Test the flatten_sequence helper function"""

    def test_single_object(self):
        self.assertListEqual(flatten_sequence("a"), ["a"])

    def test_sequence(self):
        self.assertListEqual(flatten_sequence("a", "b", "c"), ["a", "b", "c"])

    def test_list(self):
        self.assertListEqual(flatten_sequence(["a", "b", "c"]), ["a", "b", "c"])

    def test_list_sequence(self):
        self.assertListEqual(
            flatten_sequence(["a", "b", "c"], "d"), ["a", "b", "c", "d"]
        )

    def test_sequence_tuple(self):
        self.assertListEqual(
            flatten_sequence("a", ("b", "c", "d"), "e"), ["a", "b", "c", "d", "e"]
        )

    def test_iterators(self):
        self.assertListEqual(flatten_sequence(map(str, range(3))), ["0", "1", "2"])
        self.assertListEqual(
            flatten_sequence(str(value) for value in range(3)), ["0", "1", "2"]
        )

    def test_points(self):
        self.assertListEqual(
            flatten_sequence("a", (1, 2, 3), "e"), ["a", (1, 2, 3), "e"]
        )

        self.assertListEqual(
            flatten_sequence("a", (1.0, 2.0, 3.0), "e"), ["a", (1.0, 2.0, 3.0), "e"]
        )

    def test_list_points(self):
        """Lists of two or three numbers are points, like tuples (#534)"""
        self.assertListEqual(flatten_sequence([0, -5], [0, 5]), [[0, -5], [0, 5]])
        self.assertListEqual(
            flatten_sequence([[0, 0], [1, 1.5, 2]]), [[0, 0], [1, 1.5, 2]]
        )
        self.assertListEqual(
            flatten_sequence("a", [(1, 2), [3, 4]], "e"), ["a", (1, 2), [3, 4], "e"]
        )

    def test_lists_that_are_not_points(self):
        """Other lists of scalars are still flattened (#534)"""
        self.assertListEqual(flatten_sequence([]), [])
        self.assertListEqual(flatten_sequence([1]), [1])
        self.assertListEqual(flatten_sequence([True, False]), [True, False])
        self.assertListEqual(flatten_sequence([1, 2, 3, 4]), [1, 2, 3, 4])
        self.assertListEqual(flatten_sequence([1, "a"]), [1, "a"])

    def test_group_slice(self):
        with BuildSketch() as s3:
            Circle(55 / 2 + 3)
            Rectangle(23 + 6, 42, align=(Align.CENTER, Align.MIN))
            Circle(55 / 2, mode=Mode.SUBTRACT)
            Rectangle(23, 42, mode=Mode.SUBTRACT, align=(Align.CENTER, Align.MIN))
            vertex_groups = s3.vertices().group_by(Axis.Y)[0:2]

        self.assertListEqual(
            flatten_sequence(vertex_groups),
            [
                vertex_groups[0][0],
                vertex_groups[0][1],
                vertex_groups[1][0],
                vertex_groups[1][1],
            ],
        )


class TestBuilder(unittest.TestCase):
    """Test the Builder base class"""

    def test_label_propagates_to_builder_output(self):
        """Builder labels are applied to the final output on context exit."""
        with BuildPart() as part_builder:
            part_builder.label = "part label"
            Box(1, 1, 1)

        with BuildSketch() as sketch_builder:
            sketch_builder.label = "sketch label"
            Rectangle(1, 1)

        self.assertEqual(part_builder.label, "part label")
        self.assertEqual(sketch_builder.label, "sketch label")
        self.assertEqual(part_builder.part.label, "part label")
        self.assertEqual(sketch_builder.sketch.label, "sketch label")

    def test_color_and_material_propagate_to_builder_output(self):
        """Builder color and material reach the placed output, with or without a
        workplane, as the label does"""
        with BuildPart() as flat:
            flat.color = "red"
            flat.material = "stainless"
            Box(1, 1, 1)
        with BuildPart(Plane.XZ) as placed:
            placed.color = (0, 0, 1)
            placed.material = "stainless"
            Box(1, 1, 1)
        with BuildPart() as outer:
            with BuildPart(Plane.XZ, Plane.YZ) as nested:
                nested.color = Color("green")
                Box(1, 1, 1)
        with BuildSketch(Plane.XZ) as sketch_builder:
            sketch_builder.color = "red"
            Rectangle(1, 1)

        for builder in (flat, placed):
            self.assertEqual(builder.material, builder.part.material)
            self.assertEqual(builder.part.material.name, "Stainless_G304_ANNEALED")
        self.assertEqual(flat.part.color, Color("red"))
        self.assertEqual(placed.part.color, Color(0, 0, 1))
        self.assertEqual(nested.part.color, Color("green"))
        self.assertEqual(sketch_builder.sketch.color, Color("red"))
        self.assertIsNone(outer.color)
        self.assertIsNone(outer.material)

    def test_builder_color_beats_material_color(self):
        """An assigned color wins over the one the material would bring"""
        with BuildPart(Plane.XZ) as builder:
            builder.material = "stainless"
            builder.color = "red"
            Box(1, 1, 1)
        self.assertEqual(builder.part.color, Color("red"))

    def test_attributes_set_on_output_as_last_step_are_kept(self):
        """A label, color or material assigned to the placed output as the last
        step before exit reaches the result, with a workplane, within Locations
        and in a nested sketch, where the output read while open is a copy"""
        with BuildPart() as flat:
            Box(1, 1, 1)
            flat.part.label = "flat"
            flat.part.material = "stainless"
        with BuildPart(Plane.XZ) as placed:
            Box(1, 1, 1)
            self.assertIs(placed.part, placed.part)
            placed.part.label = "placed"
            placed.part.material = "stainless"
            placed.part.color = "red"
        with BuildPart() as outer:
            with Locations((0, 0, 0), (5, 0, 0)):
                with BuildPart() as located:
                    Box(1, 1, 1)
                    located.part.label = "located"
            with BuildSketch(Plane.XZ) as nested_sketch:
                Rectangle(1, 1)
                nested_sketch.sketch.color = "blue"
            extrude(amount=1)

        for builder, label in ((flat, "flat"), (placed, "placed")):
            self.assertEqual(builder.part.label, label)
            self.assertEqual(builder.part.material.name, "Stainless_G304_ANNEALED")
        self.assertEqual(placed.part.color, Color("red"))
        self.assertEqual(located.part.label, "located")
        self.assertEqual(nested_sketch.sketch.color, Color("blue"))
        self.assertEqual(outer.part.label, "")
        self.assertIsNone(outer.material)

    def test_builder_attributes_win_over_those_set_on_output(self):
        """The builder's own attribute overrides one assigned to its output"""
        with BuildPart(Plane.XZ) as builder:
            builder.material = "stainless"
            Box(1, 1, 1)
            builder.part.material = "aluminum"
        self.assertEqual(builder.part.material.name, "Stainless_G304_ANNEALED")

    def test_attributes_set_on_output_before_a_later_step_are_not_kept(self):
        """Only the last step before exit counts: a later operation makes a new
        product without the attributes"""
        with BuildPart(Plane.XZ) as builder:
            Box(1, 1, 1)
            builder.part.label = "early"
            Box(2, 2, 2)
        self.assertEqual(builder.part.label, "")

    def test_builder_color_and_material_validation(self):
        builder = BuildPart()
        builder.color = None
        builder.material = None
        self.assertIsNone(builder.color)
        self.assertIsNone(builder.material)
        with self.assertRaises(TypeError):
            builder.material = 42

    def test_exit(self):
        """test transferring objects to parent"""
        with BuildPart() as outer:
            with BuildSketch() as inner:
                Circle(1)
            self.assertEqual(len(outer.pending_faces), 1)
            with BuildSketch() as inner:
                with BuildLine():
                    CenterArc((0, 0), 1, 0, 360)
                make_face()
            self.assertEqual(len(outer.pending_faces), 2)

    def test_base_object_context_firewall(self):
        with BuildPart() as builder:
            Box(1, 1, 1)
            with Locations((1, 2, 3)):
                probe = ContextProbe(nested=True)

                self.assertIsNone(probe.builder_context)
                self.assertIs(probe.explicit_builder_context, builder)
                self.assertEqual(probe.location_context.locations, [Location()])
                self.assertIs(probe.object_context.owner.root, probe)
                self.assertIsNot(probe.child.object_context, probe.object_context)
                self.assertIs(probe.child.object_context.owner.root, probe.child)
                self.assertIs(
                    probe.child.object_context.parent.parent,
                    probe.object_context,
                )
                self.assertIs(
                    probe.child.object_context.publication_target,
                    probe.internal_builder,
                )
                self.assertIsNone(probe.child.builder_context)
                self.assertIs(
                    probe.internal_builder_after_child, probe.internal_builder
                )
                self.assertIs(probe.object_context_after_child, probe.object_context)
                self.assertEqual(
                    probe.object_context.publication_locations,
                    (Location((1, 2, 3)),),
                )
                self.assertEqual(probe.object_locations, (Location((1, 2, 3)),))
                self.assertIs(Builder._get_context(log=False), builder)
                self.assertIsNotNone(LocationList._get_context())

    def test_base_object_context_restored_after_exception(self):
        with BuildPart() as builder:
            Box(1, 1, 1)
            with Locations((1, 2, 3)):
                with self.assertRaisesRegex(RuntimeError, "probe failure"):
                    ContextProbe(fail=True)

                self.assertIs(Builder._get_context(log=False), builder)
                self.assertIsNotNone(LocationList._get_context())

    def test_base_object_algebra_fast_path(self):
        probe = ContextProbe()

        self.assertIsNone(probe.object_context)
        self.assertIsNone(probe.builder_context)
        self.assertEqual(probe.object_locations, ())

    def test_plane_with_no_x(self):
        with BuildPart() as p:
            Box(1, 1, 1)
            front = p.faces().sort_by(Axis.X)[-1]
            with BuildSketch(front):
                offset(front, amount=-0.1)
            extrude(amount=0.1)
        self.assertAlmostEqual(p.part.volume, 1**3 + 0.1 * (1 - 2 * 0.1) ** 2, 4)

    def test_no_workplane(self):
        with BuildSketch() as s:
            Circle(1)

    def test_vertex(self):
        with BuildLine() as l:
            CenterArc((0, 0), 1, 0, 360)
            v = l.vertex()
        self.assertTrue(isinstance(v, Vertex))

        with BuildLine() as l:
            CenterArc((0, 0), 1, 0, 90)
            with self.assertRaisesRegex(ValueError, "Expected exactly one vertex"):
                l.vertex()

    def test_edge(self):
        with BuildLine() as l:
            CenterArc((0, 0), 1, 0, 90)
            e = l.edge()
        self.assertTrue(isinstance(e, Edge))

        with BuildSketch() as s:
            Rectangle(1, 1)
            with self.assertRaisesRegex(ValueError, "Expected exactly one edge"):
                s.edge()

    def test_wire(self):
        with BuildSketch() as s:
            Rectangle(1, 1)
            w = s.wire()
        self.assertTrue(isinstance(w, Wire))

        with BuildPart() as p:
            Box(1, 1, 1)
            with self.assertRaisesRegex(ValueError, "Expected exactly one wire"):
                p.wire()

    def test_face(self):
        with BuildSketch() as s:
            Rectangle(1, 1)
            f = s.face()
        self.assertTrue(isinstance(f, Face))

        with BuildPart() as p:
            Box(1, 1, 1)
            with self.assertRaisesRegex(ValueError, "Expected exactly one face"):
                p.face()

    def test_solid(self):
        s = Box(1, 1, 1).solid()
        self.assertTrue(isinstance(s, Solid))

        with BuildPart() as p:
            with BuildSketch():
                Text("Two", 10)
            extrude(amount=5)
            with self.assertRaisesRegex(ValueError, "Expected exactly one solid"):
                p.solid()

    def test_placements_as_list(self):
        with BuildPart() as p:
            Box(1, 1, 1)
            with BuildSketch(p.faces() >> Axis.Z):
                Rectangle(0.25, 0.25)
            extrude(amount=0.25)
        self.assertAlmostEqual(p.part.volume, 1**3 + 0.25**3, 5)

        with self.assertRaises(ValueError):
            with BuildLine([Plane.XY, Plane.XZ]):
                Line((0, 0), (1, 1))

    def test_invalid_boolean_operations(self):
        with BuildPart() as a:
            Box(1, 1, 1)

        with BuildPart() as b:
            Cylinder(1, 1)

        with self.assertRaises(RuntimeError):
            c = a + b

        with self.assertRaises(RuntimeError):
            c = a - b

        with self.assertRaises(RuntimeError):
            c = a & b

    def test_invalid_methods(self):
        with BuildPart() as a:
            Box(1, 1, 1)

        with self.assertRaises(AttributeError):
            a.export_stl("invalid.stl")

    def test_invalid_placement(self):
        with self.assertRaisesRegex(ValueError, "does not accept placement"):
            BuildPart(5)

    def test_select_last_excludes_faces_the_operation_only_rebuilt(self):
        """A cylinder standing on a box: the box top gets a circle cut into it
        but it is not a face the operation created."""
        with BuildPart() as builder:
            Box(10, 10, 10)
            with Locations((0, 0, 5)):
                Cylinder(2, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
            last = builder.faces(Select.LAST)
            self.assertEqual(len(last), 2)
            self.assertEqual(
                {f.geom_type for f in last}, {GeomType.CYLINDER, GeomType.PLANE}
            )
            self.assertTrue(all(f.center().Z > 5 for f in last))
            # the edges of the new faces, including the circle shared with the top
            self.assertEqual(len(builder.edges(Select.LAST)), 3)

    def test_select_last_and_new_after_a_cut(self):
        with BuildPart() as builder:
            Box(10, 10, 10)
            Hole(1)
            # the hole wall was brought in by the cutter; the circles are new
            self.assertEqual(len(builder.faces(Select.LAST)), 1)
            self.assertEqual(builder.faces(Select.LAST)[0].geom_type, GeomType.CYLINDER)
            self.assertEqual(len(builder.faces(Select.NEW)), 0)
            self.assertEqual(len(builder.edges(Select.NEW)), 2)
            self.assertTrue(
                all(e.geom_type == GeomType.CIRCLE for e in builder.edges(Select.NEW))
            )

    def test_select_last_after_a_fillet_is_the_fillet(self):
        with BuildPart() as builder:
            Box(10, 10, 10)
            fillet(builder.edges().filter_by(Axis.Z), 1)
            last = builder.faces(Select.LAST)
            self.assertEqual(len(last), 4)
            self.assertTrue(all(f.geom_type == GeomType.CYLINDER for f in last))
            self.assertEqual(len(builder.faces(Select.NEW)), 4)
            # the fillets' seams and arcs, but not the trimmed box edges
            self.assertEqual(len(builder.edges(Select.NEW)), 16)
            self.assertEqual(len(builder.edges(Select.LAST)), 16)

    def test_select_last_includes_shared_vertices_of_new_edges(self):
        """The vertex a new edge shares with an old one belongs to the new edge."""
        with BuildLine() as builder:
            Line((0, 0), (1, 0))
            Line((1, 0), (1, 1))
            self.assertEqual(len(builder.vertices(Select.LAST)), 2)
            # but neither vertex is new: both existed on the edge that was added
            self.assertEqual(len(builder.vertices(Select.NEW)), 0)

    def test_select_without_a_record_treats_the_unfamiliar_as_new(self):
        """A replacement that arrives with no record of how it was made is
        compared with what was there: identical sub-shapes are untouched, the
        rest are new."""
        with BuildPart() as builder:
            Box(10, 10, 10)
            add(Box(20, 20, 20), mode=Mode.REPLACE)
            self.assertEqual(len(builder.faces(Select.LAST)), 6)
            self.assertEqual(len(builder.faces(Select.NEW)), 6)
            self.assertEqual(len(builder.solids(Select.NEW)), 1)

    def test_new_edges_is_deprecated(self):
        with BuildPart() as builder:
            Box(1, 1, 1)
            Cylinder(0.25, 3)
            with self.assertWarns(DeprecationWarning):
                self.assertEqual(len(builder.new_edges), 2)

    def test_select_after_a_sketch_chamfer(self):
        """A 2D chamfer records: the chamfer edges are new, the face was rebuilt."""
        with BuildSketch() as sketch:
            Rectangle(10, 10)
            chamfer(sketch.vertices(), 1)
            self.assertEqual(len(sketch.edges(Select.NEW)), 4)
            self.assertEqual(len(sketch.edges(Select.LAST)), 4)
            self.assertEqual(len(sketch.faces(Select.LAST)), 0)

    def test_select_after_a_sketch_fillet(self):
        """The custom 2D fillet records: arcs new, trimmed edges and face rebuilt."""
        with BuildSketch() as sketch:
            Rectangle(10, 10)
            fillet(sketch.vertices(), 1)
            self.assertEqual(len(sketch.edges()), 8)
            self.assertEqual(len(sketch.edges(Select.NEW)), 4)
            self.assertEqual(len(sketch.edges(Select.LAST)), 4)
            self.assertEqual(len(sketch.faces(Select.LAST)), 0)
            self.assertEqual(len(sketch.vertices(Select.NEW)), 8)

    def test_select_after_a_partial_line_fillet(self):
        """One corner filleted: one arc and its two ends are new, nothing else."""
        with BuildLine() as line:
            Polyline((0, 0), (10, 0), (10, 10), (0, 10), close=True)
            fillet(line.vertices().sort_by_distance((10, 10, 0))[0:1], 2)
            self.assertEqual(len(line.edges()), 5)
            self.assertEqual(len(line.edges(Select.NEW)), 1)
            self.assertEqual(line.edges(Select.NEW)[0].geom_type, GeomType.CIRCLE)
            self.assertEqual(len(line.vertices(Select.NEW)), 2)
            self.assertEqual(len(line.edges(Select.LAST)), 1)

    def test_select_after_a_line_chamfer(self):
        """The record rides on the wire the operation returns, not on the edges
        the builder breaks it into."""
        with BuildLine() as line:
            Polyline((0, 0), (10, 0), (10, 10), (0, 10), close=True)
            chamfer(line.vertices(), 1)
            self.assertEqual(len(line.edges()), 8)
            self.assertEqual(len(line.edges(Select.NEW)), 4)

    def test_select_new_for_every_shape_type(self):
        """Select.NEW answers for every type once an operation has a history."""
        with BuildPart() as builder:
            Box(1, 1, 1)
            for selector in (
                builder.vertices,
                builder.edges,
                builder.faces,
                builder.solids,
            ):
                with self.subTest(selector=selector.__name__):
                    self.assertEqual(len(selector(Select.NEW)), 0)
            Cylinder(0.25, 3)
            # the two circles where the cylinder meets the box, and the merged solid
            self.assertEqual(len(builder.edges(Select.NEW)), 2)
            self.assertEqual(len(builder.vertices(Select.NEW)), 2)
            self.assertEqual(len(builder.faces(Select.NEW)), 0)
            self.assertEqual(len(builder.solids(Select.NEW)), 1)
            self.assertEqual(len(builder.wires(Select.NEW)), 2)

    def test_multiple(self):
        with BuildPart() as test:
            with BuildLine() as l:
                Line((0, 0), (1, 0))
                Line((0, 0), (0, 1))
        self.assertEqual(len(test.pending_edges), 2)

    def test_workplane_popping(self):
        # If BuildSketch pushes and pops its workplanes correctly, the order shouldn't matter
        with BuildPart(Plane.XZ) as a:
            with BuildSketch():
                Circle(1)
            Cylinder(1, 5)

        with BuildPart(Plane.XZ) as b:
            Cylinder(1, 5)
            with BuildSketch():
                Circle(1)
        self.assertAlmostEqual(a.part.volume, (a.part & b.part).volume, 4)


class TestCommonOperations(unittest.TestCase):
    """Test custom operators"""

    def test_matmul(self):
        self.assertTupleAlmostEquals(
            Edge.make_line((0, 0, 0), (1, 1, 1)) @ 0.5, (0.5, 0.5, 0.5), 5
        )

    def test_mod(self):
        self.assertTupleAlmostEquals(Wire.make_circle(10) % 0.5, (0, -1, 0), 5)

    def test_xor(self):
        helix_loc = Edge.make_helix(2 * pi, 1, 1) ^ 0
        self.assertTupleAlmostEquals(helix_loc.position, (1, 0, 0), 5)
        self.assertTupleAlmostEquals(helix_loc.orientation, (-45, 0, 180), 5)


class TestLocations(unittest.TestCase):
    def test_list_points(self):
        """Locations accepts points given as lists (#534)"""
        from_lists = Locations([1, 2], [3, 4, 5]).local_locations
        from_tuples = Locations((1, 2), (3, 4, 5)).local_locations
        self.assertEqual(len(from_lists), 2)
        for list_loc, tuple_loc in zip(from_lists, from_tuples):
            self.assertEqual(list_loc, tuple_loc)
        nested = Locations([[1, 2], [3, 4, 5]]).local_locations
        self.assertEqual(nested, from_tuples)

    def test_location_list_product(self):
        """g1 * g2 composes two location lists as nesting g2 inside g1 does"""
        g1 = GridLocations(1, 1, 2, 2)
        g2 = GridLocations(4, 4, 2, 1)
        product = g1 * g2
        with g1:
            nested = GridLocations(4, 4, 2, 1).locations
        self.assertIsInstance(product, LocationList)
        self.assertEqual(len(product.locations), 8)
        for composed, expected in zip(product, nested):
            self.assertEqual(composed, expected)

        # the product is a context and a placement, like any location list
        with BuildPart() as builder:
            with product:
                Box(0.1, 0.1, 0.1)
        self.assertEqual(len(builder.part.solids()), 8)
        placed = product * Box(0.1, 0.1, 0.1)
        self.assertEqual(len(placed), 8)
        self.assertIsInstance(Location((1, 0, 0)) * product, list)

        with self.assertRaises(TypeError):
            g1 * 3  # pylint: disable=pointless-statement

    def test_location_list_is_a_list(self):
        """A location list is a list of Location, with slices that are lists too"""
        grid = GridLocations(1, 1, 2, 2)
        self.assertIsInstance(grid, list)
        self.assertEqual(len(grid), 4)
        self.assertEqual(grid[0], Location((-0.5, -0.5, 0)))
        self.assertIsInstance(grid[1:], LocationList)
        self.assertEqual(grid[1:], list(grid)[1:])
        self.assertIs(grid.locations, grid)
        self.assertIs(grid.local_locations, grid)
        self.assertIsInstance(grid.copy(), LocationList)
        self.assertEqual(grid.copy(), grid)
        self.assertEqual(grid, GridLocations(1, 1, 2, 2))

    def test_location_list_editing(self):
        """Edits behave as on a list, and the edited list places as it reads"""
        grid = GridLocations(1, 1, 2, 1)
        grid.append(Location((5, 0, 0)))
        grid.extend([Location((6, 0, 0)), Location((7, 0, 0))])
        grid.insert(0, Location((8, 0, 0)))
        self.assertEqual(grid.pop(0), Location((8, 0, 0)))
        grid.remove(Location((7, 0, 0)))
        del grid[0]
        grid[0] = Location((9, 0, 0))
        grid += [Location((10, 0, 0))]
        grid.reverse()
        grid.sort(key=lambda loc: loc.position.X)
        self.assertEqual([loc.position.X for loc in grid], [5, 6, 9, 10])

        with BuildPart() as builder:
            with grid:
                Box(0.1, 0.1, 0.1)
        self.assertEqual(
            sorted(s.center().X for s in builder.part.solids()), [5, 6, 9, 10]
        )
        self.assertEqual(len(grid * Box(0.1, 0.1, 0.1)), 4)
        grid.clear()
        self.assertEqual(grid, [])

    def test_location_list_concatenation(self):
        both = GridLocations(1, 1, 2, 1) + PolarLocations(3, 3)
        self.assertIsInstance(both, LocationList)
        self.assertEqual(len(both), 5)
        prefixed = [Location((1, 1, 1))] + GridLocations(1, 1, 2, 1)
        self.assertIsInstance(prefixed, LocationList)
        self.assertEqual(prefixed[0], Location((1, 1, 1)))
        composed = GridLocations(1, 1, 2, 1)
        composed *= GridLocations(1, 1, 1, 2)
        self.assertEqual(len(composed), 4)
        with self.assertRaises(TypeError):
            3 * GridLocations(1, 1, 2, 1)  # pylint: disable=expression-not-assigned
        with self.assertRaises(TypeError):
            GridLocations(1, 1, 2, 1) + 3  # pylint: disable=expression-not-assigned

    def test_location_list_edits_not_while_active(self):
        grid = GridLocations(1, 1, 2, 1)
        with grid:
            with self.assertRaises(RuntimeError):
                grid.append(Location())
        grid.append(Location())
        self.assertEqual(len(grid), 3)

    def test_location_list_made_in_a_group_is_a_product(self):
        """Inside a context of several locations the entries are a product and
        can't be edited; a slice of them stands on its own"""
        with Locations((0, 0, 0), (10, 0, 0)):
            grid = GridLocations(1, 1, 2, 1)
        self.assertEqual(len(grid), 4)
        with self.assertRaises(ValueError):
            grid.append(Location())
        with self.assertRaises(ValueError):
            grid + [Location()]  # pylint: disable=expression-not-assigned
        head = grid[:2]
        self.assertIsInstance(head, LocationList)
        self.assertEqual(head._own_locations, list(head))
        head.append(Location())

    def test_edited_list_places_where_it_reads_from_a_function(self):
        """A list made and edited in a function under a caller's context keeps
        its own locations in step, so the inserted builder lands on the entries"""

        def row() -> BuildPart:
            locs = GridLocations(20, 0, 2, 1)
            locs.append(Location((30, 0, 0)))
            self.assertEqual(
                [loc.position.X for loc in locs._own_locations], [-10, 10, 30]
            )
            with locs:
                with BuildPart() as builder:
                    Box(1, 1, 1)
            return builder

        with BuildPart() as outer:
            with Locations((0, 0, 50)):
                row_builder = row()
                insert(row_builder)
        # the grid entries carry the caller's Z=50, the appended entry reads Z=0,
        # and each box is where its entry reads
        centers = sorted((s.center().X, s.center().Z) for s in outer.part.solids())
        self.assertEqual(centers, [(-10, 50), (10, 50), (30, 0)])

    def test_location_times_location_list(self):
        """A Location or Plane times a location list is a location list"""
        grid = GridLocations(1, 1, 2, 1)
        moved = Pos(10, 0, 0) * grid
        self.assertIsInstance(moved, LocationList)
        self.assertEqual([loc.position.X for loc in moved], [9.5, 10.5])
        self.assertEqual(moved, grid.moved(Pos(10, 0, 0)))
        on_plane = Plane.XZ * grid
        self.assertIsInstance(on_plane, LocationList)
        self.assertEqual(on_plane, [Plane.XZ * loc for loc in list(grid)])
        self.assertIs(type(Pos(10, 0, 0) * list(grid)), list)

        with BuildSketch() as sketch_builder:
            with Plane.XY * Pos(5, 0, 0) * grid:
                Circle(0.1)
        self.assertEqual(len(sketch_builder.sketch.faces()), 2)
        self.assertEqual(len(Pos(1, 0, 0) * grid * Box(1, 1, 1)), 2)

        # own locations follow the move, in step with the entries
        with Locations((0, 0, 50)):
            inner = GridLocations(1, 1, 2, 1)
        shifted = Pos(10, 0, 0) * inner
        self.assertEqual(
            [(loc.position.X, loc.position.Z) for loc in shifted._own_locations],
            [(9.5, 0), (10.5, 0)],
        )

    def test_location_list_product_in_a_context(self):
        """Lists made inside a Locations context carry that context once"""
        with Locations((10, 0, 0)):
            g1 = GridLocations(1, 1, 2, 2)
            g2 = GridLocations(4, 4, 2, 1)
            product = g1 * g2
            with g1:
                nested = GridLocations(4, 4, 2, 1).locations
        for composed, expected in zip(product, nested):
            self.assertEqual(composed, expected)
        self.assertAlmostEqual(
            sum(loc.position.X for loc in product) / len(product.locations), 10, 5
        )

    def test_polar_locations(self):
        locs = PolarLocations(1, 5, 45, 90, False).local_locations
        for i, angle in enumerate(range(45, 135, 18)):
            self.assertTupleAlmostEquals(
                locs[i].position,
                Vector(1, 0).rotate(Axis.Z, angle),
                5,
            )
            self.assertTupleAlmostEquals(locs[i].orientation, (0, 0, 0), 5)

    def test_polar_endpoint(self):
        locs = PolarLocations(
            1, count=3, start_angle=45, angular_range=45, endpoint=False
        )
        for loc, angle in zip(locs, [45, 60, 75]):
            self.assertAlmostEqual(loc.orientation.Z, angle, 5)
        locs = PolarLocations(
            1, count=3, start_angle=45, angular_range=45, endpoint=True
        )
        for loc, angle in zip(locs, [45, 67.5, 90]):
            self.assertAlmostEqual(loc.orientation.Z, angle, 5)

    def test_polar_single_point(self):
        locs = PolarLocations(
            1, count=1, start_angle=45, angular_range=45, endpoint=False
        ).locations
        self.assertEqual(len(locs), 1)
        self.assertAlmostEqual(locs[0].orientation.Z, 45, 5)

    def test_no_centering(self):
        with BuildSketch():
            with GridLocations(4, 4, 2, 2, align=(Align.MIN, Align.MIN)) as l:
                pts = [tuple(loc)[0] for loc in l.locations]
        self.assertTupleAlmostEquals(pts[0], (0, 0, 0), 5)
        self.assertTupleAlmostEquals(pts[1], (0, 4, 0), 5)
        self.assertTupleAlmostEquals(pts[2], (4, 0, 0), 5)
        self.assertTupleAlmostEquals(pts[3], (4, 4, 0), 5)
        positions = [
            l.position
            for l in GridLocations(
                1, 1, 2, 2, align=(Align.MIN, Align.MIN)
            ).local_locations
        ]
        for position in positions:
            self.assertTrue(position.X >= 0 and position.Y >= 0)
        positions = [
            l.position
            for l in GridLocations(
                1, 1, 2, 2, align=(Align.MAX, Align.MAX)
            ).local_locations
        ]
        for position in positions:
            self.assertTrue(position.X <= 0 and position.Y <= 0)

    def test_hex_no_centering(self):
        positions = [
            l.position
            for l in HexLocations(1, 2, 2, align=(Align.MIN, Align.MIN)).local_locations
        ]
        for position in positions:
            self.assertTrue(position.X >= 0 and position.Y >= 0)
        positions = [
            l.position
            for l in HexLocations(1, 2, 2, align=(Align.MAX, Align.MAX)).local_locations
        ]
        for position in positions:
            self.assertTrue(position.X <= 0 and position.Y <= 0)

    def test_hex_major_radius(self):
        hex = RegularPolygon(1, 6)
        with BuildSketch() as s:
            with HexLocations(1, 3, 3, major_radius=True) as hloc:
                insert(hex)
        self.assertAlmostEqual(s.sketch.face().area, hex.area * 9, 7)
        self.assertAlmostEqual(hloc.radius, 1, 7)
        self.assertAlmostEqual(hloc.diagonal, 2, 7)
        self.assertAlmostEqual(hloc.apothem, 3**0.5 / 2, 7)

    def test_centering(self):
        with BuildSketch():
            with GridLocations(4, 4, 2, 2, align=(Align.CENTER, Align.CENTER)) as l:
                pts = [tuple(loc)[0] for loc in l.locations]
        self.assertTupleAlmostEquals(pts[0], (-2, -2, 0), 5)
        self.assertTupleAlmostEquals(pts[1], (-2, 2, 0), 5)
        self.assertTupleAlmostEquals(pts[2], (2, -2, 0), 5)
        self.assertTupleAlmostEquals(pts[3], (2, 2, 0), 5)

    def test_nesting(self):
        with BuildSketch():
            with Locations((-2, -2), (2, 2)):
                with GridLocations(1, 1, 2, 2) as nested_grid:
                    pts = [tuple(loc)[0] for loc in nested_grid.local_locations]
        self.assertTupleAlmostEquals(pts[0], (-2.50, -2.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[1], (-2.50, -1.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[2], (-1.50, -2.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[3], (-1.50, -1.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[4], (1.50, 1.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[5], (1.50, 2.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[6], (2.50, 1.50, 0.00), 5)
        self.assertTupleAlmostEquals(pts[7], (2.50, 2.50, 0.00), 5)

    def test_polar_nesting(self):
        with BuildSketch():
            with PolarLocations(6, 3):
                with GridLocations(1, 1, 2, 2) as polar_grid:
                    pts = [tuple(loc)[0] for loc in polar_grid.local_locations]
                    ort = [tuple(loc)[1] for loc in polar_grid.local_locations]

        self.assertTupleAlmostEquals(pts[0], (5.50, -0.50, 0.00), 2)
        self.assertTupleAlmostEquals(pts[1], (5.50, 0.50, 0.00), 2)
        self.assertTupleAlmostEquals(pts[2], (6.50, -0.50, 0.00), 2)
        self.assertTupleAlmostEquals(pts[3], (6.50, 0.50, 0.00), 2)
        self.assertTupleAlmostEquals(pts[4], (-2.32, 5.01, 0.00), 2)
        self.assertTupleAlmostEquals(pts[5], (-3.18, 4.51, 0.00), 2)
        self.assertTupleAlmostEquals(pts[6], (-2.82, 5.88, 0.00), 2)
        self.assertTupleAlmostEquals(pts[7], (-3.68, 5.38, 0.00), 2)
        self.assertTupleAlmostEquals(pts[8], (-3.18, -4.51, 0.00), 2)
        self.assertTupleAlmostEquals(pts[9], (-2.32, -5.01, 0.00), 2)
        self.assertTupleAlmostEquals(pts[10], (-3.68, -5.38, 0.00), 2)
        self.assertTupleAlmostEquals(pts[11], (-2.82, -5.88, 0.00), 2)

        self.assertTupleAlmostEquals(ort[0], (-0.00, 0.00, -0.00), 2)
        self.assertTupleAlmostEquals(ort[1], (-0.00, 0.00, -0.00), 2)
        self.assertTupleAlmostEquals(ort[2], (-0.00, 0.00, -0.00), 2)
        self.assertTupleAlmostEquals(ort[3], (-0.00, 0.00, -0.00), 2)
        self.assertTupleAlmostEquals(ort[4], (-0.00, 0.00, 120.00), 2)
        self.assertTupleAlmostEquals(ort[5], (-0.00, 0.00, 120.00), 2)
        self.assertTupleAlmostEquals(ort[6], (-0.00, 0.00, 120.00), 2)
        self.assertTupleAlmostEquals(ort[7], (-0.00, 0.00, 120.00), 2)
        self.assertTupleAlmostEquals(ort[8], (-0.00, 0.00, -120.00), 2)
        self.assertTupleAlmostEquals(ort[9], (-0.00, 0.00, -120.00), 2)
        self.assertTupleAlmostEquals(ort[10], (-0.00, 0.00, -120.00), 2)
        self.assertTupleAlmostEquals(ort[11], (-0.00, 0.00, -120.00), 2)

    def test_from_face(self):
        square = Face.make_rect(1, 1, Plane.XZ)
        with BuildPart():
            loc = Locations(square).locations[0]
        self.assertTupleAlmostEquals(loc.position, Location(Plane.XZ).position, 5)
        self.assertTupleAlmostEquals(loc.orientation, Location(Plane.XZ).orientation, 5)

    def test_from_plane(self):
        with BuildPart():
            loc = Locations(Plane.XY.offset(1)).locations[0]
        self.assertTupleAlmostEquals(loc.position, (0, 0, 1), 5)

    def test_from_axis(self):
        with BuildPart():
            loc = Locations(Axis((1, 1, 1), (0, 0, 1))).locations[0]
        self.assertTupleAlmostEquals(loc.position, (1, 1, 1), 5)

    def test_multiplication(self):
        circles = GridLocations(2, 2, 2, 2) * Circle(1)
        self.assertEqual(len(circles), 4)

        with self.assertRaises(TypeError):
            GridLocations(2, 2, 2, 2) * "error"

    def test_grid_attributes(self):
        grid = GridLocations(5, 10, 3, 4)
        self.assertTupleAlmostEquals(grid.size, (10, 30, 0), 5)
        self.assertTupleAlmostEquals(grid.min, (-5, -15, 0), 5)
        self.assertTupleAlmostEquals(grid.max, (5, 15, 0), 5)

    def test_mixed_sequence_list(self):
        locs = Locations((0, 1), [(2, 3), (4, 5)], (6, 7))
        self.assertEqual(len(locs.locations), 4)
        self.assertTupleAlmostEquals(locs.locations[0].position, (0, 1, 0), 5)
        self.assertTupleAlmostEquals(locs.locations[1].position, (2, 3, 0), 5)
        self.assertTupleAlmostEquals(locs.locations[2].position, (4, 5, 0), 5)
        self.assertTupleAlmostEquals(locs.locations[3].position, (6, 7, 0), 5)

    def test_iterator_input(self):
        for points in (
            map(lambda value: (value, 0), [10, 20, 30]),
            ((value, 0) for value in [10, 20, 30]),
        ):
            locs = Locations(points)
            self.assertListEqual(
                [tuple(location.position) for location in locs.locations],
                [(10, 0, 0), (20, 0, 0), (30, 0, 0)],
            )


class TestProperties(unittest.TestCase):
    def test_vector_properties(self):
        v = Vector(1, 2, 3)
        self.assertTupleAlmostEquals((v.X, v.Y, v.Z), (1, 2, 3), 5)


class TestRotation(unittest.TestCase):
    """Test the Rotation derived class of Location"""

    def test_init(self):
        thirty_by_three = Rotation(30, 30, 30)
        box_vertices = Solid.make_box(1, 1, 1).moved(thirty_by_three).vertices()
        self.assertTupleAlmostEquals(tuple(box_vertices[0]), (0.5, -0.4330127, 0.75), 5)
        self.assertTupleAlmostEquals(tuple(box_vertices[1]), (0.0, 0.0, 0.0), 7)
        self.assertTupleAlmostEquals(
            tuple(box_vertices[2]), (0.0669872, 0.191987, 1.399519), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[3]), (-0.4330127, 0.625, 0.6495190), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[4]), (1.25, 0.2165063, 0.625), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[5]), (0.75, 0.649519, -0.125), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[6]), (0.816987, 0.841506, 1.274519), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[7]), (0.3169872, 1.2745190, 0.52451905), 5
        )

    def test_init_by_axis_angle(self):
        # Rotation with about Intrinsic XYZ with each angle 30 degrees
        rot = scipy_Rotation.from_euler("XYZ", [30, 30, 30], degrees=True)
        rot_vec = rot.as_rotvec(degrees=True)
        angle = scipy_norm(rot_vec)
        vec_normalized = tuple(rot_vec / angle)
        axis = Axis((0, 0, 0), vec_normalized)

        thirty_by_three = Rotation(axis, angle)
        box_vertices = Solid.make_box(1, 1, 1).moved(thirty_by_three).vertices()

        self.assertTupleAlmostEquals(tuple(box_vertices[0]), (0.5, -0.4330127, 0.75), 5)
        self.assertTupleAlmostEquals(tuple(box_vertices[1]), (0.0, 0.0, 0.0), 7)
        self.assertTupleAlmostEquals(
            tuple(box_vertices[2]), (0.0669872, 0.191987, 1.399519), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[3]), (-0.4330127, 0.625, 0.6495190), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[4]), (1.25, 0.2165063, 0.625), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[5]), (0.75, 0.649519, -0.125), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[6]), (0.816987, 0.841506, 1.274519), 5
        )
        self.assertTupleAlmostEquals(
            tuple(box_vertices[7]), (0.3169872, 1.2745190, 0.52451905), 5
        )

    def test_init_by_axis_angle_arguments(self):
        for rotation in (
            Rotation(Axis.Z, 30),
            Rotation(Axis.Z, angle=30),
            Rotation(axis=Axis.Z, angle=30),
        ):
            self.assertTupleAlmostEquals(rotation.orientation, (0, 0, 30), 5)

        # As with other overloaded constructors, a keyword overrides the
        # corresponding positional value.
        self.assertTupleAlmostEquals(
            Rotation(Axis.Z, 30, angle=40).orientation, (0, 0, 40), 5
        )
        self.assertTupleAlmostEquals(Rotation(Axis.Z, 0).orientation, (0, 0, 0), 7)

        invalid_rotations = (
            lambda: Rotation(Axis.Z),
            lambda: Rotation(axis=Axis.Z),
            lambda: Rotation(angle=30),
            lambda: Rotation(30, axis=Axis.Z),
            lambda: Rotation(axis="Z", angle=30),
            lambda: Rotation(axis=Axis.Z, angle="30"),
            lambda: Rotation(Axis.Z, 30, 40),
            lambda: Rotation(axis=Axis.Z, angle=30, X=10),
        )
        for invalid_rotation in invalid_rotations:
            with self.assertRaises(TypeError):
                invalid_rotation()


class TestShapeList(unittest.TestCase):
    """Test the ShapeList derived class"""

    def test_filter_by(self):
        """test the filter and sorting of Faces and Edges by axis, and
        test the filter and sorting by type"""
        # test by axis
        with BuildPart() as test:
            Box(1, 1, 1)
            for axis in [Axis.X, Axis.Y, Axis.Z]:
                with self.subTest(axis=axis):
                    faces = test.faces().filter_by(axis)
                    edges = test.edges().filter_by(axis)
                    self.assertTrue(isinstance(faces, list))
                    self.assertTrue(isinstance(faces, ShapeList))
                    self.assertEqual(len(faces), 2)
                    self.assertTrue(isinstance(edges, list))
                    self.assertTrue(isinstance(edges, ShapeList))
                    self.assertEqual(len(edges), 4)
                    if axis == Axis.X:
                        self.assertLessEqual(faces[0].center().X, faces[1].center().X)
                        self.assertLessEqual(edges[0].center().X, edges[-1].center().X)
                    elif axis == Axis.Y:
                        self.assertLessEqual(faces[0].center().Y, faces[1].center().Y)
                        self.assertLessEqual(edges[0].center().Y, edges[-1].center().Y)
                    elif axis == Axis.Z:
                        self.assertLessEqual(faces[0].center().Z, faces[1].center().Z)
                        self.assertLessEqual(edges[0].center().Z, edges[-1].center().Z)
            for plane in [Plane.XY, Plane.XZ, Plane.YX, Plane.YZ, Plane.ZX, Plane.ZY]:
                with self.subTest(plane=plane):
                    faces = test.faces().filter_by(plane)
                    edges = test.edges().filter_by(plane)
                    self.assertTrue(isinstance(faces, list))
                    self.assertTrue(isinstance(faces, ShapeList))
                    self.assertEqual(len(faces), 2)
                    self.assertTrue(isinstance(edges, list))
                    self.assertTrue(isinstance(edges, ShapeList))
                    self.assertEqual(len(edges), 8)
                    self.assertAlmostEqual(
                        abs((faces[1].center() - faces[0].center()).dot(plane.z_dir)), 1
                    )
                    axis_index = list(map(int, map(abs, plane.z_dir))).index(1)
                    self.assertTrue(
                        all(abs(list(e.center())[axis_index]) > 0.1 for e in edges)
                    )
                    if plane == Plane.XY:
                        with BuildLine():
                            line = Line((0, 0, 0), (10, 0, 0)).edge()
                            bezier2d = Bezier((0, 0, 0), (5, 3, 0), (10, 0, 0)).edge()
                            bezier3d = Bezier(
                                (0, 0, 0), (3, 3, 0), (7, 1, 3), (10, 0, 0)
                            ).edge()
                        edges = ShapeList([line, bezier2d, bezier3d]) | plane
                        self.assertIn(line, edges)
                        self.assertIn(bezier2d, edges)
                        self.assertNotIn(bezier3d, edges)

        # test filter by type
        with BuildPart() as test:
            Box(2, 2, 2)
            objects = test.faces()
            objects.extend(test.edges())
        self.assertEqual(len(objects.filter_by(GeomType.PLANE)), 6)
        self.assertEqual(len(objects.filter_by(GeomType.LINE)), 12)

    def test_filter_by_position(self):
        """test the filter and sorting of Faces and Edges by position"""
        with BuildPart() as test:
            Box(2, 2, 2)
            for axis in [Axis.X, Axis.Y, Axis.Z]:
                for inclusive in [
                    (True, True),
                    (True, False),
                    (False, True),
                    (False, False),
                ]:
                    with self.subTest(axis=axis, inclusive=inclusive):
                        faces = test.faces().filter_by_position(axis, -1, 1, inclusive)
                        edges = test.edges().filter_by_position(axis, -1, 1, inclusive)
                        self.assertTrue(isinstance(faces, list))
                        self.assertTrue(isinstance(faces, ShapeList))
                        self.assertEqual(len(faces), sum(inclusive) + 4)
                        self.assertTrue(isinstance(edges, list))
                        self.assertTrue(isinstance(edges, ShapeList))
                        self.assertEqual(len(edges), 4 * sum(inclusive) + 4)
                        if axis == Axis.X:
                            self.assertLessEqual(
                                faces[0].center().X, faces[-1].center().X
                            )
                            self.assertLessEqual(
                                edges[0].center().X, edges[-1].center().X
                            )
                        elif axis == Axis.Y:
                            self.assertLessEqual(
                                faces[0].center().Y, faces[-1].center().Y
                            )
                            self.assertLessEqual(
                                edges[0].center().Y, edges[-1].center().Y
                            )
                        elif axis == Axis.Z:
                            self.assertLessEqual(
                                faces[0].center().Z, faces[-1].center().Z
                            )
                            self.assertLessEqual(
                                edges[0].center().Z, edges[-1].center().Z
                            )

    def test_sort_by_type(self):
        """test sorting by different attributes"""
        with self.subTest(sort_by="area"):
            with BuildPart() as test:
                Wedge(1, 1, 1, 0, 0, 0.5, 0.5)
                faces = test.faces().sort_by(Face.area)
            self.assertEqual(faces[0].area, 0.25)
            self.assertEqual(faces[-1].area, 1)

        with self.subTest(sort_by="length"):
            with BuildPart() as test:
                Wedge(1, 1, 1, 0, 0, 0.5, 0.5)
                edges = test.edges().sort_by(Edge.length)
            self.assertEqual(edges[0].length, 0.5)
            self.assertAlmostEqual(edges[-1].length, 1.2247448713915892, 7)

        with self.subTest(sort_by="distance"):
            with BuildPart() as test:
                Box(1, 1, 1, align=(Align.MIN, Align.CENTER, Align.CENTER))
                faces = test.faces().sort_by(lambda f: f.center().length)
            self.assertAlmostEqual(faces[0].center().length, 0, 7)
            self.assertAlmostEqual(faces[-1].center().length, 1, 7)

        with self.subTest(sort_by="volume"):
            with BuildPart() as test:
                Box(1, 1, 1)
                with Locations((0, 0, 10)):
                    Box(2, 2, 2)
                solids = test.solids().sort_by(Solid.volume)
            self.assertAlmostEqual(solids[0].volume, 1, 7)
            self.assertAlmostEqual(solids[-1].volume, 8, 7)

        with self.subTest(sort_by="radius"):
            with BuildPart() as test:
                Cone(1, 0.5, 2)
                edges = test.edges().filter_by(GeomType.CIRCLE).sort_by(Edge.radius)
            self.assertEqual(edges[0].radius, 0.5)
            self.assertEqual(edges[-1].radius, 1)

        with self.subTest(sort_by="X"):
            with BuildPart() as test:
                Box(1, 1, 1)
                edges = test.edges() > Axis.X
            self.assertEqual(edges[0].center().X, -0.5)
            self.assertEqual(edges[-1].center().X, 0.5)

        with self.subTest(sort_by="Y"):
            with BuildPart() as test:
                Box(1, 1, 1)
                edges = test.edges() > Axis.Y
            self.assertEqual(edges[0].center().Y, -0.5)
            self.assertEqual(edges[-1].center().Y, 0.5)

        with self.subTest(sort_by="Z"):
            with BuildPart() as test:
                Box(1, 1, 1)
                edges = test.edges() > Axis.Z
            self.assertEqual(edges[0].center().Z, -0.5)
            self.assertEqual(edges[-1].center().Z, 0.5)

    def test_vertices(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.part.vertices()), 8)
        self.assertTrue(isinstance(test.part.vertices(), ShapeList))
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                Box(1, 1, 1)
                v = test.vertices("ALL")

    def test_edges(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.part.edges()), 12)
        self.assertTrue(isinstance(test.part.edges(), ShapeList))
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                Box(1, 1, 1)
                v = test.edges("ALL")

    def test_wires(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.wires()), 6)
        self.assertTrue(isinstance(test.wires(), ShapeList))
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                Box(1, 1, 1)
                v = test.wires("ALL")

    def test_wires_last(self):
        with BuildPart() as test:
            Box(1, 1, 1)
            Hole(radius=0.1)
        # Note the wire includes top, bottom and joiner edges
        self.assertEqual(len(test.wires(Select.LAST)), 1)

    def test_faces(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.part.faces()), 6)
        self.assertTrue(isinstance(test.part.faces(), ShapeList))
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                Box(1, 1, 1)
                v = test.faces("ALL")

    def test_solids(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.part.solids()), 1)
        self.assertTrue(isinstance(test.part.solids(), ShapeList))
        with self.assertRaises(ValueError):
            with BuildPart() as test:
                Box(1, 1, 1)
                v = test.solids("ALL")

    def test_compounds(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(len(test.part.compounds()), 1)
        self.assertTrue(isinstance(test.part.compounds(), ShapeList))

    def test_shapes(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(test._shapes(Compound), [])

    def test_operators(self):
        with BuildPart() as test:
            Box(1, 1, 1)
        self.assertEqual(
            (test.faces() | Axis.Z).edges() & (test.faces() | Axis.Y).edges(),
            (test.edges() | Axis.X),
        )


class TestValidateInputs(unittest.TestCase):
    def test_object_without_builder_restriction(self):
        class UnrestrictedObject:
            pass

        BaseObjectMeta._validate_builder(UnrestrictedObject, BuildPart())

    def test_wrong_builder(self):
        with self.assertRaises(RuntimeError) as rte:
            with BuildPart():
                Circle(1)
        self.assertEqual(
            "BuildPart doesn't have a Circle object or operation "
            "(Circle applies to ['BuildSketch', 'BuildSheet'])",
            str(rte.exception),
        )

    def test_wrong_builder_rejected_before_construction(self):
        class IncompatibleCircle(Circle):
            constructed = False

            def __init__(self):
                type(self).constructed = True
                super().__init__(1)

        with self.assertRaises(RuntimeError):
            with BuildPart():
                IncompatibleCircle()

        self.assertFalse(IncompatibleCircle.constructed)

    def test_no_sequence(self):
        with self.assertRaises(ValueError) as rte:
            with BuildPart() as p:
                Box(1, 1, 1)
                fillet([None, None], radius=1)
        self.assertEqual("3D fillet operation takes only Edges", str(rte.exception))

    def test_wrong_type(self):
        with self.assertRaises(RuntimeError) as rte:
            with BuildPart() as p:
                Box(1, 1, 1)
                fillet(4, radius=1)

    def test_wrong_builder_for_an_existing_object(self):
        """An object built elsewhere and then handed to the wrong builder."""
        circle = Circle(1)
        with BuildPart() as builder:
            with self.assertRaisesRegex(
                RuntimeError, "applies to \\['BuildSketch', 'BuildSheet'\\]"
            ):
                builder.validate_inputs(circle)

    def test_wrong_builder_for_an_operation(self):
        with BuildLine() as builder:
            with self.assertRaisesRegex(RuntimeError, "extrude doesn't apply to"):
                builder.validate_inputs("extrude")


class TestVectorExtensions(unittest.TestCase):
    def test_vector_localization(self):
        self.assertTupleAlmostEquals(
            (Vector(1, 1, 1) + (1, 2)),
            (2, 3, 1),
            5,
        )
        self.assertTupleAlmostEquals(
            (Vector(3, 3, 3) - (1, 2)),
            (2, 1, 3),
            5,
        )
        with self.assertRaises(ValueError):
            Vector(1, 2, 3) + "four"
        with self.assertRaises(ValueError):
            Vector(1, 2, 3) - "four"

    def test_relative_addition_with_non_zero_origin(self):
        pln = Plane.XZ
        pln.origin = (0, 0, -35)

        with BuildLine(pln) as line_builder:
            n3 = Line((-50, -40), (0, 0))
            n4 = Line(n3 @ 1, n3 @ 1 + (0, 10))
            self.assertTupleAlmostEquals((n4 @ 1), (0, 10, 0), 5)
        self.assertIn(
            Vector(0, 0, -25),
            [Vector(vertex) for vertex in line_builder.line.vertices()],
        )


class TestPlacementStorage(unittest.TestCase):
    def test_store_placements(self):
        with BuildPart(Face.make_rect(5, 5, Plane.XZ)) as p1:
            Box(1, 1, 1)
            with BuildSketch(*p1.faces()) as s1:
                with BuildLine(Location()) as l1:
                    CenterArc((0, 0), 0.2, 0, 360)
                    self.assertEqual(l1.placements, (Location(),))
                make_face()
                self.assertEqual(len(s1.placements), 6)
            extrude(amount=0.1)
        self.assertEqual(p1.placements, (Plane.XZ.location,))


class TestPublicationTarget(unittest.TestCase):
    def test_unsupported_target(self):
        """A builder that isn't a part, sketch or line builder can't be
        published into."""

        class _TestBuilder(Builder):
            _tag = "TestBuilder"

            @property
            def _obj(self):
                return None

            @property
            def _obj_name(self):
                return "test"

            def __init__(self, mode: Mode = Mode.ADD):
                # Builder.__init__ walks two frames back to find its caller, so
                # a subclass must supply the intermediate __init__.
                super().__init__(mode=mode)

            def _add_to_context(self, *args, **kwargs):
                pass

            def _add_to_pending(self, *args, **kwargs):
                pass

        with self.assertRaisesRegex(RuntimeError, "Unsupported publication target"):
            with _TestBuilder():
                with BuildPart():
                    Box(1, 1, 1)

    def test_unpublished_builder_keeps_its_own_frame(self):
        """A builder entered in a function is not published to the enclosing
        builder, and the enclosing builder's location context does not reach
        it; the location lists entered in the function do."""

        def helper() -> BuildPart:
            with GridLocations(10, 0, 2, 1):
                with BuildPart() as builder:
                    Box(1, 1, 1)
            return builder

        with BuildPart() as outer:
            with Locations((0, 0, 50)):
                helper_builder = helper()
                with BuildPart() as same_frame:
                    Box(1, 1, 1)
        self.assertEqual(
            sorted(round(s.center().X) for s in helper_builder.part.solids()),
            [-5, 5],
        )
        self.assertEqual(
            {round(s.center().Z) for s in helper_builder.part.solids()}, {0}
        )
        self.assertEqual(round(same_frame.part.center().Z), 50)
        self.assertEqual(round(outer.part.center().Z), 50)

        # Without an enclosing builder nothing was withheld; the context applies
        with Locations((0, 0, 7)):
            standalone = helper()
        self.assertEqual({round(s.center().Z) for s in standalone.part.solids()}, {7})


class TestContextAwareSelectors(unittest.TestCase):
    def test_context_aware_selectors(self):
        with BuildPart() as p:
            Box(1, 1, 1)
            self.assertEqual(solids(), p.solids())
            self.assertEqual(faces(), p.faces())
            self.assertEqual(wires(), p.wires())
            self.assertEqual(edges(), p.edges())
            self.assertEqual(vertices(), p.vertices())
        with BuildSketch() as p:
            Rectangle(1, 1)
            self.assertEqual(faces(), p.faces())
            self.assertEqual(wires(), p.wires())
            self.assertEqual(edges(), p.edges())
            self.assertEqual(vertices(), p.vertices())
        with BuildLine() as p:
            Line((0, 0), (1, 0))
            self.assertEqual(edges(), p.edges())
            self.assertEqual(vertices(), p.vertices())
        with BuildSketch() as p:
            with GridLocations(2, 0, 2, 1):
                Circle(0.5)
                self.assertEqual(wires(), p.wires())

    def test_selectors_require_a_builder_context(self):
        for selector in (solids, faces, wires, edges, vertices):
            with self.subTest(selector=selector.__name__):
                with self.assertRaisesRegex(RuntimeError, "requires a Builder cont"):
                    selector()


if __name__ == "__main__":
    unittest.main()
