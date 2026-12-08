"""
Sweeping documentation examples

name: sweeping.py
by:   Gumyr
date: December 6th 2026

desc:
    Every code example of the "Sweeping a section along a path" how-to guide
    lives here, between pairs of ``# [name]`` markers that the page includes
    with ``literalinclude``, and this script also renders the SVG images the
    page embeds. Each example is written in builder and in algebra mode and
    the two are checked against each other, as are the claims the page makes.
    Run it from its own directory; the images are written to
    ``assets/sweeping``.

license:

    Copyright 2026 Gumyr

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

# pylint: disable=redefined-outer-name, wildcard-import, unused-wildcard-import

import warnings
from math import atan2, degrees, hypot, pi
from pathlib import Path

from build123d import *
from build123d.geometry import VectorLike
from build123d.topology import Shape

OUTPUT = Path("assets/sweeping")
OUTPUT.mkdir(parents=True, exist_ok=True)

VIEW = (0.4, -1, 0.5)

# ---------------------------------------------------------------------------
# Rendering helpers: parallel projections written as SVG line drawings with
# hidden lines dotted and chosen shapes picked out in a second colour,
# laid out as one or more labelled panels.
# ---------------------------------------------------------------------------

# a panel: visible edges, hidden edges, highlighted edges and a label, all
# drawn in the plane of the page
Panel = tuple[list[Edge], list[Edge], list[Edge], str | None]


def seen(
    scene: Shape,
    view: VectorLike,
    highlight: Shape | None = None,
    label: str | None = None,
    hidden: bool = True,
) -> Panel:
    """The scene seen from far away along view, hidden lines dotted, with the
    highlighted shape's edges picked out."""
    view = Vector(view).normalized()
    up = (0, 1, 0) if abs(view.Z) > 0.99 else (0, 0, 1)
    look_at = scene.center()
    visible, concealed = scene.drawing_view(look_at + view * 1000, up, look_at=look_at)
    picked: list[Edge] = []
    if highlight is not None:
        picked = list(
            highlight.drawing_view(look_at + view * 1000, up, look_at=look_at).visible
        )
    return list(visible), list(concealed) if hidden else [], picked, label


def flat(shape: Shape, label: str | None = None) -> Panel:
    """A planar result drawn as it lies on the page."""
    return list(shape.edges()), [], [], label


def write_layout(panels: list[Panel], name: str, gap_fraction: float = 0.15) -> None:
    """Lay the panels out side by side, label them, and write the SVG."""
    extents = [
        Compound(children=visible + concealed + picked).bounding_box()
        for visible, concealed, picked, _ in panels
    ]
    gap = gap_fraction * max(bb.size.X for bb in extents)
    font_size = 0.06 * max(max(bb.size.X, bb.size.Y) for bb in extents)

    layers: dict[str, list[Shape]] = {
        "Visible": [],
        "Hidden": [],
        "Result": [],
        "Text": [],
    }
    cursor = 0.0
    bottom = min(bb.min.Y for bb in extents)
    for (visible, concealed, picked, label), bb in zip(panels, extents):
        shift = Pos(cursor - bb.min.X, 0, 0)
        layers["Visible"] += [shift * edge for edge in visible]
        layers["Hidden"] += [shift * edge for edge in concealed]
        layers["Result"] += [shift * edge for edge in picked]
        if label:
            centre = cursor + bb.size.X / 2
            layers["Text"].append(
                Pos(centre, bottom - 1.5 * font_size) * Text(label, font_size)
            )
        cursor += bb.size.X + gap

    scene = Compound(children=[s for shapes in layers.values() for s in shapes])
    scale = 100 / max(scene.bounding_box().size.X, scene.bounding_box().size.Y)
    svg = ExportSVG(scale=scale, margin=5)
    svg.add_layer("Visible")
    svg.add_layer("Hidden", line_color=0x636363, line_type=LineType.ISO_DOT)
    svg.add_layer("Result", line_color=0x1E4FA3, line_weight=0.7)
    svg.add_layer("Text", fill_color="black", line_color=None)
    for layer, shapes in layers.items():
        if shapes:
            svg.add_shape(drawing_order(shapes), layer)
    svg.write(OUTPUT / f"{name}.svg")


def drawing_order(shapes: list[Shape]) -> list[Shape]:
    """Shapes sorted by where they lie, so the SVG comes out the same every
    run: a boolean hands its edges back in an order that depends on memory
    addresses, which would otherwise churn the committed images."""

    def key(shape: Shape) -> tuple:
        if isinstance(shape, Edge):
            ends = sorted(
                (round(shape.position_at(t).X, 4), round(shape.position_at(t).Y, 4))
                for t in (0.0, 1.0)
            )
            middle = shape.position_at(0.5)
            return (*ends, round(middle.X, 4), round(middle.Y, 4))
        centre = shape.center()
        return (round(centre.X, 4), round(centre.Y, 4), round(shape.area, 6))

    pieces = [
        piece
        for shape in shapes
        for piece in (shape.faces() if isinstance(shape, Compound) else [shape])
    ]
    return sorted(pieces, key=key)


def same(first: Shape, second: Shape) -> bool:
    """Do the builder and algebra versions of an example make the same shape?"""
    box_1, box_2 = first.bounding_box(), second.bounding_box()
    return (
        abs(first.volume - second.volume) < 1e-6
        and abs(first.area - second.area) < 1e-6
        and (box_1.min - box_2.min).length < 1e-6
        and (box_1.max - box_2.max).length < 1e-6
    )


# ---------------------------------------------------------------------------
# following the path: the default
# ---------------------------------------------------------------------------

# [follow]
with BuildPart() as rail:
    with BuildLine() as path:
        Spline((0, 0), (25, 6), (50, 0), (75, 6), tangents=((1, 0), (1, 0)))
    with BuildSketch(path.line ^ 0) as section:
        Rectangle(3, 4)
        with Locations((0, 0.75)):
            Rectangle(1.5, 2.5, mode=Mode.SUBTRACT)
    sweep()
# [follow]

builder_result = rail.part

# [follow_algebra]
path = Spline((0, 0), (25, 6), (50, 0), (75, 6), tangents=((1, 0), (1, 0)))
section = (path ^ 0) * (Rectangle(3, 4) - Pos(0, 0.75) * Rectangle(1.5, 2.5))
rail = sweep(section, path)
# [follow_algebra]

assert same(builder_result, rail) and rail.is_valid
# the section keeps its size and stays square to the path
assert abs(rail.volume - section.area * path.length) < 0.1
# and the channel opens upwards at both ends: the middle of each end lies
# below the path
ends = rail.faces().filter_by(GeomType.PLANE).sort_by(Axis.X)
assert ends[0].center().Z < -0.3 and ends[-1].center().Z < -0.3
# a section drawn beside the path is carried beside it
beside = sweep((path ^ 0) * Pos(5, 0) * Circle(1), path)
far_end = beside.faces().filter_by(GeomType.PLANE).sort_by(Axis.X)[-1]
assert (far_end.center() - Vector(75, 11, 0)).length < 1e-3
# a section with a hole in it sweeps to a hollow part
tube = sweep((path ^ 0) * (Circle(2) - Circle(1.5)), path)
assert abs(tube.volume - pi * (2**2 - 1.5**2) * path.length) < 0.1
write_layout([seen(rail, (0.5, -1, 0.6), hidden=False)], "follow")

# the same sweep with SweepFrame.FRENET turns the channel over where the path
# bends back the other way
flipped = sweep(section, path, frame=SweepFrame.FRENET)
flipped_end = flipped.faces().filter_by(GeomType.PLANE).sort_by(Axis.X)[-1]
assert flipped_end.center().Z > 0.3
write_layout(
    [
        seen(rail, (0.5, -1, 0.6), label="SweepFrame.CORRECTED", hidden=False),
        seen(flipped, (0.5, -1, 0.6), label="SweepFrame.FRENET", hidden=False),
    ],
    "frenet_flip",
)

# ---------------------------------------------------------------------------
# a path that keeps curving one way: SweepFrame.FRENET
# ---------------------------------------------------------------------------

# [helix]
with BuildPart() as flight:
    with BuildLine() as path:
        Helix(pitch=10, height=25, radius=10)
    with BuildSketch(path.line ^ 0) as section:
        Rectangle(6, 1)
    sweep(frame=SweepFrame.FRENET)
# [helix]

builder_result = flight.part

# [helix_algebra]
path = Helix(pitch=10, height=25, radius=10)
section = (path ^ 0) * Rectangle(6, 1)
flight = sweep(section, path, frame=SweepFrame.FRENET)
# [helix_algebra]

assert same(builder_result, flight) and flight.is_valid


def roll(swept: Shape) -> float:
    """How far, in degrees, the far end of a swept strip has rolled out of
    level: the angle of its long edges to the horizontal."""
    far_end = swept.faces().filter_by(GeomType.PLANE).sort_by(Axis.Z)[-1]
    long_edge = far_end.edges().sort_by(Edge.length)[-1]
    across = (long_edge @ 1) - (long_edge @ 0)
    return degrees(atan2(abs(across.Z), hypot(across.X, across.Y)))


rolled = sweep(section, path)
# the Frenet frame keeps the strip level all the way up, the default lets it
# roll over
assert roll(flight) < 0.01
assert roll(rolled) > 30
# level, so it stays between the radii it started at
assert abs(flight.bounding_box().size.X - 2 * 13) < 1e-3
write_layout(
    [
        seen(rolled, (0.3, -1, 0.5), label="SweepFrame.CORRECTED", hidden=False),
        seen(flight, (0.3, -1, 0.5), label="SweepFrame.FRENET", hidden=False),
    ],
    "helix",
)

# ---------------------------------------------------------------------------
# keeping the section upright: binormal
# ---------------------------------------------------------------------------

# [upright]
with BuildPart() as wall:
    with BuildLine() as path:
        Spline((0, 0, 0), (30, 10, 10), (40, 40, 20), tangents=((1, 0, 0), (0, 1, 0)))
    with BuildSketch(Plane.YZ) as section:
        Rectangle(1.5, 10, align=(Align.CENTER, Align.MIN))
    sweep(binormal=(0, 0, 1))
# [upright]

builder_result = wall.part

# [upright_algebra]
path = Spline((0, 0, 0), (30, 10, 10), (40, 40, 20), tangents=((1, 0, 0), (0, 1, 0)))
section = Plane.YZ * Rectangle(1.5, 10, align=(Align.CENTER, Align.MIN))
wall = sweep(section, path, binormal=(0, 0, 1))
# [upright_algebra]

assert same(builder_result, wall) and wall.is_valid


def upright_faces(swept: Shape) -> list[Face]:
    """The faces of a shape that stand vertical everywhere."""
    return [
        face
        for face in swept.faces()
        if all(
            abs(face.normal_at(face.position_at(u, v)).Z) < 1e-6
            for u in (0.1, 0.5, 0.9)
            for v in (0.1, 0.5, 0.9)
        )
    ]


leaning = sweep(section, path)
# both sides and both ends of the wall are vertical; left to follow the path
# only its ends are, where the path is level
assert len(upright_faces(wall)) == 4
assert len(upright_faces(leaning)) == 2
write_layout(
    [
        seen(leaning, (1, -0.6, 0.3), label="default", hidden=False),
        seen(wall, (1, -0.6, 0.3), label="binormal=(0, 0, 1)", hidden=False),
    ],
    "upright",
)

# ---------------------------------------------------------------------------
# keeping the section flat against a surface: support
# ---------------------------------------------------------------------------

# [support]
with BuildPart() as scoop:
    Cylinder(20, 30)
    split(bisect_by=Plane.XY.rotated((0, 25, 0)).offset(3), keep=Keep.BOTTOM)
    side = scoop.faces().filter_by(GeomType.CYLINDER)[0]
    rim = side.edges().filter_by(GeomType.ELLIPSE)[0]
    across = Plane(rim @ 0, x_dir=side.normal_at(rim @ 0), z_dir=rim % 0)
    with BuildSketch(across) as section:
        Rectangle(4, 2, align=(Align.MIN, Align.MAX))
    sweep(path=rim, support=side)
# [support]

builder_result = scoop.part

# [support_algebra]
scoop = split(
    Cylinder(20, 30),
    bisect_by=Plane.XY.rotated((0, 25, 0)).offset(3),
    keep=Keep.BOTTOM,
)
side = scoop.faces().filter_by(GeomType.CYLINDER)[0]
rim = side.edges().filter_by(GeomType.ELLIPSE)[0]
across = Plane(rim @ 0, x_dir=side.normal_at(rim @ 0), z_dir=rim % 0)
section = across * Rectangle(4, 2, align=(Align.MIN, Align.MAX))
lip = sweep(section, rim, support=side)
scoop += lip
# [support_algebra]

assert same(builder_result, scoop) and scoop.is_valid


def reach(swept: Shape) -> tuple[float, float]:
    """The least and the greatest distance from the Z axis of the faces of a
    shape."""
    distances = [
        hypot(point.X, point.Y)
        for face in swept.faces()
        for u in (0.05, 0.25, 0.45, 0.65, 0.85)
        for v in (0, 0.5, 1)
        for point in [face.position_at(u, v)]
    ]
    return min(distances), max(distances)


# the lip lies against the side all the way round and stands 4 proud of it
nearest, farthest = reach(lip)
assert abs(nearest - 20) < 1e-4 and abs(farthest - 24) < 1e-4
# and hangs below the rim all the way round
assert abs(lip.bounding_box().max.Z - rim.bounding_box().max.Z) < 1e-4
# left to follow the path it swings about the rim, and on the high side
# stands above the cut
swinging = sweep(section, rim)
assert swinging.bounding_box().max.Z > rim.bounding_box().max.Z + 2
# the path has to be an edge of the support: a copy of it is not
try:
    sweep(section, Pos(0, 0, 0) * rim, support=side)
    raise AssertionError("a path that is not an edge of the support is refused")
except ValueError:
    pass
# the same holds on a surface that leans: a lip round the cut rim of a cone
# lies against the cone
funnel = split(
    Cone(20, 12, 30),
    bisect_by=Plane.XY.rotated((0, 25, 0)).offset(3),
    keep=Keep.BOTTOM,
)
slope = funnel.faces().filter_by(GeomType.CONE)[0]
cut_rim = slope.edges().sort_by(Edge.length)[-1]
standing = Plane(cut_rim @ 0, x_dir=slope.normal_at(cut_rim @ 0), z_dir=cut_rim % 0)
cone_lip = sweep(
    standing * Rectangle(4, 2, align=(Align.MIN, Align.MAX)), cut_rim, support=slope
)
assert cone_lip.is_valid and not cone_lip & Cone(20, 12, 30)
bare = scoop - lip
write_layout(
    [
        seen(bare + swinging, (0, -1, 0.15), label="default", hidden=False),
        seen(scoop, (0, -1, 0.15), label="support=side", hidden=False),
    ],
    "support",
)

# ---------------------------------------------------------------------------
# carrying the section without turning it: SweepFrame.FIXED
# ---------------------------------------------------------------------------

# [fixed]
with BuildPart() as bar:
    with BuildLine() as path:
        l1 = Line((0, 0), (20, 0))
        l2 = Spline(l1 @ 1, (36, 16), tangents=((1, 0), (1, 0)))
        l3 = Line(l2 @ 1, (56, 16))
    with BuildSketch(Plane.YZ) as section:
        Rectangle(6, 3)
    sweep(frame=SweepFrame.FIXED)
# [fixed]

builder_result = bar.part

# [fixed_algebra]
l1 = Line((0, 0), (20, 0))
l2 = Spline(l1 @ 1, (36, 16), tangents=((1, 0), (1, 0)))
l3 = Line(l2 @ 1, (56, 16))
path = l1 + l2 + l3
section = Plane.YZ * Rectangle(6, 3)
bar = sweep(section, path, frame=SweepFrame.FIXED)
# [fixed_algebra]

assert same(builder_result, bar) and bar.is_valid
# every slice across the bar is the section, so its volume is that of a
# straight bar 56 long
assert abs(bar.volume - 6 * 3 * 56) < 1e-3
for x in (10, 24, 28, 32, 46):
    assert abs((bar & Plane.YZ.offset(x) * Rectangle(50, 50)).area - 18) < 1e-3
turning = sweep(section, path)
assert turning.volume > bar.volume + 30
# normal names the direction the sections face, and turns a 2D section to
# face it first
assert same(sweep(section, path, normal=(1, 0, 0)), bar)
tilted = Plane.YZ.rotated((0, 20, 0)) * Rectangle(6, 3)
assert same(sweep(tilted, path, normal=(1, 0, 0)), bar)
assert not same(sweep(tilted, path, frame=SweepFrame.FIXED), bar)
# a curve is carried as it was drawn whichever of the two is used
arch = Plane.YZ * CenterArc((0, 0), 3, 0, 180)
carried = sweep(arch, path, frame=SweepFrame.FIXED)
assert same(sweep(arch, path, normal=(1, 0, 0)), carried)
assert same(sweep(arch, path, normal=(1, 1, 0)), carried)
write_layout(
    [
        seen(turning, (0, 0, 1), label="default"),
        seen(bar, (0, 0, 1), label="SweepFrame.FIXED"),
    ],
    "fixed",
)

# ---------------------------------------------------------------------------
# turning the section towards a second curve: guide
# ---------------------------------------------------------------------------

# The path and the guide are Bezier curves because, on OCCT 8.0, a guided sweep
# along a Line or a Spline is distorted or fails (OCCT issue 1681). The page
# warns of this; tests/test_occt_defects.py tracks the defect, and the warning
# can go when its guided sweep test passes.

# [guide]
lean = Bezier((0, 0, 5), (20, 26, 5), (40, 26, 5), (60, 0, 5))

with BuildPart() as track:
    with BuildLine() as path:
        Bezier((0, 0, 0), (20, 30, 0), (40, 30, 0), (60, 0, 0))
    with BuildSketch(path.line ^ 0) as section:
        Rectangle(8, 1)
    sweep(guide=lean)
# [guide]

builder_result = track.part

# [guide_algebra]
path = Bezier((0, 0, 0), (20, 30, 0), (40, 30, 0), (60, 0, 0))
lean = Bezier((0, 0, 5), (20, 26, 5), (40, 26, 5), (60, 0, 5))
section = (path ^ 0) * Rectangle(8, 1)
track = sweep(section, path, guide=lean)
# [guide_algebra]

assert same(builder_result, track) and track.is_valid
assert abs(track.volume - section.area * path.length) < 0.01 * track.volume
# half way round the guide is 3 inside the path and 5 above it, and the deck
# leans in by that much, its outer edge raised
slice_ = track & Plane.YZ.offset(30) * Rectangle(100, 100)
deck_edge = slice_.edges().sort_by(Edge.length)[-1]
low, high = sorted((deck_edge @ 0, deck_edge @ 1), key=lambda point: point.Z)
assert high.Y > low.Y
assert abs(degrees(atan2(high.Z - low.Z, high.Y - low.Y)) - degrees(atan2(3, 5))) < 0.5
write_layout([seen(track, (0.25, -1, 0.45), Compound([lean]))], "guide")

# ---------------------------------------------------------------------------
# a path with corners: transition
# ---------------------------------------------------------------------------

# [corners]
with BuildPart() as frame:
    with BuildLine() as path:
        Polyline((0, 0), (30, 0), (30, 20), (0, 20), close=True)
    with BuildSketch(Plane.YZ) as section:
        Rectangle(4, 2)
        with Locations((1.5, -0.5)):
            Rectangle(1, 1, mode=Mode.SUBTRACT)
    sweep(transition=Transition.RIGHT)
# [corners]

builder_result = frame.part

# [corners_algebra]
path = Polyline((0, 0), (30, 0), (30, 20), (0, 20), close=True)
section = Plane.YZ * (Rectangle(4, 2) - Pos(1.5, -0.5) * Rectangle(1, 1))
frame = sweep(section, path, transition=Transition.RIGHT)
# [corners_algebra]

assert same(builder_result, frame) and frame.is_valid
# four mitred lengths: the section's area times the distance its centre
# travels, which the rebate moves 1.5 / 7 outside the path
assert abs(frame.volume - 7 * (100 + 8 * 1.5 / 7)) < 1e-3
rounded = sweep(section, path, transition=Transition.ROUND)
assert rounded.is_valid and rounded.volume < frame.volume
# the default cannot turn a sharp corner, and says so
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    broken = sweep(section, path)
assert not broken.is_valid
assert any("sharp corner" in str(warning.message) for warning in caught)
write_layout(
    [
        seen(frame, (0.3, -1, 0.9), label="Transition.RIGHT", hidden=False),
        seen(rounded, (0.3, -1, 0.9), label="Transition.ROUND", hidden=False),
    ],
    "corners",
)

# ---------------------------------------------------------------------------
# changing the section along the way: multisection
# ---------------------------------------------------------------------------

# [multi]
with BuildPart() as duct:
    with BuildLine() as path:
        Spline((0, 0, 0), (30, 0, 20), tangents=((0, 0, 1), (1, 0, 0)))
    with BuildSketch(path.line ^ 0) as inlet:
        Rectangle(10, 10)
    with BuildSketch(path.line ^ 1) as outlet:
        Circle(3)
    sweep(multisection=True)
# [multi]

builder_result = duct.part

# [multi_algebra]
path = Spline((0, 0, 0), (30, 0, 20), tangents=((0, 0, 1), (1, 0, 0)))
inlet = (path ^ 0) * Rectangle(10, 10)
outlet = (path ^ 1) * Circle(3)
duct = sweep([inlet, outlet], path, multisection=True)
# [multi_algebra]

assert same(builder_result, duct) and duct.is_valid
# it starts as the square and ends as the circle
assert abs(duct.faces().sort_by(Axis.Z)[0].area - 100) < 1e-6
assert abs(duct.faces().sort_by(Axis.X)[-1].area - pi * 3**2) < 1e-6
# a section part way along is passed through as well
waist = (path ^ 0.5) * RectangleRounded(8, 5, 2)
assert sweep([inlet, waist, outlet], path, multisection=True).volume < duct.volume
write_layout([seen(duct, (0.3, -1, 0.4))], "multi")

# ---------------------------------------------------------------------------
# sweeping a curve into a surface
# ---------------------------------------------------------------------------

# [surface]
with BuildPart() as chute:
    with BuildLine() as path:
        Spline((0, 0, 20), (40, 0, 0), tangents=((1, 0, 0), (1, 0, 0)))
    with BuildLine(path.line ^ 0) as profile:
        CenterArc((0, 0), 5, -90, 180)
    sweep(profile.line, path.line)
    thicken(amount=1)
# [surface]

builder_result = chute.part

# [surface_algebra]
path = Spline((0, 0, 20), (40, 0, 0), tangents=((1, 0, 0), (1, 0, 0)))
profile = (path ^ 0) * CenterArc((0, 0), 5, -90, 180)
trough = sweep(profile, path)
chute = thicken(trough, amount=1)
# [surface_algebra]

assert same(builder_result, chute) and chute.is_valid
# a curve sweeps out faces, handed back in a sketch
assert isinstance(trough, Sketch) and len(trough.faces()) == 1
assert abs(trough.area - pi * 5 * path.length) < 0.1
# the trough hangs below the path, its edges level with it, and so opens
# upwards
assert abs(trough.bounding_box().max.Z - 20) < 1e-3
assert abs(trough.bounding_box().min.Z + 5) < 1e-3
write_layout([seen(chute, (0.5, -1, 0.6), hidden=False)], "surface")

# ---------------------------------------------------------------------------
# how closely the surface follows the sweep: tolerance
# ---------------------------------------------------------------------------

# [tolerance]
path = Helix(pitch=10, height=25, radius=10)
section = (path ^ 0) * Rectangle(6, 1)
rough = sweep(section, path, frame=SweepFrame.FRENET, tolerance=0.01)
# [tolerance]

assert rough.is_valid
assert abs(rough.volume - flight.volume) < 0.001 * flight.volume

# ---------------------------------------------------------------------------
# what cannot be swept
# ---------------------------------------------------------------------------

path = Spline((0, 0), (25, 6), (50, 0), (75, 6), tangents=((1, 0), (1, 0)))
section = (path ^ 0) * Rectangle(3, 4)

# only one of normal, binormal, support and guide
try:
    sweep(section, path, binormal=(0, 0, 1), normal=(1, 0, 0))
    raise AssertionError("two ways of orienting the section should be refused")
except ValueError:
    pass
# and none of binormal, support and guide with a frame
try:
    sweep(section, path, binormal=(0, 0, 1), frame=SweepFrame.FRENET)
    raise AssertionError("binormal with a frame should be refused")
except ValueError:
    pass
# a curve is a guide, not a binormal
try:
    sweep(section, path, binormal=Pos(0, 0, 5) * path)
    raise AssertionError("a curve given as binormal should be refused")
except TypeError:
    pass
# a section too wide for the bends of the path
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    crushed = sweep((path ^ 0) * Rectangle(40, 4), path)
assert not crushed.is_valid and caught
# a binormal along the path leaves nothing to stand the section up against
climb = Spline((0, 0, 0), (10, 0, 10), (10, 0, 20), tangents=((1, 0, 0), (0, 0, 1)))
pinched = sweep((climb ^ 0) * Rectangle(2, 2), climb, binormal=(0, 0, 1))
assert pinched.volume < 0.9 * 4 * climb.length
# and a fixed section thins to nothing where the path runs in its plane
turn = RadiusArc((0, 0), (20, 20), -20)
thinning = sweep(Plane.YZ * Rectangle(4, 2), turn, frame=SweepFrame.FIXED)
assert thinning.volume < 0.7 * 8 * turn.length
