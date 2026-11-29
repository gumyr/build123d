"""
Sheet Metal Operations

name: operations_sheet.py
by:   Gumyr
date: July 21st 2026

desc:
    Surface-native sheet metal operations.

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

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import combinations
from math import asin, atan, cos, degrees, radians, sin, sqrt, tan
from statistics import median
from typing import Callable, Literal, overload

from scipy.optimize import brentq
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.Geom import Geom_CylindricalSurface
from OCP.gp import gp_Ax3

from build123d.build_common import flatten_sequence, validate_inputs
from build123d.build_enums import (
    Align,
    BendPosition,
    ReliefType,
    GeomType,
    HemType,
    Keep,
    LengthFrom,
    LengthMode,
    Mode,
)
from build123d.build_sheet import BuildSheet
from build123d.geometry import Matrix, TOLERANCE, Axis, Location, Plane, Vector
from build123d.sheet_utils import (
    MIN_BEND_RADIUS,
    FaceMap,
    SheetMetalParameters,
    UnfoldedFace,
    UnfoldOutput,
    is_positive_bend,
    bend_allowance,
    neutral_radius,
    reference_radius,
)
from build123d.topology.shape_core import _faces_of
from build123d.topology.utils import _topods_material_side
from build123d.topology import (
    Compound,
    Edge,
    Face,
    Shape,
    ShapeList,
    Shell,
    Sketch,
    Solid,
    UVFrame,
    Vertex,
    Wire,
    topo_explore_connected_faces,
)
from build123d.topology.shape_core import find_same_topods
from build123d.topology.history import ShapeHistory


def _orient_face(face: Face, desired_normal: Vector) -> Face:
    """Orient a face so its normal agrees with the sheet inside direction."""
    return (
        -face
        if face.normal_at(face.center()).dot(desired_normal.normalized()) < 0
        else face
    )


def _neighbours(edge: Edge, shell: Shell, kind: GeomType | None = None) -> list[Face]:
    """The faces of a shell that share an edge, optionally of one geometry type."""
    faces = [
        Face(raw)
        for raw in topo_explore_connected_faces(edge, shell)
        if raw is not None
    ]
    return faces if kind is None else [face for face in faces if face.geom_type == kind]


def _bend_radius(parameters: SheetMetalParameters, radius: float | None) -> float:
    """The inside bend radius an operation was given, or the sheet's default."""
    if radius is None:
        return parameters.resolved_bend_radius
    if radius < 0:
        raise ValueError("radius can't be negative")
    return radius


def _check_bend_angle(angle: float) -> None:
    """A fold's signed angle: non-zero and no more than three quarters of a turn."""
    if angle == 0 or abs(angle) > 270:
        raise ValueError("angle must be in [-270, 270] degrees and non-zero")


def _check_position(position: BendPosition) -> None:
    """Refuse anything but a BendPosition, by type rather than by value."""
    if not isinstance(position, BendPosition):
        raise TypeError("position must be a BendPosition")


def _publish(context: BuildSheet | None, sheet: Shell) -> Shell:
    """Hand a rebuilt sheet to the builder, or return it in Algebra mode."""
    if context is not None:
        context._add_to_context(sheet, mode=Mode.REPLACE)
        return context.sheet_local
    return sheet


def _support_face(edge: Edge, target: Shell) -> Face:
    """Return the single sheet face adjacent to a free boundary edge."""
    if edge.geom_type != GeomType.LINE:
        raise ValueError("flange/hem edges must be linear")
    adjacent = _neighbours(edge, target)
    if len(adjacent) != 1:
        raise ValueError(
            "Selected edge must be a free sheet boundary with exactly one "
            f"adjacent face, found {len(adjacent)}"
        )
    return adjacent[0]


def _outward_direction(edge: Edge, support: Face) -> tuple[Vector, Vector]:
    """The in-plane direction out of a face across one of its edges, and the
    face's normal there."""
    outward = -_topods_material_side(support.wrapped, edge.wrapped)
    return outward, support.normal_at(edge.position_at(0.5))


def _current_sheet(context: BuildSheet, shapes: list, what: str) -> Shell:
    """The builder's sheet, after checking the selection is part of it.

    Every operation resews the shell, so a selection made before an earlier
    operation names shapes the sheet no longer contains. Left alone that fails
    one operation later as a geometry problem - an edge with no adjacent face -
    so it is caught here and called what it is.
    """
    sheet = context.sheet_local
    for shape in shapes:
        if isinstance(shape, Vertex):
            # a vertex names a place, and a face rebuilt around a cut keeps
            # its other corners where they were though none is the same vertex
            found = any(
                (Vector(candidate) - Vector(shape)).length <= TOLERANCE
                for candidate in sheet.vertices()
            )
        else:
            candidates = sheet.edges() if isinstance(shape, Edge) else sheet.faces()
            found = (
                find_same_topods(shape.wrapped, (c.wrapped for c in candidates))
                is not None
            )
        if not found:
            raise ValueError(
                f"{what} are not part of the current sheet. Every operation "
                "resews the shell, so a selection made before an earlier operation "
                "is stale - select again from the sheet as it is now"
            )
    return sheet


def _target_shell(context: BuildSheet | None, edges: list[Edge]) -> Shell:
    """The sheet some edges belong to, in Builder or Algebra mode.

    In Algebra mode an edge selected through a sheet's faces names that sheet
    on its route; otherwise the edges come straight off a Shell, a Face or a
    Sketch, which is the blank.
    """
    if context is not None:
        return _current_sheet(context, edges, "the selected edges")
    for step in edges[0].topo_path:
        if isinstance(step, Shell):
            return step
    parent: Shape | None = edges[0].topo_parent
    if isinstance(parent, Shell):
        return parent
    if isinstance(parent, Face):
        return Shell(parent)
    if isinstance(parent, Sketch):
        return Shell._make_sheet(parent.faces())
    raise ValueError("edges must belong to a sheet Face, Sketch, or Shell")


def _resolve_sheet_parameters(
    context: BuildSheet | None,
    supplied: SheetMetalParameters | None,
) -> SheetMetalParameters:
    """Resolve sheet parameters from Builder or Algebra mode."""
    if context is not None:
        if supplied is not None:
            raise ValueError(
                "sheet_parameters is supplied by the active BuildSheet context"
            )
        return context.sheet_parameters
    if supplied is None:
        raise ValueError("sheet_parameters is required in Algebra mode")
    if not isinstance(supplied, SheetMetalParameters):
        raise TypeError("sheet_parameters must be a SheetMetalParameters")
    return supplied


def _flange_faces(
    target: Shell,
    edges: list[Edge],
    inside_radius: float,
    angle: float,
    leg_length: float,
    sheet_parameters: SheetMetalParameters,
    gaps: tuple[float, float] = (0.0, 0.0),
    position: BendPosition = BendPosition.BEND_OUTSIDE,
) -> tuple[list[Face], list[Face]]:
    """The faces flanging some edges adds to a sheet, and those it takes out.

    A bend that starts at its edge is all new material. One set back from the
    edge takes a strip of the face behind it as well, so that face is rebuilt
    without the strip - once, however many of its edges are flanged - and
    the strip, part blank and part new, rolls into the bend with whatever the
    blank's outline does across it.
    """
    radius = reference_radius(inside_radius, sheet_parameters, angle)
    allowance = bend_allowance(inside_radius, angle, sheet_parameters)
    setback = _fold_setback(
        position, angle, inside_radius, sheet_parameters.thickness, allowance
    )
    zoned, additions, replaced = _bend_zones(target, edges, gaps, setback)
    # the new material each flange is made of, flat: from the edge on
    reach = allowance - setback + leg_length
    beyond = [
        [_orient_face(Face.extrude(zone.edge, zone.outward * reach), zone.normal)]
        for zone, _ in zoned
    ]
    mitred = [False] * len(zoned)
    if min(gaps) < 0:
        # Flanges run past the ends of their edges can lie over each other on
        # the blank, which is one sheet and cannot be there twice. Each gives
        # up its share of the overlap along the miter line between them
        for first, second in combinations(range(len(zoned)), 2):
            if not beyond[first] or not beyond[second]:
                continue
            zones = (zoned[first][0], zoned[second][0])
            overlap = [
                piece
                for face in beyond[first]
                for piece in _planar_pieces(face.intersect(*beyond[second]))
            ]
            bisector = zones[0].outward + zones[1].outward
            if not overlap or bisector.length < TOLERANCE:
                continue
            starts = [zone.edge.position_at(0) for zone in zones]
            along = [zone.edge.tangent_at() for zone in zones]
            crossing = along[0].cross(along[1]).dot(zones[0].normal)
            if abs(crossing) < TOLERANCE:  # edges in line: split the overlap
                corner = overlap[0].center()
            else:  # the corner the two edges make, where their lines meet
                corner = starts[0] + along[0] * (
                    (starts[1] - starts[0]).cross(along[1]).dot(zones[0].normal)
                    / crossing
                )
            across = bisector.cross(zones[0].normal)
            middles = [zone.edge.position_at(0.5) - corner for zone in zones]
            sides = [middle.dot(across) for middle in middles]
            if sides[0] * sides[1] >= 0:
                continue
            # at an inside corner the flanges overlap whatever their gaps
            # are, which is not what a negative gap is being asked to close
            if abs(crossing) >= TOLERANCE and (
                middles[1].dot(zones[0].outward) > 0
                or middles[0].dot(zones[1].outward) > 0
            ):
                continue
            for index, own in ((first, sides[0]), (second, sides[1])):
                lost = [
                    part
                    for piece in overlap
                    for part in _fold_pieces(piece, corner, across, own < 0)
                ]
                beyond[index] = [
                    kept
                    for face in beyond[index]
                    for kept in _planar_pieces(face.cut(*lost))
                ]
                mitred[index] = True
    for (zone, taken), new, cut in zip(zoned, beyond, mitred):
        if setback < TOLERANCE and not cut:
            additions += _bend_and_leg(zone, angle, radius, leg_length)
            continue
        # the flat the bend and its wall are made from: what came out of the
        # face behind the edge, and new material from the edge on
        additions += _bend_and_leg(
            zone, angle, radius, leg_length, (taken + new, allowance)
        )
    return additions, replaced


def _gap_pair(gaps: float | tuple[float, float]) -> tuple[float, float]:
    """The trims at the two ends of a bend, from a scalar or a pair.

    A negative trim extends the bend past the end of its edge. Whether the
    result collides with anything is not checked here: the limit depends on
    the angle, the reference surface and what lies beside the wall, so a
    collision shows the way every other one does, in the thickened part or
    when the sheet is unfolded.
    """
    if isinstance(gaps, (int, float)):
        pair = (float(gaps), float(gaps))
    elif (
        isinstance(gaps, tuple)
        and len(gaps) == 2
        and all(isinstance(gap, (int, float)) for gap in gaps)
    ):
        pair = (float(gaps[0]), float(gaps[1]))
    else:
        raise ValueError("gaps must be a number or a pair of numbers")
    return pair


@dataclass(frozen=True)
class _BendZone:
    """Where a flange's bend starts, in the frame of the edge it comes from."""

    edge: Edge  # the free edge, with the gaps taken off its ends
    near: Edge  # the bend's near tangent line, set back from the edge
    outward: Vector  # in the face, away from it across the edge
    normal: Vector  # the face normal, the side a positive angle folds toward


def _bend_zone(
    edge: Edge, support: Face, gaps: tuple[float, float], setback: float
) -> _BendZone:
    """Place a bend on a free edge of its supporting face."""
    outward, normal = _outward_direction(edge, support)
    p0, p1 = edge.position_at(0), edge.position_at(1)
    tangent = edge.tangent_at()
    if sum(gaps) >= edge.length:
        raise ValueError("gaps leave no bend width on the edge")
    gapped = Edge.make_line(p0 + tangent * gaps[0], p1 - tangent * gaps[1])
    return _BendZone(gapped, gapped.translate(-outward * setback), outward, normal)


def _oblique_reach(
    edge: Edge, support: Face, zone: _BendZone, setback: float, gap: float, end: int
) -> float:
    """How far past one end of an edge the strip its bend takes has to run.

    The strip is squared off at the ends of the edge. Where the edge ends at a
    corner of the face and the side beyond it leans away, the square end cuts
    across the face and leaves a sliver between itself and that side: past
    the bend's tangent line, held on only along it, and unable to stay flat.
    Running the strip on to where the side crosses the tangent line takes the
    sliver into the bend, and the face's own outline ends it, as it does where
    a side leans the other way and the strip overhangs the face.

    A side leaning more than 45 degrees is the face carrying on beside the
    bend rather than a corner of it, as is a gap, a side that is not straight
    or one too short to reach the tangent line; what is left there is a strip
    for a bend relief.
    """
    if gap > 0:
        return 0.0
    corner = edge.position_at(end)
    along = edge.tangent_at() * (
        1 if end == 0 else -1
    )  # from the corner, into the edge
    for side in support.edges():
        if side.is_same(edge) or side.geom_type != GeomType.LINE:
            continue
        ends = [side.position_at(0), side.position_at(1)]
        if min((point - corner).length for point in ends) > TOLERANCE:
            continue
        away = max(ends, key=lambda point: (point - corner).length) - corner
        back, lean = -away.dot(zone.outward), -away.dot(along)
        if back < setback - TOLERANCE or not 0 < lean <= back * (1 + 1e-9):
            return 0.0
        return setback * lean / back
    return 0.0


def _zone_span(
    edge: Edge,
    support: Face,
    zone: _BendZone,
    gaps: tuple[float, float],
    setback: float,
) -> tuple[float, float]:
    """How far along the near line the strip a set-back bend takes runs, from
    the near line's start: the edge's span, and on past the ends where a side
    of the face leans away, see ``_oblique_reach``."""
    reach = [
        _oblique_reach(edge, support, zone, setback, gaps[end], end) for end in (0, 1)
    ]
    return -reach[0], zone.near.length + reach[1]


def _strip_take(zone: _BendZone, span: tuple[float, float], setback: float) -> Face:
    """The strip a set-back bend takes out of the face behind its line: from
    the near line to the line, over ``span`` along it."""
    tangent = zone.near.tangent_at()
    start = zone.near.position_at(0)
    strip = Edge.make_line(start + tangent * span[0], start + tangent * span[1])
    return _orient_face(Face.extrude(strip, zone.outward * setback), zone.normal)


def _zone_take(
    edge: Edge,
    support: Face,
    zone: _BendZone,
    gaps: tuple[float, float],
    setback: float,
) -> Face:
    """The strip a set-back bend takes out of the face behind its edge."""
    return _strip_take(zone, _zone_span(edge, support, zone, gaps, setback), setback)


def _bend_zones(
    target: Shell, edges: list[Edge], gaps: tuple[float, float], setback: float
) -> tuple[list[tuple[_BendZone, list[Face]]], list[Face], list[Face]]:
    """Place bends on free edges and take their setbacks out of the faces behind.

    Returns each bend's zone with the flat pieces its setback takes from its
    face, the faces rebuilt without those pieces, and the faces they replace -
    one rebuild per face, however many of its edges are bent. A bend that
    starts at its edge takes nothing.
    """
    by_support: list[tuple[Face, list[Edge]]] = []
    for edge in edges:
        support = _support_face(edge, target)
        for known, group in by_support:
            if known.is_same(support):
                group.append(edge)
                break
        else:
            by_support.append((support, [edge]))

    zoned: list[tuple[_BendZone, list[Face]]] = []
    rebuilt: list[Face] = []
    replaced: list[Face] = []
    for support, group in by_support:
        zones = [_bend_zone(edge, support, gaps, setback) for edge in group]
        if setback < TOLERANCE:
            zoned += [(zone, []) for zone in zones]
            continue
        takes = [
            _zone_take(edge, support, zone, gaps, setback)
            for edge, zone in zip(group, zones)
        ]
        for index, take in enumerate(takes):
            if any(_planar_pieces(take.intersect(other)) for other in takes[:index]):
                raise ValueError(
                    "the bends of two flanged edges overlap where they are set back "
                    f"from their edges - leave gaps wider than {setback:.4g} at "
                    "the ends that meet"
                )
        remainder = _planar_pieces(support.cut(*takes))
        if not remainder:
            raise ValueError(
                f"the bend does not fit - it takes {setback:.4g} of sheet before "
                "the edge and there is no face left behind it"
            )
        zoned += [
            (zone, _planar_pieces(support.intersect(take)))
            for zone, take in zip(zones, takes)
        ]
        rebuilt += remainder
        replaced.append(support)
    return zoned, rebuilt, replaced


def _bend_and_leg(
    zone: _BendZone,
    angle: float,
    radius: float,
    leg_length: float,
    flat: tuple[list[Face], float] | None = None,
) -> list[Face]:
    """The cylindrical bend and planar leg of a flange, oriented for the sheet.

    A bend that starts at its edge is the near line swept about the axis, and
    its leg an extrusion. One made from ``flat`` - planar pieces from the near
    line on, and the allowance the bend takes of them - rolls the first
    allowance of them into the bend and swings the rest up as the leg, so
    the outline of the blank comes along.
    """
    near = zone.near.position_at(0)
    if flat is None:
        bend_axis = _bend_axis(near, zone.outward, zone.normal, angle, radius)
        spin = Axis((0, 0, 0), bend_axis.direction)
        inside = zone.normal.rotate(spin, angle / 2)
        faces = [_orient_face(Face.revolve(zone.near, angle, bend_axis), inside)]
        if leg_length > 0:
            end_edge = zone.near.rotate(bend_axis, angle)
            leg = Face.extrude(end_edge, zone.outward.rotate(spin, angle) * leg_length)
            faces.append(_orient_face(leg, zone.normal.rotate(spin, angle)))
        return faces
    pieces, allowance = flat
    faces, carry = _roll(
        pieces, near, zone.outward, zone.normal, angle, radius, allowance
    )
    return faces + [
        carry(piece) for piece in _band(pieces, near, zone.outward, allowance, None)
    ]


def _bend_axis(
    near: Vector, across: Vector, normal: Vector, angle: float, radius: float
) -> Axis:
    """The axis a bend rolls about: a radius from the near line, along it."""
    sign = 1.0 if angle > 0 else -1.0
    return Axis(near + normal * radius * sign, across.cross(normal))


def _roll(
    pieces: list[Face],
    near: Vector,
    across: Vector,
    normal: Vector,
    angle: float,
    radius: float,
    allowance: float,
) -> tuple[list[Face], Callable[[Face], Face]]:
    """Roll flat material from its near line into a bend.

    ``pieces`` lie in the plane of the flat, from the near line on. The first
    ``allowance`` of them past the line rolls onto the bend's cylinder, and
    the outline of the blank comes along - holes, notches, tapers. What lies
    beyond is not touched here; the returned ``carry`` slides such a piece up
    to the bend and swings it round, and is what everything attached to the
    far side of the bend goes through.
    """
    axis = _bend_axis(near, across, normal, angle, radius)
    inside = normal.rotate(Axis((0, 0, 0), axis.direction), angle / 2)
    faces = [
        _orient_face(
            _wrap_strip(piece, near, across, normal, angle, radius, allowance), inside
        )
        for piece in _band(pieces, near, across, 0, allowance)
    ]

    def carry(shape: Face) -> Face:
        return shape.translate(-across * allowance).rotate(axis, angle)

    return faces, carry


def _band(
    faces: list[Face], near: Vector, across: Vector, start: float, end: float | None
) -> list[Face]:
    """The parts of some coplanar faces between two lines across them, fused.

    The lines lie ``start`` and ``end`` past ``near`` along ``across``; no
    ``end`` takes everything beyond ``start``.
    """
    pieces: list[Face] = []
    for face in faces:
        for beyond in _fold_pieces(face, near + across * start, across, True):
            if end is None:
                pieces.append(beyond)
            else:
                pieces += _fold_pieces(beyond, near + across * end, across, False)
    if len(pieces) > 1:
        return _planar_pieces(pieces[0].fuse(*pieces[1:]))
    return pieces


def _planar_pieces(result: Shape | list | None) -> list[Face]:
    """The faces a boolean on planar faces left, slivers dropped."""
    return [face for face in _faces_of(result) if face.area > _negligible_area(face)]


def _apply_faces(
    context: BuildSheet | None,
    target: Shell,
    additions: list[Face],
    replaced: list[Face] | None = None,
) -> Shell:
    """Sew surface additions into a BuildSheet or Algebra-mode shell.

    Faces of the target in ``replaced`` are ones the operation rebuilt; they
    leave the sheet and what replaced them arrives among the additions.

    The faces are sewn as they are, in both modes. The builder's ``Mode.ADD``
    merges coplanar faces that touch, which is right for sketch material
    arriving in pieces but not for an operation's output: two flanges folded
    flat off adjacent walls meet at the corner, and merged they would be one
    face with nothing left to miter. So the builder is handed the whole
    sheet with ``Mode.REPLACE``, which sews without merging and still works
    out which faces the operation brought in.
    """
    kept = [
        face
        for face in target.faces()
        if not any(face.is_same(old) for old in replaced or [])
    ]
    faces = kept + additions
    if context is not None:
        context._add_to_context(*faces, mode=Mode.REPLACE)
        return context.sheet_local
    joined = Shell._make_sheet(faces)
    if joined._history is not None:
        joined._history.with_inputs([target.wrapped], (a.wrapped for a in additions))
    return joined


def flange(
    edges: Edge | list[Edge] | None = None,
    length: float = 0,
    angle: float = 90,
    radius: float | None = None,
    gaps: float | tuple[float, float] = 0,
    position: BendPosition = BendPosition.BEND_OUTSIDE,
    length_mode: LengthMode = LengthMode.DIAGONAL,
    length_from: LengthFrom = LengthFrom.TANGENT,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Create cylindrical bends and planar flanges from free sheet edges.

    Positive angles fold toward the adjacent face normal; negative angles fold
    toward its opposite side. ``radius`` is the physical inside bend radius.

    By default the bend starts at the edge, so a face drawn to where the part's
    corner should be ends up longer by the bend and the wall stands off from it.
    ``position`` moves the bend back onto the face instead, the way ``bend``
    places its bend on a fold line: the two mould line positions put the corner
    of the formed part on the edge, so faces can be drawn to the sharp corners
    a drawing dimensions, and ``CENTER`` straddles it. The strip of the face the
    bend takes rolls into it, with whatever the outline does there - a hole, a
    notch, a taper - so ``unfold`` gives the blank back. Only the bend's own
    span between the ``gaps`` is taken; the face beside it keeps its edge. At
    a corner of the face whose side is not square to the edge the strip ends
    on that side, so an edge cut at a slant leaves no sliver beside its bend.

    ``length`` is the flat wall by default, measured from the bend's tangent
    line. A drawing more often gives the overall size, to the corner the part
    would have if it were folded sharp, and ``length_from`` takes it that way:
    ``INNER_SHARP`` measures from the corner the inner faces make and
    ``OUTER_SHARP`` from the outer one. A wall at an angle is as often
    dimensioned by its height above the face it comes from, or its reach along
    it, and ``length_mode`` names which side of that triangle ``length`` is, as
    it does for ``PolarLine``: the wall itself is the ``DIAGONAL``, its height
    the ``VERTICAL`` and its run the ``HORIZONTAL``. The trigonometry is left
    to the flange. With ``position`` placing the corner behind the bend on the
    edge, the drawing's dimensions can be used as they are on both sides of it.

    Args:
        edges: Linear free boundary edge or edges.
        length: Flange length, as ``length_mode`` and ``length_from`` say.
        angle: Signed bend angle in degrees. Defaults to 90.
        radius: Physical inside bend radius. Defaults to the bend radius in
            ``sheet_parameters``.
        gaps: Trim at the bend ends. A scalar applies to both ends; a tuple
            specifies ``(edge start, edge end)``. A negative value extends
            the bend and wall past the end of the edge instead: a wall wider
            than the edge it folds from, or walls off two edges meeting at
            a corner that reach each other once a corner relief has cleared
            the bends there. Flanges extended this way would lie over
            each other on the blank at an outside corner, so each is cut
            back to the miter line between them, the bisector of the corner,
            and the blank has no material there twice. Those walls must stop
            short of each other by a clearance; walls that touch are sewn
            together and the sheet can no longer be unfolded. Defaults to 0.
        position: Where the bend sits relative to the edge. Defaults to
            ``BEND_OUTSIDE``, the whole bend past the edge.
        length_mode: Which side of the triangle the wall makes with its face
            ``length`` is: the wall, its height above the face or its run
            along it. Defaults to ``DIAGONAL``, the wall.
        length_from: Where ``length`` is measured from. Defaults to
            ``TANGENT``, the bend's tangent line.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("flange")
    edge_list = list(flatten_sequence(edges))
    validate_inputs(context, "flange", edge_list)

    if not edge_list:
        raise ValueError("flange requires at least one edge")
    if length <= 0:
        raise ValueError("length must be positive")
    _check_bend_angle(angle)
    gap_pair = _gap_pair(gaps)
    _check_position(position)
    if not isinstance(length_mode, LengthMode):
        raise TypeError("length_mode must be a LengthMode")
    if not isinstance(length_from, LengthFrom):
        raise TypeError("length_from must be a LengthFrom")
    parameters = _resolve_sheet_parameters(context, sheet_parameters)
    radius = _bend_radius(parameters, radius)
    leg_length = _wall_length(length, length_mode, angle)
    if length_from is not LengthFrom.TANGENT:
        to_sharp = _virtual_sharp(
            angle,
            radius,
            parameters.thickness,
            length_from is LengthFrom.OUTER_SHARP,
            length_from,
        )
        leg_length -= to_sharp
        if leg_length <= TOLERANCE:
            raise ValueError(
                f"length must exceed the {to_sharp:.4g} from the virtual sharp to "
                "the bend tangent, or the flange has no wall"
            )

    target = _target_shell(context, edge_list)
    additions, replaced = _flange_faces(
        target,
        edge_list,
        radius,
        angle,
        leg_length,
        parameters,
        gap_pair,
        position,
    )
    return _apply_faces(context, target, additions, replaced)


def _wall_length(length: float, length_mode: LengthMode, angle: float) -> float:
    """The wall a drawing's length means, from the side of the triangle it is.

    A wall at an angle to its face makes a right triangle with it: the wall is
    the hypotenuse, its height above the face one side and its run along the
    face the other. ``length_mode`` says which of them ``length`` is, and the
    wall is what the flange makes. The height is the same whichever way the
    wall leans, so the angle's sign does not matter, and a wall leaning back
    over its face has a run all the same.
    """
    if length_mode is LengthMode.DIAGONAL:
        return length
    turn = radians(abs(angle))
    if length_mode is LengthMode.VERTICAL:
        if abs(sin(turn)) < TOLERANCE:
            raise ValueError(
                "a 180 degree wall lies along its face and has no height - "
                "length_mode VERTICAL needs another angle"
            )
        return length / abs(sin(turn))
    if abs(cos(turn)) < TOLERANCE:
        raise ValueError(
            "a 90 degree wall stands square to its face and has no run along "
            "it - length_mode HORIZONTAL needs another angle"
        )
    return length / abs(cos(turn))


def _owning_shell(context: BuildSheet | None, shapes: list, what: str) -> Shell:
    """Resolve the shell some shapes belong to, in Builder or Algebra mode."""
    if context is not None:
        return _current_sheet(context, shapes, what)
    parents = [shape.topo_parent for shape in shapes]
    sheet_parents = [parent for parent in parents if isinstance(parent, Shell)]
    if not sheet_parents or len(sheet_parents) != len(parents):
        raise ValueError(f"{what} must belong to a sheet Shell")
    target = sheet_parents[0]
    if any(not target.is_same(parent) for parent in sheet_parents[1:]):
        raise ValueError(f"{what} must belong to the same sheet Shell")
    return target


def bend(
    bend_line: Edge | None = None,
    angle: float = 90,
    radius: float | None = None,
    position: BendPosition = BendPosition.BEND_OUTSIDE,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Fold existing sheet material along a line.

    Where ``flange`` adds a wall beyond a free edge, ``bend`` folds material
    that is already there. ``bend_line`` is a straight edge on the boundary of
    a planar face, shared with the coplanar face beyond it. That face stays put
    along with everything attached to it, and everything on the far side of the
    line swings through ``angle``.

    An edge lies between two faces, so which of them stays put is the one thing
    the line alone cannot say. The way it was selected answers it: an edge
    picked off a face records that face on its ``topo_path``, so
    ``sheet.faces().sort_by(Axis.X)[-1].edges().sort_by(Axis.Y)[0]`` names both
    the fold line and the side that holds still. An edge taken straight off the
    sheet is refused rather than guessed at, since both of its faces are
    equally its own.

    The bend takes a strip of the sheet with it as it rolls up, and
    ``position`` says where that strip sits: ``BEND_OUTSIDE`` puts all of it
    past the line, leaving the fixed face untouched, while ``CENTER`` straddles
    the line and the two mould line positions place the corner of the formed
    part on it. Whatever the blank's outline does across that strip - a taper,
    a corner round, a notch, a hole - rolls into the bend with it, so the strip
    need not be the same width at both ends and ``unfold`` gives the blank back.
    A hole or slot lying on the line leaves it in several stretches; any one of
    them names the fold, and the sheet folds along them all.

    Sizes are measured on the reference surface, as everywhere else in
    ``BuildSheet``, so the sheet is the reference surface of the part you get
    rather than the blank it is cut from - ``unfold`` reports that.

    What a fold needs, and is refused without: a line selected through a face,
    as above; a planar face across the line, coplanar with the one that stays -
    a line already at a bend cannot be bent again; enough sheet past the line
    for the bend allowance, and before it for the setback ``position`` asks
    for; material that does not reach round to both sides of the line, as a
    closed loop of faces would, since that fold would tear the sheet rather
    than carry it; and, where the face across the line reaches back behind
    the line, that material not joined to what swings, since it stays flat
    hinged to the bend and would otherwise tear. Whatever is attached to the
    far side - other bends and flats - swings with it, and the sheet is not
    checked for running into itself.

    Args:
        bend_line: Straight edge of the face that stays where it is, shared
            with a coplanar face, and selected through that face.
        angle: Signed bend angle in degrees. Positive folds toward the face
            normal. Defaults to 90.
        radius: Physical inside bend radius. Defaults to the bend radius in
            ``sheet_parameters``.
        position: Where the bend sits relative to the line. Defaults to
            ``BEND_OUTSIDE``.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("bend")
    validate_inputs(context, "bend", [bend_line] if bend_line is not None else [])

    if bend_line is None:
        raise ValueError("bend requires a bend_line")
    if not isinstance(bend_line, Edge) or bend_line.geom_type != GeomType.LINE:
        raise ValueError("bend_line must be a straight Edge")
    _check_bend_angle(angle)
    _check_position(position)
    parameters = _resolve_sheet_parameters(context, sheet_parameters)
    radius = _bend_radius(parameters, radius)

    target = _owning_shell(
        context, [_selected_face(bend_line)], "the face bend_line came from"
    )
    face = _fold_face(target, bend_line, "bend_line")
    result = _fold(target, face, bend_line, angle, radius, position, parameters)
    return _publish(context, result)


def jog(
    edges: Edge | list[Edge] | None = None,
    offset: float = 0,
    angle: float = 90,
    length: float | None = None,
    radius: float | None = None,
    gaps: float | tuple[float, float] = 0,
    position: BendPosition = BendPosition.BEND_OUTSIDE,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Step a sheet sideways through two opposite bends.

    A jog moves a flat parallel to itself: a bend, a straight run, and a bend
    back the other way. Given a fold line - a straight edge shared with a
    coplanar face and selected through the face that stays, as ``bend`` takes
    it - the material on the far side steps across by ``offset`` and carries
    on parallel to where it was, taking whatever is attached to it along. Given
    a free edge, as ``flange`` takes it, the jog is a stepped flange: new
    material steps off the edge and runs on for ``length`` in the plane of the
    face it came from.

    ``offset`` is the step between the reference surfaces of the two flats -
    the same face of the sheet on either side of the jog - and its sign says
    which way to step, positive toward the face normal. ``angle`` is how
    steeply the run climbs, 90 for a square step. The two bends climb
    ``(r1 + r2) * (1 - cos(angle))`` between them and the run makes up the
    rest, so a jog needs at least that much offset. Both bends take their
    allowance of flat, as ``bend`` does, so ``unfold`` gives the blank back.

    Args:
        edges: A fold line of the sheet, or free boundary edges.
        offset: Signed step between the flats, on the reference surface.
        angle: How steeply the run climbs, in (0, 180). Defaults to 90.
        length: Flat beyond the second bend, for a jog off a free edge. Not
            taken for a fold line, where the material is already there.
        radius: Physical inside radius of both bends. Defaults to the bend
            radius in ``sheet_parameters``.
        gaps: Trim at the bend ends of a jog off a free edge; negative
            extends them past the edge, as for ``flange``. Defaults to 0.
        position: Where the first bend sits relative to the edge. Defaults to
            ``BEND_OUTSIDE``.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("jog")
    edge_list = list(flatten_sequence(edges))
    validate_inputs(context, "jog", edge_list)

    if not edge_list:
        raise ValueError("jog requires at least one edge")
    if any(not isinstance(e, Edge) or e.geom_type != GeomType.LINE for e in edge_list):
        raise ValueError("jog edges must be straight")
    if offset == 0:
        raise ValueError("offset must be non-zero - its sign says which way to step")
    if not 0 < angle < 180:
        raise ValueError(
            "angle must be in (0, 180) degrees - the sign of offset gives the direction"
        )
    gap_pair = _gap_pair(gaps)
    _check_position(position)
    parameters = _resolve_sheet_parameters(context, sheet_parameters)
    radius = _bend_radius(parameters, radius)
    profile = _jog_profile(offset, angle, radius, parameters)
    setback = _fold_setback(
        position, profile.angle, radius, parameters.thickness, profile.allowance_1
    )

    target = _target_shell(context, edge_list)
    beside = [len(_neighbours(edge, target)) for edge in edge_list]
    if all(count == 1 for count in beside):
        if length is None or length <= 0:
            raise ValueError("a jog off a free edge needs a positive length")
        zoned, additions, replaced = _bend_zones(target, edge_list, gap_pair, setback)
        for zone, taken in zoned:
            beyond = Face.extrude(
                zone.edge, zone.outward * (profile.consumed - setback + length)
            )
            folded, _ = _jog_faces(
                taken + [_orient_face(beyond, zone.normal)],
                zone.near.position_at(0),
                zone.outward,
                zone.normal,
                profile,
            )
            additions += folded
        return _apply_faces(context, target, additions, replaced)

    if beside != [2]:
        raise ValueError(
            "jog takes either free edges or a single fold line shared by two faces"
        )
    if length is not None:
        raise ValueError("length applies to a jog off a free edge, not a fold line")
    if any(gap_pair):
        raise ValueError("gaps apply to a jog off a free edge, not a fold line")
    face = _fold_face(target, edge_list[0], "the fold line")
    result = _jog_fold(target, face, edge_list[0], profile, setback)
    return _publish(context, result)


@dataclass(frozen=True)
class _JogProfile:
    """A jog's stations along the flat, from the first bend's near line on."""

    angle: float  # the first bend's signed angle; the second undoes it
    surface_1: float  # reference surface radius of the first bend
    surface_2: float  # and of the second
    allowance_1: float  # flat the first bend takes
    allowance_2: float  # and the second
    run: float  # flat between the bends
    rise: float  # the signed offset between the flats

    @property
    def stations(self) -> tuple[float, float, float]:
        """Where the run starts, the second bend starts, and the jog ends."""
        run_start = self.allowance_1
        return run_start, run_start + self.run, run_start + self.run + self.allowance_2

    @property
    def consumed(self) -> float:
        """The flat the whole jog takes."""
        return self.stations[2]

    @property
    def reach(self) -> float:
        """How far the jog carries across the flat, in the flat's own direction."""
        turn = radians(abs(self.angle))
        return (self.surface_1 + self.surface_2) * sin(turn) + self.run * cos(turn)


def _jog_profile(
    offset: float, angle: float, radius: float, parameters: SheetMetalParameters
) -> _JogProfile:
    """Work out a jog's run and bends from the offset and angle a drawing gives."""
    signed = angle if offset > 0 else -angle
    surface_1 = reference_radius(radius, parameters, signed)
    surface_2 = reference_radius(radius, parameters, -signed)
    turn = radians(angle)
    climbed = (surface_1 + surface_2) * (1 - cos(turn))
    run = (abs(offset) - climbed) / sin(turn)
    if run <= TOLERANCE:
        raise ValueError(
            f"offset must exceed {climbed:.4g}, the step the two bends make on "
            "their own at this radius and angle"
        )
    return _JogProfile(
        signed,
        surface_1,
        surface_2,
        bend_allowance(radius, signed, parameters),
        bend_allowance(radius, -signed, parameters),
        run,
        offset,
    )


def _jog_faces(
    flat: list[Face],
    near: Vector,
    across: Vector,
    normal: Vector,
    profile: _JogProfile,
    carried: list[Face] | None = None,
) -> tuple[list[Face], Vector]:
    """Fold flat material through a jog: bend, run, bend back, and on.

    ``flat`` is the material from the first bend's near line on, in the plane
    of the face it steps off; whatever lies before the line stays put. The
    first allowance rolls into the first bend, the run swings up onto the
    incline, the next allowance rolls into the second bend, and the rest
    comes out parallel to where it started - so it is only moved, and the
    translation is returned for anything attached to it. ``carried`` pieces
    are moved the same way without going through the bands.
    """
    start_2, start_3, end = profile.stations
    spin = Axis((0, 0, 0), across.cross(normal))
    climb = across.rotate(spin, profile.angle)
    normal_1 = normal.rotate(spin, profile.angle)
    shift = across * (profile.reach - profile.consumed) + normal * profile.rise

    # the first bend, and the run swung up onto the incline behind it
    bend_1, incline = _roll(
        flat,
        near,
        across,
        normal,
        profile.angle,
        profile.surface_1,
        profile.allowance_1,
    )
    run = [incline(piece) for piece in _band(flat, near, across, start_2, start_3)]
    # the first bend's far tangent line is where the run starts, and the
    # second bend's near line is at the end of the run; its strip is the next
    # allowance of the flat, inclined like the run
    axis_1 = _bend_axis(near, across, normal, profile.angle, profile.surface_1)
    foot = axis_1.position + (near - axis_1.position).rotate(spin, profile.angle)
    near_2 = foot + climb * profile.run
    bend_2, _ = _roll(
        [incline(piece) for piece in _band(flat, near, across, start_3, None)],
        near_2,
        climb,
        normal_1,
        -profile.angle,
        profile.surface_2,
        profile.allowance_2,
    )
    onward = [
        piece.translate(shift)
        for piece in _band(flat, near, across, end, None) + list(carried or [])
    ]
    if not (bend_1 and run and bend_2 and onward):
        raise ValueError(
            f"the jog does not fit - it takes {profile.consumed:.4g} of sheet "
            "past its line and more beyond"
        )
    return bend_1 + run + bend_2 + onward, shift


def _jog_fold(
    shell: Shell, face: Face, fold: Edge, profile: _JogProfile, setback: float
) -> Shell:
    """Jog a shell along a fold line of one of its planar faces."""
    site = _fold_site(shell, face, fold, setback, profile.consumed - setback, "jog")
    folded, shift = _jog_faces(
        site.beyond + site.rolled,
        site.near,
        site.across,
        site.normal,
        profile,
        site.carried,
    )
    return _reassemble(
        shell, face, site, site.fixed + folded, lambda other: other.translate(shift)
    )


def _contains_vertex(edge: Edge, vertex: Vertex) -> bool:
    """Return whether edge contains vertex as a topological endpoint."""
    return any(vertex.is_same(candidate) for candidate in edge.vertices())


def _other_vertex(edge: Edge, vertex: Vertex) -> Vertex:
    """Return the endpoint of edge opposite vertex."""
    return next(
        candidate for candidate in edge.vertices() if not vertex.is_same(candidate)
    )


def _miter_support(vertex: Vertex, target: Shell) -> tuple[Face, Edge, Edge, Edge]:
    """Find the flange face, rim, bend junction, and side for a rim vertex."""
    candidates: list[tuple[Face, Edge, Edge, Edge]] = []
    for face in target.faces().filter_by(GeomType.PLANE):
        if not any(vertex.is_same(candidate) for candidate in face.vertices()):
            continue

        bend_edges = []
        for edge in face.edges().filter_by(GeomType.LINE):
            adjacent = _neighbours(edge, target)
            if len(adjacent) == 2 and any(
                candidate.geom_type == GeomType.CYLINDER and not candidate.is_same(face)
                for candidate in adjacent
            ):
                bend_edges.append(edge)

        for bend_edge in bend_edges:
            bend_direction = bend_edge.tangent_at()
            for rim_edge in face.edges().filter_by(GeomType.LINE):
                if not _contains_vertex(rim_edge, vertex):
                    continue
                if len(_neighbours(rim_edge, target)) != 1:
                    continue
                if abs(abs(bend_direction.dot(rim_edge.tangent_at())) - 1) > TOLERANCE:
                    continue

                for side_edge in face.edges().filter_by(GeomType.LINE):
                    if side_edge.is_same(rim_edge) or not _contains_vertex(
                        side_edge, vertex
                    ):
                        continue
                    other = _other_vertex(side_edge, vertex)
                    if any(
                        other.is_same(bend_vertex)
                        for bend_vertex in bend_edge.vertices()
                    ):
                        candidates.append((face, rim_edge, bend_edge, side_edge))

    if len(candidates) != 1:
        raise ValueError(
            "Each miter vertex must identify exactly one free flange rim endpoint"
        )
    return candidates[0]


def miter(
    vertices: Vertex | list[Vertex] | None = None,
    angle: float = 0,
    through_bend: bool = False,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Angle the sides of planar flanges.

    Each selected vertex must be an endpoint of a free flange rim: the corner
    where the flange's free end meets a straight side running back to the bend,
    with the rim parallel to the bend, which is the shape a flange has when it
    is made and keeps through further miters. A positive angle trims the rim
    toward its other endpoint; a negative angle extends it. The angle is
    measured from the side perpendicular to the rim. Only the rim and the side
    that meet at the corner are redrawn; the rest of the outline, holes
    included, stays as it is - so a cut that would run across a hole is
    refused, as is one that would cut a bend into pieces through a hole in it.

    By default the cut stops at the bend, leaving it square-ended.
    ``through_bend`` carries it on to the fold line instead, which is what a
    mitered corner is in the flat pattern: one straight cut from the rim to the
    edge of the blank. A trimming miter narrows the bend to match the flange
    and an extending one widens it. The angle is held in the flat pattern
    rather than on the reference surface, since that is where a miter is laid
    out - so the cut is slightly skewed on the formed bend by however far the
    neutral axis sits from the reference surface.

    Args:
        vertices: Free flange-rim endpoint or endpoints.
        angle: Signed miter angle in degrees. Must be strictly between -90 and
            90 degrees.
        through_bend: Carry the cut through the bend to the fold line. Defaults
            to False.
        sheet_parameters: Material and reference-surface parameters. Needed for
            ``through_bend`` in Algebra mode; supplied by ``BuildSheet`` in
            Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("miter")
    vertex_list = list(flatten_sequence(vertices))
    validate_inputs(context, "miter", vertex_list)

    if not vertex_list:
        raise ValueError("miter requires at least one vertex")
    if not all(isinstance(vertex, Vertex) for vertex in vertex_list):
        raise ValueError("miter takes only Vertices")
    if not isinstance(angle, (int, float)) or not -90 < angle < 90:
        raise ValueError("angle must be strictly between -90 and 90 degrees")
    parameters = (
        _resolve_sheet_parameters(context, sheet_parameters) if through_bend else None
    )

    target = _owning_shell(context, vertex_list, "miter vertices")
    selections = [(_miter_support(vertex, target), vertex) for vertex in vertex_list]
    face_selections: dict[Face, list[tuple[Edge, Edge, Edge, Vertex]]] = {}
    for (face, rim, fold, side), vertex in selections:
        face_selections.setdefault(face, []).append((rim, fold, side, vertex))

    slope = tan(radians(angle))
    replacements: dict[Face, dict[Vertex, Vector]] = {}
    bend_cuts: list = []
    for face, face_items in face_selections.items():
        replacements[face] = {}
        cuts: list[_MiterCut] = []
        for rim, fold, side, vertex in face_items:
            other_rim_vertex = _other_vertex(rim, vertex)
            bend_vertex = _other_vertex(side, vertex)
            inward = (Vector(other_rim_vertex) - Vector(vertex)).normalized()
            rim_projection = Vector(vertex) + inward * (
                (Vector(bend_vertex) - Vector(vertex)).dot(inward)
            )
            flange_length = (Vector(bend_vertex) - rim_projection).length
            anchor = Vector(bend_vertex)
            reach = 0.0
            if parameters is not None:
                cylinder, allowance = _bend_beyond(target, fold, parameters)
                reach = allowance * slope
                anchor = anchor + inward * reach
                replacements[face][bend_vertex] = anchor
                bend_cuts.append(
                    _bend_miter_cut(
                        target,
                        cylinder,
                        Vector(bend_vertex),
                        inward,
                        reach,
                        allowance,
                        parameters,
                    )
                )
            moved = rim_projection + inward * (flange_length * slope + reach)
            replacements[face][vertex] = moved
            cuts.append(_MiterCut(rim, vertex, other_rim_vertex, anchor, moved, inward))
        _meet_crossing_miters(face, cuts, replacements[face])

    remodelled_bends = _remodel_mitered_bends(bend_cuts)

    new_faces: list[Face] = []
    for face in target.faces():
        swapped = next(
            (trim for bend, trim in remodelled_bends if bend.is_same(face)), None
        )
        if swapped is not None:
            new_faces.append(swapped)
            continue
        if face not in replacements:
            new_faces.append(face)
            continue
        new_faces.append(
            _orient_face(
                _remodel_flange(face, replacements[face]),
                face.normal_at(face.center()),
            )
        )

    return _publish(context, Shell._make_sheet(new_faces))


def _remodel_flange(face: Face, moved: dict[Vertex, Vector]) -> Face:
    """A flange with some of its corners moved, the rest of its outline kept.

    Only the edges that end on a moved corner are redrawn, as straight lines
    between the new corners; every other edge - a filleted corner, a notch,
    an arc - stays as it was, and the holes come along untouched. Two miters
    that meet inside the flange land on the same point, and the rim between
    them is gone.
    """

    def corner(point: Vector) -> Vector:
        return next(
            (
                new_point
                for vertex, new_point in moved.items()
                if (Vector(vertex) - point).length < TOLERANCE
            ),
            point,
        )

    edges: list[Edge] = []
    for edge in face.outer_wire().order_edges():
        start, end = edge.position_at(0), edge.position_at(1)
        new_start, new_end = corner(start), corner(end)
        if new_start == start and new_end == end:
            edges.append(edge)
        elif (new_end - new_start).length > TOLERANCE:
            edges.append(Edge.make_line(new_start, new_end))
    try:
        remodelled = Face(Wire(edges), face.inner_wires())
    except Exception as err:  # the kernel's failures share no base class
        raise ValueError("the miter cuts across a hole in the flange") from err
    if not remodelled.is_valid:
        raise ValueError("the miter cuts across a hole in the flange")
    return remodelled


def _bend_beyond(
    shell: Shell, fold: Edge, parameters: SheetMetalParameters
) -> tuple[Face, float]:
    """The bend a flange folds about, and how wide it develops.

    That width is the bend allowance: the arc the reference surface carries,
    scaled to the neutral axis, which is where a flat pattern is measured and
    so where a miter's angle has to hold.
    """
    bends = _neighbours(fold, shell, GeomType.CYLINDER)
    if len(bends) != 1:
        raise ValueError(
            "miter through_bend needs the flange to meet a single bend along "
            f"its base, and {len(bends)} were found"
        )
    cylinder = bends[0]
    if cylinder.radius is None or cylinder.width is None:
        raise ValueError("miter through_bend expects a cylindrical bend")
    neutral = neutral_radius(
        cylinder.radius, parameters, is_positive_bend(cylinder.wrapped)
    )
    return cylinder, cylinder.width * neutral / cylinder.radius


def _onto_surface(face: Face, developed: Face) -> Face:
    """The face whose outline in ``face``'s parameters is ``developed`` - the
    inverse of ``Face.uv_face``, so a face can be reshaped in the plane and
    put back on its surface."""
    (result,) = UVFrame(face, Matrix()).write_face(developed)
    return result


def _bend_miter_cut(
    shell: Shell,
    cylinder: Face,
    corner: Vector,
    inward: Vector,
    reach: float,
    allowance: float,
    parameters: SheetMetalParameters,
) -> tuple[Face, UVFrame, float, float]:
    """Where a miter's cut continues across the bend, in the bend's flat frame.

    A straight line in the flat pattern is not a plane section of the formed
    bend, so the cut is laid out in the bend's own developed frame: it runs
    from the fold-line corner to the far tangent ``reach`` further along it,
    with ``reach`` negative for a miter that extends the flange.
    """
    tangents = [edge for edge in cylinder.edges() if edge.geom_type == GeomType.LINE]
    fold = max(tangents, key=lambda edge: edge.distance_to(corner))
    ends = [fold.position_at(end) for end in (0.0, 1.0)]
    frames, _, _, _ = _bend_end_frames(
        shell, min(ends, key=lambda point: (point - corner).length), -inward, parameters
    )
    # the frame is in developed units, so the far tangent sits one bend
    # allowance across it
    return cylinder, frames[1], reach, allowance


def _remodel_mitered_bends(cuts: list) -> list[tuple[Face, Face]]:
    """Apply every miter that reaches a bend, one after another."""
    remodelled: list[list] = []
    for cylinder, frame, reach, allowance in cuts:
        entry = next((item for item in remodelled if item[0].is_same(cylinder)), None)
        if entry is None:
            entry = [cylinder, cylinder]
            remodelled.append(entry)
        entry[1] = _remodel_bend(entry[1], frame, reach, allowance)
    return [(pair[0], pair[1]) for pair in remodelled]


def _remodel_bend(
    cylinder: Face, frame: UVFrame, reach: float, allowance: float
) -> Face:
    """A bend with one end re-cut along a miter, in its development.

    The cut runs from the fold-line corner to the far tangent ``reach`` further
    along it, so the material between it and the bend's old end is a triangle
    in the development: taken off the bend when the miter trims the flange, and
    added to it when the miter extends the flange, so the bend widens to meet
    the wider wall. The development is a planar face in the surface's
    parameters, the triangle is drawn there through the bend's frame, the
    boolean is planar, and the result goes back onto the cylinder the way a
    fold's strip does.
    """
    if abs(reach) < TOLERANCE:
        return cylinder
    developed = cylinder.uv_face
    corners = [
        frame.to_uv(0.0, 0.0),
        frame.to_uv(0.0, allowance),
        frame.to_uv(-reach, allowance),
    ]
    # the same way up as the development, or the fuse leaves them as two faces
    triangle = _orient_face(
        Face(Wire.make_polygon(corners)), developed.normal_at(developed.center())
    )
    reshaped = developed.cut(triangle) if reach > 0 else developed.fuse(triangle)
    pieces = list(_faces_of(reshaped))
    if len(pieces) != 1:
        raise ValueError("the miter cuts the bend into pieces")
    return _orient_face(
        _onto_surface(cylinder, pieces[0]), cylinder.normal_at(cylinder.center())
    )


@dataclass(frozen=True)
class _MiterCut:
    """One miter: where its cut line runs and how far along the rim it eats."""

    rim: Edge
    vertex: Vertex
    far_vertex: Vertex  # the other end of the rim
    anchor: Vector  # the bend end of the cut, which does not move
    moved: Vector  # where the rim end of the cut goes
    inward: Vector  # along the rim, away from this end

    @property
    def direction(self) -> Vector:
        """Which way the cut runs, from the bend toward the rim."""
        return (self.moved - self.anchor).normalized()

    @property
    def travel(self) -> float:
        """How much of the rim this miter takes."""
        return (self.moved - Vector(self.vertex)).dot(self.inward)


def _meet_crossing_miters(
    face: Face, cuts: list[_MiterCut], replacements: dict
) -> None:
    """Send a miter that eats past the rim to where its cut really ends.

    Miters cut back from the ends of a rim and leave the bend edge alone, so
    taking more than the rim is long does not run out of flange - it runs out
    of rim. Two such cuts meet each other inside the flange; a lone one leaves
    through the far side. Either way what is left is a triangle, which is a
    perfectly good flange.
    """
    paired: set[int] = set()
    for index, first in enumerate(cuts):
        if index in paired:
            continue  # already met by the miter at the other end of its rim
        found = next(
            (
                other
                for other in range(index + 1, len(cuts))
                if cuts[other].rim.is_same(first.rim)
            ),
            None,
        )
        if found is not None:
            partner = cuts[found]
            paired.add(found)
            if first.travel + partner.travel <= first.rim.length + TOLERANCE:
                continue
            meeting = _lines_meet(
                first.anchor, first.direction, partner.anchor, partner.direction
            )
            replacements[first.vertex] = meeting
            replacements[partner.vertex] = meeting
        elif first.travel > first.rim.length + TOLERANCE:  # a lone miter
            # the cut passes the far end of the rim and leaves through the
            # side beyond it, taking the whole rim with it
            far_side = next(
                edge
                for edge in face.edges()
                if not edge.is_same(first.rim)
                and _contains_vertex(edge, first.far_vertex)
            )
            start = far_side.position_at(0)
            meeting = _lines_meet(
                first.anchor, first.direction, start, far_side.tangent_at()
            )
            replacements[first.vertex] = meeting
            replacements[first.far_vertex] = meeting


def _lines_meet(
    origin: Vector, heading: Vector, other: Vector, other_heading: Vector
) -> Vector:
    """Where two lines in a flange's plane cross."""
    meeting = Axis(origin, heading).intersect(Axis(other, other_heading))
    # parallel lines meet nowhere, and lines along one another everywhere
    if not isinstance(meeting, Vector):  # pragma: no cover - miters always cross
        raise ValueError("the miter cuts on this flange run parallel")
    return meeting


def _hem_parameters(
    hem_type: HemType,
    thickness: float,
    width: float | None,
    opening: float,
    radius: float | None,
    roll_angle: float | None,
) -> tuple[float, float, float]:
    """Return ``(leg_length, bend_angle, physical_inside_radius)``."""
    # a flat dispatch over HemType - one return per hem type reads better than
    # accumulating into a single exit
    # pylint: disable=too-many-return-statements
    if hem_type in (HemType.FLAT, HemType.OPEN):
        if opening < 0:
            raise ValueError("opening must be positive")
        if width is None:
            raise ValueError(f"width is required for {hem_type}")
        bend_radius = max(0.5 * opening, MIN_BEND_RADIUS)
        if width <= bend_radius + thickness:
            raise ValueError(
                "width must be greater than the bend width (bend radius + thickness)"
            )
        return width - (bend_radius + thickness), 180.0, bend_radius

    if hem_type == HemType.ROLLED:
        if radius is None or radius <= 0:
            raise ValueError("a positive radius is required for a rolled hem")
        max_roll_angle = 270.0 + degrees(asin(radius / (radius + thickness)))
        if roll_angle is None:
            return 0.0, max_roll_angle, radius
        if roll_angle <= 0:
            raise ValueError("roll_angle must be strictly positive")
        if roll_angle > max_roll_angle:
            raise ValueError(
                f"roll_angle must not exceed physical maximum ({max_roll_angle}°)"
            )
        return 0.0, roll_angle, radius

    if hem_type == HemType.TEARDROP:
        if radius is None or radius <= 0:
            raise ValueError("a positive radius is required for a teardrop hem")
        if opening < 0:
            raise ValueError("opening must be positive")
        if width is None:
            raise ValueError("width is required for a teardrop hem")
        bend_width = radius + thickness
        if width < 2 * bend_width:
            raise ValueError(
                "width must be greater or equal than twice the bend width "
                "(bend radius + thickness)"
            )
        if width == 2 * bend_width:
            if opening >= radius:
                raise ValueError("opening must be smaller than bend radius")
            return radius - opening, 270.0, radius

        def equation(leg: float) -> float:
            return leg - width + bend_width + thickness * sin(2 * atan(radius / leg))

        try:
            leg = brentq(equation, width - bend_width - thickness, width - bend_width)
        except ValueError as exc:  # no sign change: no leg satisfies the geometry
            raise ValueError("Teardrop hem has unexpected incorrect geometry") from exc
        if opening == 0.0:
            theta = atan(radius / leg)
            return leg, 180.0 + 2 * degrees(theta), radius
        if opening == 2 * radius:
            return _hem_parameters(
                HemType.OPEN,
                thickness,
                width - bend_width,
                opening,
                None,
                None,
            )
        theta = atan(
            (leg - sqrt(leg**2 - 2.0 * radius * opening + opening**2)) / opening
        )
        leg_length = opening * (cos(2 * theta) - 1) / sin(2 * theta) + leg
        return leg_length, 180.0 + 2 * degrees(theta), radius

    raise ValueError(f"Unknown hem type {hem_type}")


@overload
def hem(
    edges: Edge | list[Edge] | None = None,
    hem_type: Literal[HemType.FLAT] = HemType.FLAT,
    *,
    width: float,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def hem(
    edges: Edge | list[Edge] | None,
    hem_type: Literal[HemType.OPEN],
    *,
    width: float,
    opening: float,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def hem(
    edges: Edge | list[Edge] | None,
    hem_type: Literal[HemType.TEARDROP],
    *,
    width: float,
    radius: float | None = None,
    opening: float = 0,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def hem(
    edges: Edge | list[Edge] | None,
    hem_type: Literal[HemType.ROLLED],
    *,
    radius: float | None = None,
    roll_angle: float | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


def hem(
    edges: Edge | list[Edge] | None = None,
    hem_type: HemType = HemType.FLAT,
    *,
    width: float | None = None,
    opening: float | None = None,
    radius: float | None = None,
    roll_angle: float | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Create a flat, open, teardrop, or rolled surface hem.

    The selected ``hem_type`` determines which profile parameters apply:

    * ``FLAT`` requires ``width``.
    * ``OPEN`` requires ``width`` and a positive ``opening``.
    * ``TEARDROP`` requires ``width`` and accepts ``radius`` and ``opening``.
    * ``ROLLED`` accepts ``radius`` and ``roll_angle``.

    A flat hem, and an open hem whose ``opening`` is smaller than
    ``2 * MIN_BEND_RADIUS``, folds about an inside radius of ``MIN_BEND_RADIUS``
    (0.001) rather than zero, since two legs lying on one another cannot be
    represented. The fold is a half-cylinder face of that radius on the
    reference shell and a strip twice that wide on the inside of the
    thickened part.

    Args:
        edges: Linear free boundary edge or edges to hem.
        hem_type: Profile of the hem. Defaults to ``FLAT``.
        width: Length of the folded-back leg, for ``FLAT``, ``OPEN`` and
            ``TEARDROP``.
        opening: Gap between the leg and the sheet. Required and positive for
            ``OPEN``; accepted by ``TEARDROP``, where it defaults to 0.
        radius: Inside radius of the curl, for ``TEARDROP`` and ``ROLLED``.
            Defaults to the bend radius in ``sheet_parameters``.
        roll_angle: How far the ``ROLLED`` curl turns, in degrees. Defaults to
            the furthest it can turn before meeting the sheet.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("hem")
    edge_list = list(flatten_sequence(edges))
    validate_inputs(context, "hem", edge_list)

    if not edge_list:
        raise ValueError("hem requires at least one edge")
    if hem_type == HemType.FLAT:
        if width is None:
            raise ValueError("width is required for HemType.FLAT")
        if opening is not None or radius is not None or roll_angle is not None:
            raise ValueError("HemType.FLAT only accepts width")
        profile_opening = 0.0
    elif hem_type == HemType.OPEN:
        if width is None:
            raise ValueError("width is required for HemType.OPEN")
        if opening is None or opening <= 0:
            raise ValueError("a positive opening is required for HemType.OPEN")
        if radius is not None or roll_angle is not None:
            raise ValueError("HemType.OPEN only accepts width and opening")
        profile_opening = opening
    elif hem_type == HemType.TEARDROP:
        if width is None:
            raise ValueError("width is required for HemType.TEARDROP")
        if roll_angle is not None:
            raise ValueError("HemType.TEARDROP doesn't accept roll_angle")
        profile_opening = 0.0 if opening is None else opening
    elif hem_type == HemType.ROLLED:
        if width is not None or opening is not None:
            raise ValueError("HemType.ROLLED only accepts radius and roll_angle")
        profile_opening = 0.0
    else:
        raise ValueError(f"Unknown hem type {hem_type}")

    parameters = _resolve_sheet_parameters(context, sheet_parameters)
    radius = _bend_radius(parameters, radius)

    leg_length, bend_angle, bend_radius = _hem_parameters(
        hem_type,
        parameters.thickness,
        width,
        profile_opening,
        radius,
        roll_angle,
    )
    target = _target_shell(context, edge_list)
    additions, _ = _flange_faces(
        target, edge_list, bend_radius, bend_angle, leg_length, parameters
    )
    return _apply_faces(context, target, additions)


def unfold(
    sheet: Shell | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
    align: Align | tuple[Align, Align] | None = Align.NONE,
) -> UnfoldOutput:
    """Sheet Operation: unfold

    Develop a sheet metal reference shell into its flat pattern on ``Plane.XY``
    - the blank the folded part is cut from.

    The result unpacks as ``flat, face_map = unfold()``: the pattern, and a
    :class:`~sheet_utils.FaceMap` that answers ``face_map[face]`` for any face
    of the pattern with an :class:`~sheet_utils.UnfoldedFace`. A flat's entry
    says which face of the sheet it came from; a bend's adds the angle, the
    inside and neutral radii, the bend line through the middle of its strip
    and whether it folds up, toward +Z, as the blank lies. That is what a
    press brake needs that the outline alone does not say.

    Each bend is developed at its neutral radius, derived from the thickness,
    K-factor and reference surface. The parameters are required, as they are
    by :meth:`~topology.Shell.unfold`, and are taken from an enclosing
    ``BuildSheet`` when there is one.

    The pattern is always built on ``Plane.XY``; ``align`` places it within
    that plane. The default, ``Align.NONE``, leaves it where the development
    put it, which keeps it registered with the source sheet. ``Align.MIN``
    puts the pattern's lower-left corner on the origin, which is usually what
    a nesting or cutting workflow wants.

    Args:
        sheet: reference shell to develop. Defaults to the shell of the active
            ``BuildSheet``.
        sheet_parameters: material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.
        align: align MIN, CENTER or MAX of the pattern within Plane.XY.
            Defaults to Align.NONE.

    Raises:
        ValueError: no sheet Shell to unfold
        ValueError: sheet_parameters is required in Algebra mode
        ValueError: sheet_parameters is supplied by the active BuildSheet

    Returns:
        UnfoldOutput: the flat pattern and the record of its faces
    """
    context: BuildSheet | None = BuildSheet._get_context("unfold")
    validate_inputs(context, "unfold", [sheet] if sheet is not None else None)

    if sheet is None:
        if context is None:
            raise ValueError("unfold requires a sheet Shell")
        sheet = context.sheet_local
    if not isinstance(sheet, Shell):
        raise ValueError("unfold takes a sheet Shell")
    if not sheet.faces():
        raise ValueError("Can't unfold an empty sheet Shell")

    flat, face_map = sheet.unfold(_resolve_sheet_parameters(context, sheet_parameters))
    offset = Location(flat.bounding_box().to_align_offset(align))
    # a move keeps the faces' kernel shapes, so the keys still answer for the
    # moved pattern; only the bend lines have to follow it
    aligned: FaceMap[UnfoldedFace] = FaceMap(
        {
            key: (
                replace(record, bend_line=record.bend_line.moved(offset))
                if record.bend_line is not None
                else record
            )
            for key, record in face_map.items()
        }
    )
    return UnfoldOutput(flat.moved(offset), aligned)


def sheet_shells(
    solid: Solid | Compound, thickness: float | None = None, tolerance: float = 1e-4
) -> tuple[Shell, Shell, float]:
    """Sheet Operation: sheet_shells

    Take a constant-thickness solid apart into its two sheet surfaces and its
    thickness: the way back into the sheet-metal model for a part that arrived
    as a solid, imported or built some other way. Either surface can serve as
    a reference ``Shell``, with ``SheetMetalParameters(thickness=thickness)``
    and the matching ``SheetSurface``, for :func:`unfold` or further sheet
    operations.

    The two surfaces are found as pairs of faces with the sheet between them.
    A bend is two coaxial cylinders side by side whose radii differ by the
    thickness, which nothing else on a sheet-metal part is, so where the part
    has bends they settle the thickness. A flat is two planar faces facing
    away from each other, one behind the other, with the sheet between; the
    faces of the sheet's edges pair the same way across its width, but a
    sheet's faces are far larger than its edge faces, so the distance the
    most face area agrees on is the thickness. The faces of pairs at that
    distance are the surfaces, and sew into the two sides of the sheet.

    A known ``thickness`` is taken as given and none is searched for, which
    settles a part whose own measurements are ambiguous.

    Args:
        solid: the sheet-metal solid, or a ``Part`` holding exactly one solid.
        thickness: the sheet's thickness, when known. Defaults to None, which
            finds it by measurement.
        tolerance: how far a measured distance may be from the thickness, as a
            fraction of it, and still count. Offset surfaces are
            approximations, so the corner faces of a relief can measure a few
            millionths off. Defaults to 1e-4.

    Raises:
        ValueError: the shape holds no single solid, or thickness or
            tolerance is not positive
        ValueError: no pair of faces has the sheet between them
        ValueError: the faces at the thickness do not form exactly two
            surfaces

    Returns:
        tuple[Shell, Shell, float]: the two sheet surfaces, larger area first,
        and the thickness
    """
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    if thickness is not None and thickness <= 0:
        raise ValueError("thickness must be positive")
    solids = solid.solids()
    if len(solids) != 1:
        raise ValueError(f"sheet_shells takes one solid, given {len(solids)}")
    faces = solids[0].faces()

    bends = _bend_pairs(faces)
    flats = _flat_pairs(faces, solids[0].bounding_box().diagonal)
    if not bends and not flats:
        raise ValueError("no pair of faces has a sheet between them")

    def agreed(pairs: list[tuple[Face, Face, float]], weigh: bool) -> float:
        """The distance the pairs agree on, by area or by count"""
        clusters: list[list[tuple[float, float]]] = []
        for _, _, distance in sorted(pairs, key=lambda pair: pair[2]):
            if clusters and distance - clusters[-1][-1][0] <= tolerance * distance:
                clusters[-1].append((distance, 1.0))
            else:
                clusters.append([(distance, 1.0)])
        if weigh:
            by_distance = {round(d, 12): 0.0 for _, _, d in pairs}
            for first, _, distance in pairs:
                by_distance[round(distance, 12)] += first.area_without_holes
            clusters = [
                [(d, by_distance[round(d, 12)]) for d, _ in cluster]
                for cluster in clusters
            ]
        best = max(clusters, key=lambda cluster: sum(w for _, w in cluster))
        return median(d for d, _ in best)

    # bends settle it where there are any: a rolled tube's only planar faces
    # are its ends, whose flats measure its length
    if thickness is None:
        thickness = agreed(bends, weigh=False) if bends else agreed(flats, True)

    sheet_faces: list[Face] = []
    for first, second, distance in bends + flats:
        if abs(distance - thickness) <= tolerance * thickness:
            sheet_faces += [
                face
                for face in (first, second)
                if all(not face.is_same(known) for known in sheet_faces)
            ]
    groups = Face.sew_faces(sheet_faces) if sheet_faces else []
    if len(groups) != 2:
        raise ValueError(
            f"the faces {thickness:g} apart form {len(groups)} surfaces, not "
            "the two sides of a sheet"
        )
    shells = sorted((Shell(group) for group in groups), key=lambda s: -s.area)
    return shells[0], shells[1], thickness


def _bend_pairs(faces: ShapeList[Face]) -> list[tuple[Face, Face, float]]:
    """The two surfaces of each bend, and the distance between them.

    Coaxial cylinders whose spans overlap along the axis: a bend's two
    surfaces sit side by side, where a counterbore's cylinders sit end to end
    and differ by the step rather than the thickness.
    """
    pairs = []
    for first, second in combinations(faces.filter_by(GeomType.CYLINDER), 2):
        # every cylinder has an axis and a radius; the None is for the others
        axis, other = first.axis_of_rotation, second.axis_of_rotation
        assert axis is not None and other is not None
        if not axis.is_coaxial(other):
            continue
        spans = [
            [(Vector(v) - axis.position).dot(axis.direction) for v in face.vertices()]
            for face in (first, second)
        ]
        if min(max(spans[0]), max(spans[1])) - max(min(spans[0]), min(spans[1])) <= 0:
            continue
        assert first.radius is not None and second.radius is not None
        # one cylinder in two faces is no bend either
        if abs(first.radius - second.radius) > TOLERANCE:
            pairs.append((first, second, abs(first.radius - second.radius)))
    return pairs


def _flat_pairs(faces: ShapeList[Face], reach: float) -> list[tuple[Face, Face, float]]:
    """Each planar face with the face behind it, and the distance between.

    The face behind is the nearest planar face facing the other way in the
    face's own shadow, cast into the material as far as the part reaches:
    the first thing the material behind the face meets. Being the face's own
    shadow it takes the holes with it, and it finds the face however far off
    it is, so a face lists once, with what is behind it, though what lies
    further along the shadow past that face may face this way too.
    """
    pairs = []
    planes = faces.filter_by(GeomType.PLANE)
    for face in planes:
        normal = face.normal_at()
        shadow = Solid.extrude(face, -normal * reach)
        behind = [
            (face.distance_to(other), other)
            for other in planes
            if normal.dot(other.normal_at()) <= -1 + TOLERANCE
        ]
        nearest = None
        for distance, other in sorted(behind, key=lambda item: item[0]):
            hit = shadow.intersect(other)
            if hit is not None and hit.faces():
                nearest = (face, other, distance)
                break
        if nearest is not None:
            pairs.append(nearest)
    return pairs


@overload
def corner_relief(
    vertices: Vertex | list[Vertex] | None = None,
    relief_type: Literal[ReliefType.ROUND] = ReliefType.ROUND,
    *,
    radius: float,
    offset: float = 0,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def corner_relief(
    vertices: Vertex | list[Vertex] | None,
    relief_type: Literal[ReliefType.SQUARE],
    *,
    size: float,
    offset: float = 0,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def corner_relief(
    vertices: Vertex | list[Vertex] | None,
    relief_type: Literal[ReliefType.OBROUND],
    *,
    length: float,
    width: float,
    offset: float = 0,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def corner_relief(
    vertices: Vertex | list[Vertex] | None,
    relief_type: Literal[ReliefType.CONSTANT_WIDTH],
    *,
    depth: float,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


def corner_relief(
    vertices: Vertex | list[Vertex] | None = None,
    relief_type: ReliefType = ReliefType.ROUND,
    *,
    radius: float | None = None,
    size: float | None = None,
    length: float | None = None,
    width: float | None = None,
    depth: float | None = None,
    offset: float = 0,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Cut corner relief where two bends meet.

    Each selected vertex must be a corner of a planar face with a bend on both
    sides of it. The relief opens that corner so the two flanges do not collide
    when the sheet is formed.

    The selected ``relief_type`` determines which parameters apply:

    * ``ROUND`` requires ``radius``.
    * ``SQUARE`` requires ``size``.
    * ``OBROUND`` requires ``length`` and ``width``.
    * ``CONSTANT_WIDTH`` requires ``depth``. Its width is measured from the
      part - it is the gap the flanges already leave - so that the separation
      carries on unchanged through the relief. It is only defined where the two
      flange edges are parallel and apart. Where flanges closed over the
      corner with a negative ``gaps`` cross the line of the relief, what it
      cuts free of them is dropped, as it would fall from the blank.

    The first three are cut in the flat pattern and keep their shape on the
    developed blank: one wide enough to pass through a bend carries on into
    the flange beyond it, as it would on the blank. ``CONSTANT_WIDTH`` is
    defined by the formed part instead.

    Those three are centred on the corner. ``offset`` moves the centre along
    the corner's miter line, the bisector of the two bends, by a distance
    measured on the blank: outward, between the flanges, when positive and
    into the base when negative. That places a narrow relief anywhere along
    the cut between two flanges closed over the corner with a negative
    ``gaps``. A relief moved clear of the corner leaves the corner vertex
    where it is.

    Args:
        vertices: Corner vertex or vertices to relieve.
        relief_type: Shape of the relief. Defaults to ``ROUND``.
        radius: Circle radius for ``ROUND``.
        size: Side length for ``SQUARE``.
        length: Overall length along the diagonal for ``OBROUND``.
        width: Slot width for ``OBROUND``.
        depth: Distance the relief reaches into the sheet for
            ``CONSTANT_WIDTH``.
        offset: Distance on the blank from the corner to the centre of a
            ``ROUND``, ``SQUARE`` or ``OBROUND`` relief, along the miter line.
            Positive is outward, between the flanges. Defaults to 0, centred
            on the corner.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode - a
            relief is laid out on the blank, so its shape depends on where the
            neutral axis lies.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("corner_relief")
    # flatten_sequence(None) yields [None], so drop those before counting
    vertex_list = [
        vertex for vertex in flatten_sequence(vertices) if vertex is not None
    ]
    validate_inputs(context, "corner_relief", vertex_list)

    if not vertex_list:
        raise ValueError("corner_relief requires at least one vertex")
    if not all(isinstance(vertex, Vertex) for vertex in vertex_list):
        raise ValueError("corner_relief takes only Vertices")

    parameters = _resolve_sheet_parameters(context, sheet_parameters)
    supplied = {
        "radius": radius,
        "size": size,
        "length": length,
        "width": width,
        "depth": depth,
    }
    required = {
        ReliefType.ROUND: ("radius",),
        ReliefType.SQUARE: ("size",),
        ReliefType.OBROUND: ("length", "width"),
        ReliefType.CONSTANT_WIDTH: ("depth",),
    }[relief_type]

    def measurement(name: str) -> float:
        """The named parameter, checked as supplied and positive."""
        value = supplied[name]
        if value is None:
            raise ValueError(f"{name} is required for {relief_type}")
        if value <= 0:
            raise ValueError(f"{name} must be positive")
        return value

    values = {name: measurement(name) for name in required}
    _reject_unwanted_relief_keywords(relief_type, supplied, required)
    if not isinstance(offset, (int, float)):
        raise ValueError("offset must be a number")
    if offset != 0 and relief_type is ReliefType.CONSTANT_WIDTH:
        raise ValueError(
            f"{relief_type} does not accept offset - it carries the gap between "
            "the flanges through the corner, so there is no centre to move"
        )

    profile: Face | None = None
    reach = 0.0
    if relief_type is ReliefType.ROUND:
        profile = _round_relief_profile(values["radius"])
    elif relief_type is ReliefType.SQUARE:
        profile = _square_relief_profile(values["size"])
    elif relief_type is ReliefType.OBROUND:
        if values["width"] >= values["length"]:
            raise ValueError("length must exceed width")
        profile = _obround_relief_profile(values["length"], values["width"])
    else:
        reach = values["depth"]

    # a fresh wrapper, so the record the reliefs chain up starts from this sheet
    target = Shell(
        _owning_shell(context, vertex_list, "corner_relief vertices").wrapped
    )
    for vertex in vertex_list:
        target = _cut_corner_relief(
            target, vertex, relief_type, profile, reach, parameters, offset
        )
    return _publish(context, target)


def _cut_corner_relief(
    shell: Shell,
    vertex: Vertex,
    relief_type: ReliefType,
    profile: Face | None,
    depth: float,
    parameters: SheetMetalParameters,
    offset: float = 0.0,
) -> Shell:
    """Cut one corner, by whichever route the relief type is defined in."""
    corner = Vector(vertex)
    touching = [
        face
        for face in shell.faces()
        if face.geom_type == GeomType.PLANE and face.distance_to(corner) < TOLERANCE
    ]
    if not touching:
        raise ValueError("corner_relief vertices must be a corner of a planar face")
    base = max(touching, key=lambda face: face.area)
    at = _corner_at(shell, base, corner, parameters)

    if relief_type is ReliefType.CONSTANT_WIDTH:
        cutter = _constant_width_cutter(shell, at, depth)
        cut = shell.cut(cutter)
        if isinstance(cut, Shell):
            result = cut
        else:
            # Flanges closed over the corner with a negative gap cross the
            # line of the relief, and the slot cuts free what lies beyond it.
            # That falls out of the blank as it is cut, so only the piece
            # the base is part of is kept
            far = max(base.vertices(), key=lambda v: (Vector(v) - corner).length)
            result = min(cut.shells(), key=lambda piece: piece.distance_to(far))
    elif profile is not None:
        if offset:
            # the corner's flat axes are the miter line turned 45 degrees each
            # way, whatever angle the corner makes, so the miter is always
            # their diagonal and a step along it is the same in x and y
            step = offset / sqrt(2)
            profile = profile.translate((step, step, 0))
        result = _replace_relief_faces(
            shell, _trim_faces(at.frames + at.flanges, profile)
        )
    else:
        raise ValueError(f"no profile built for {relief_type}")

    _check_corner_detached(shell, result, corner, offset == 0)
    return result


def corner_fill(
    edges: Edge | list[Edge] | None = None,
    gap: float | None = None,
) -> Shell:
    """Close the open corner between two flanges built up beside each other.

    Two flanges off neighbouring edges of a face meet at its corner, and a
    negative ``gaps`` closes them there. Whatever is built on from their rims -
    a jog, a second flange - is no wider than the wall it comes from, so where
    it steps outward the corner opens again, and a gap on the jog cannot close
    it: the opening is nothing at the first bend and widens across the step.
    ``corner_fill`` widens each side into the opening until the two meet,
    ``gap`` apart.

    Select the two free ends that face each other across the corner, one on
    each side: the ends of the topmost flats to close, which are among the
    sheet's ``rims()``. Any number of corners can be filled at once, and the
    edges are paired by the corner they face each other across. Each side is
    followed from its edge down through its bends to the flanges that come off
    a common face. Every flat and bend above those two flanges is filled; the
    flanges themselves, and the bends they fold from, are left as they are.
    The two sides must be built of the same sequence of flats and bends.

    Walls - flats in different planes - are each run up to the line their
    planes meet on. Flats in one plane, as the steps of two jogs are, meet on
    the line from the corner their inner fold lines make to the corner their
    outer ones make, so steps of different widths meet on a diagonal that is
    not at 45 degrees. A bend ends on the plane through the ends of the flats
    either side of it. Every face only grows within its own surface, so the
    sheet unfolds as before, and the two sides lie apart on the blank.

    Args:
        edges: The free ends of the flats to close, two for each corner.
        gap: Clearance left between the two sides, measured across the cut.
            Defaults to the gap the part already has: the distance between the
            ends of the two flanges the sides are built on, which then carries
            on unchanged up to the selected edges.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("corner_fill")
    edge_list = [edge for edge in flatten_sequence(edges) if edge is not None]
    validate_inputs(context, "corner_fill", edge_list)

    if not edge_list:
        raise ValueError("corner_fill requires at least one pair of edges")
    if not all(isinstance(edge, Edge) for edge in edge_list):
        raise ValueError("corner_fill takes only Edges")
    if gap is not None and (not isinstance(gap, (int, float)) or gap <= 0):
        raise ValueError(
            "gap must be positive - sides that touch are sewn together and the "
            "sheet can no longer be unfolded"
        )

    # a fresh wrapper, so the record of the rebuilt faces starts from this sheet
    target = Shell(_owning_shell(context, edge_list, "corner_fill edges").wrapped)
    runs = [_fill_runs(target, edge) for edge in edge_list]
    corners: list[tuple[_FillSide, _FillSide]] = []
    paired = [0] * len(edge_list)
    for first, second in combinations(range(len(edge_list)), 2):
        corner = _fill_corner(
            target, (edge_list[first], runs[first]), (edge_list[second], runs[second])
        )
        if corner is not None:
            corners.append(corner)
            paired[first] += 1
            paired[second] += 1
    if any(count != 1 for count in paired):
        raise ValueError(
            "each corner_fill edge must face exactly one other across an open "
            "corner - the two are the ends of flats built up, through the same "
            "sequence of bends, from flanges off neighbouring edges of one face"
        )

    # every face is rebuilt once, however many of its ends are filled: a wall
    # between two corners grows at both
    reach = target.bounding_box().diagonal
    grown: list[tuple[Face, list[tuple[Edge, Vector]], list[tuple[Vector, Vector]]]]
    grown = []
    for sides in corners:
        for face, end, out, point, normal in _fill_cuts(*sides, gap):
            entry = next((item for item in grown if item[0].is_same(face)), None)
            if entry is None:
                entry = (face, [], [])
                grown.append(entry)
            entry[1].append((end, out))
            entry[2].append((point, normal))

    replacements: dict[Face, Face] = {}
    for face, ends, cuts in grown:
        filled = _fill_grow(face, ends, reach)
        for point, normal in cuts:
            kept = _fold_pieces(filled, point, normal, False)
            if len(kept) != 1:
                raise ValueError("the fill cuts a face of the corner into pieces")
            filled = kept[0]
        replacements[face] = _orient_face(filled, face.normal_at(face.center()))
    return _publish(context, _replace_relief_faces(target, replacements))


@dataclass(frozen=True)
class _FillSide:
    """One side of a corner to fill: a flange and what is built up from it.

    The faces run from the selected flat down, flat and bend by turns, to the
    bend the flange folds from, so the last two are that flange and its bend -
    which are left alone - and everything before them is filled.
    """

    faces: list[Face]
    ends: list[Edge]  # each face's free end at the corner
    folds: list[Edge]  # the fold line between each face and the next
    out: Vector  # along the fold lines, out of the ends at the corner


def _fill_runs(shell: Shell, edge: Edge) -> list[list[Face]]:
    """The runs of flats and bends a free edge of a flat may be the end of.

    One for each bend of the flat: from the flat through the bend and on, flat
    and bend by turns across fold lines parallel to the first, for as far as
    that goes. Which run a corner uses, and where on it the corner's common
    face lies, is settled by the run on the other side of the corner.
    """
    beside = _neighbours(edge, shell)
    if len(beside) != 1 or beside[0].geom_type != GeomType.PLANE:
        raise ValueError(
            "corner_fill edges must be free edges of flats - select them from "
            "the sheet's rims()"
        )
    runs = []
    for fold in beside[0].edges().filter_by(GeomType.LINE):
        along = fold.tangent_at()
        run = [beside[0]]
        onward = _neighbours(fold, shell, GeomType.CYLINDER)
        while onward:
            run.append(onward[0])
            onward = [
                face
                for line in run[-1].edges().filter_by(GeomType.LINE)
                if line.tangent_at().cross(along).length < TOLERANCE
                for face in _neighbours(line, shell)
                if face.geom_type != run[-1].geom_type
                and not any(face.is_same(seen) for seen in run)
            ]
        if len(run) > 1:
            runs.append(run)
    return runs


def _fill_corner(
    shell: Shell,
    first: tuple[Edge, list[list[Face]]],
    second: tuple[Edge, list[list[Face]]],
) -> tuple[_FillSide, _FillSide] | None:
    """The two sides of the corner a pair of edges face each other across.

    None where they do not: the runs they end must reach a common face after
    the same number of bends, with something above the flanges off that face
    to fill, and each side has to be heading for the other's flange.
    """
    for run, other_run in ((a, b) for a in first[1] for b in second[1]):
        shared = next(
            (
                index
                for index, (face, other) in enumerate(zip(run, other_run))
                if face.is_same(other)
            ),
            None,
        )
        if shared is None or shared < 4:
            continue
        sides: list[_FillSide] = []
        for edge, faces in ((first[0], run[:shared]), (second[0], other_run[:shared])):
            folds = [
                next(
                    line
                    for line in upper.edges().filter_by(GeomType.LINE)
                    if any(line.is_same(other) for other in lower.edges())
                )
                for upper, lower in zip(faces, faces[1:])
            ]
            along = folds[0].tangent_at()
            if (
                edge.geom_type == GeomType.LINE
                and edge.tangent_at().cross(along).length < TOLERANCE
            ):
                continue  # a rim along the fold lines is not an end
            reach = (edge.position_at(0.5) - faces[0].center()).dot(along)
            out = along if reach > 0 else -along
            ends = [edge]
            for face in faces[1:]:
                free = [
                    candidate
                    for candidate in face.edges()
                    if len(_neighbours(candidate, shell)) == 1
                    and not (
                        candidate.geom_type == GeomType.LINE
                        and candidate.tangent_at().cross(along).length < TOLERANCE
                    )
                ]
                if free:
                    ends.append(ShapeList(free).sort_by(Axis((0, 0, 0), out))[-1])
            if len(ends) == len(faces):
                sides.append(_FillSide(faces, ends, folds, out))
        if len(sides) != 2:
            continue
        # each side's end has to be short of the other side's flange, and on
        # its way to it: the far ends of the same two walls are not
        for side, other_side in ((sides[0], sides[1]), (sides[1], sides[0])):
            wall = other_side.faces[-2]
            normal = wall.normal_at(wall.center())
            closing = side.out.dot(normal)
            start = side.ends[0].position_at(0.5)
            if (
                abs(closing) < TOLERANCE
                or (wall.center() - start).dot(normal) / closing < -TOLERANCE
            ):
                break
        else:
            return sides[0], sides[1]
    return None


def _fill_cuts(
    first: _FillSide, second: _FillSide, gap: float | None
) -> list[tuple[Face, Edge, Vector, Vector, Vector]]:
    """Where each face of a corner's two sides is to end once it is filled.

    For every face to fill: the face, its free end and the direction to grow
    it in, and the plane to cut it back to - a point on it and its normal,
    which points off the part.

    The flats are settled first, in pairs across the corner. Two in different
    planes each stop short of the line the planes meet on, by as much as puts
    their ends ``gap`` apart; two in one plane stop half of ``gap`` either
    side of the line joining the corners their fold lines make. A bend then
    ends on the plane through where the flats either side of it end on its
    two fold lines, square to the face the flanges come off, so the faces of
    a side stay joined along the whole of each fold line.
    """
    sides = (first, second)
    if gap is None:
        walls = [side.ends[-2] for side in sides]
        if (
            any(wall.geom_type != GeomType.LINE for wall in walls)
            or walls[0].tangent_at().cross(walls[1].tangent_at()).length > TOLERANCE
        ):
            raise ValueError(
                "the ends of the flanges this corner is built on are not parallel, "
                "so they leave no single gap to carry on - give a gap"
            )
        gap = walls[0].distance_to(walls[1])
        if gap < TOLERANCE:
            raise ValueError(
                "the flanges this corner is built on touch, so they leave no gap "
                "to carry on - give a gap"
            )
    count = len(first.faces) - 2
    upright = first.out.cross(second.out).normalized()

    def line(edge: Edge) -> Axis:
        return Axis(edge.position_at(0), edge.tangent_at())

    def meeting(one: Axis, other: Axis) -> Vector:
        point = one.intersect(other)
        if not isinstance(point, Vector):
            raise ValueError(
                "the fold lines either side of the corner do not meet - the two "
                "sides have to step through the same heights to be filled up to "
                "each other"
            )
        return point

    def far_rim(side: _FillSide) -> Axis:
        """The long edge of a side's top flat furthest from its fold line."""
        start, along = side.folds[0].position_at(0), side.folds[0].tangent_at()
        return line(
            max(
                (
                    edge
                    for edge in side.faces[0].edges().filter_by(GeomType.LINE)
                    if edge.tangent_at().cross(along).length < TOLERANCE
                ),
                key=lambda edge: (edge.position_at(0) - start).cross(along).length,
            )
        )

    # Fold line by fold line the two sides have to come to the same corner,
    # or a face of one would be filled up to a face it never reaches
    joints = [
        meeting(line(fold), line(other))
        for fold, other in zip(first.folds[:count], second.folds[:count])
    ]
    # each flat's new end: a point on it, its heading, and the way off the flat
    ends: tuple[dict[int, tuple[Vector, Vector, Vector]], ...] = ({}, {})
    for level in range(0, count, 2):
        flats = [side.faces[level] for side in sides]
        normals = [flat.normal_at(flat.center()) for flat in flats]
        ridge = normals[0].cross(normals[1])
        if ridge.length > TOLERANCE:
            heading = ridge.normalized()
            into = [
                heading.cross(normal)
                * (1 if heading.cross(normal).dot(out) < 0 else -1)
                for normal, out in zip(normals, (first.out, second.out))
            ]
            back = gap / (into[0] - into[1]).length
            for index in (0, 1):
                ends[index][level] = (
                    joints[level] + into[index] * back,
                    heading,
                    -into[index],
                )
            continue
        if abs((flats[1].center() - flats[0].center()).dot(normals[0])) > TOLERANCE:
            raise ValueError(
                "two flats facing each other across the corner are parallel but "
                "not in one plane, so there is no line for them to meet on"
            )
        inner = joints[level]
        outer = joints[level - 1] if level else meeting(far_rim(first), far_rim(second))
        if (outer - inner).length < TOLERANCE:
            raise ValueError("the flats to fill have no width at the corner")
        heading = (outer - inner).normalized()
        for index, side in enumerate(sides):
            across = heading.cross(normals[index])
            if across.dot(side.out) < 0:
                across = -across
            ends[index][level] = (inner - across * gap / 2, heading, across)

    def crossing(index: int, level: int, fold: Edge) -> Vector:
        """Where a flat's new end crosses one of its fold lines."""
        point, heading, _ = ends[index][level]
        return meeting(Axis(point, heading), line(fold))

    cuts: list[tuple[Face, Edge, Vector, Vector, Vector]] = []
    for index, side in enumerate(sides):
        for level in range(count):
            if level % 2 == 0:
                point, _, across = ends[index][level]
                cuts.append(
                    (side.faces[level], side.ends[level], side.out, point, across)
                )
                continue
            high = crossing(index, level - 1, side.folds[level - 1])
            if level + 1 < count:
                low = crossing(index, level + 1, side.folds[level])
            else:  # the flange below is not filled, so the bend starts at its end
                low = max(
                    (side.folds[level].position_at(end) for end in (0, 1)),
                    key=side.out.dot,
                )
            normal = (high - low).cross(upright)
            if normal.length < TOLERANCE:
                raise ValueError(
                    "a bend of the corner folds straight back over itself, so "
                    "there is no plane to end it on"
                )
            normal = normal.normalized() * (1 if normal.dot(side.out) > 0 else -1)
            cuts.append((side.faces[level], side.ends[level], side.out, low, normal))
    return cuts


def _fill_grow(face: Face, ends: list[tuple[Edge, Vector]], reach: float) -> Face:
    """A flat or bend carried on past some of its ends, within its own surface.

    Each end is given with the direction to carry it in, along the fold lines,
    and is swept ``reach`` that way: a flat's in its plane, and a bend's in
    its development, where along the fold lines is along the cylinder's axis
    and the swept end joins the bend by a planar boolean before the whole goes
    back onto the cylinder.
    """
    if face.geom_type == GeomType.PLANE:
        normal = face.normal_at(face.center())
        added = [
            _orient_face(Face.extrude(end, out * reach), normal) for end, out in ends
        ]
        pieces = _planar_pieces(face.fuse(*added))
    else:
        developed, edge_map = face.uv_face_with_map
        upward = developed.normal_at(developed.center())
        added = []
        for end, out in ends:
            flat_end = next(
                image for source, image in edge_map.values() if source.is_same(end)
            )
            u_value, v_value = face.param_at_point(
                end.position_at(0.5), normalize=False
            )
            rate = face.derivative_at(u_value, v_value, 0, 1, normalize=False)
            step = reach * out.dot(rate) / rate.dot(rate)
            added.append(
                _orient_face(Face.extrude(flat_end, Vector(0, step, 0)), upward)
            )
        pieces = [
            _onto_surface(face, piece) for piece in _faces_of(developed.fuse(*added))
        ]
    if len(pieces) != 1:
        raise ValueError("a face of the corner could not be carried on past its end")
    return pieces[0]


@overload
def bend_relief(
    bends: Face | list[Face] | None = None,
    relief_type: Literal[ReliefType.ROUND] = ReliefType.ROUND,
    *,
    radius: float | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


@overload
def bend_relief(
    bends: Face | list[Face] | None,
    relief_type: Literal[ReliefType.SQUARE, ReliefType.OBROUND],
    *,
    depth: float | None = None,
    width: float | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell: ...


def bend_relief(
    bends: Face | list[Face] | None = None,
    relief_type: ReliefType = ReliefType.ROUND,
    *,
    radius: float | None = None,
    depth: float | None = None,
    width: float | None = None,
    sheet_parameters: SheetMetalParameters | None = None,
) -> Shell:
    """Cut relief where a bend ends inside the sheet.

    A bend that stops short of the edge of the blank leaves a corner where the
    sheet has to fold on one side of the fold line and stay flat on the other,
    which tears when it is formed. The relief notches the face the material
    carries on into, so the fold line ends on a free edge instead. Both ends of
    every selected bend are relieved; an end that already runs to the edge of
    the blank needs nothing and is left alone, so a selection may be used as a
    filter.

    Sizes left out follow the usual shop rule, measured from the fold line: the
    relief reaches the bend radius plus one thickness into the sheet and is one
    thickness wide.

    The selected ``relief_type`` determines which parameters apply:

    * ``ROUND`` accepts ``radius``. It is a hole centred on the end of the fold
      line, so it shortens the bend as well as notching the sheet beside it,
      and its radius has to fit the sheet left past the bend end. It defaults
      to one thickness rather than to the reach the notches use.
    * ``SQUARE`` and ``OBROUND`` accept ``depth`` and ``width``. Both cut only
      into the face beside the bend and differ in whether the far end is
      square-cornered or rounded.

    ``CONSTANT_WIDTH`` continues the gap two flanges leave and so is only
    defined where two of them meet - see ``corner_relief``.

    Args:
        bends: Cylindrical bend face or faces to relieve.
        relief_type: Shape of the relief. Defaults to ``ROUND``.
        radius: Hole radius for ``ROUND``. Defaults to one thickness.
        depth: How far past the fold line the relief reaches, for ``SQUARE``
            and ``OBROUND``. Defaults to the bend radius plus one thickness.
        width: Width along the fold line, for ``SQUARE`` and ``OBROUND``.
            Defaults to one thickness.
        sheet_parameters: Material and reference-surface parameters. Required
            in Algebra mode and supplied by ``BuildSheet`` in Builder mode.

    Returns:
        Shell: The updated reference Shell.
    """
    context: BuildSheet | None = BuildSheet._get_context("bend_relief")
    # flatten_sequence(None) yields [None], so drop those before counting
    bend_list = [bend for bend in flatten_sequence(bends) if bend is not None]
    validate_inputs(context, "bend_relief", bend_list)

    if not bend_list:
        raise ValueError("bend_relief requires at least one bend face")
    if not all(isinstance(bend, Face) for bend in bend_list):
        raise ValueError("bend_relief takes only Faces")
    if any(bend.geom_type != GeomType.CYLINDER for bend in bend_list):
        raise ValueError("bend_relief takes only cylindrical bend faces")

    supplied = {"radius": radius, "depth": depth, "width": width}
    required = {
        ReliefType.ROUND: ("radius",),
        ReliefType.SQUARE: ("depth", "width"),
        ReliefType.OBROUND: ("depth", "width"),
    }.get(relief_type)
    if required is None:
        raise ValueError(
            f"{relief_type} is only defined where two flanges meet - "
            "use corner_relief"
        )
    _reject_unwanted_relief_keywords(relief_type, supplied, required)
    for name in required:
        value = supplied[name]
        if value is not None and value <= 0:
            raise ValueError(f"{name} must be positive")

    parameters = _resolve_sheet_parameters(context, sheet_parameters)

    target = _owning_shell(context, bend_list, "bend_relief faces")
    # every end is measured on the shell as given, before any of the cuts move
    # the faces around
    plans = []
    values: dict[str, float]
    for cylinder in bend_list:
        for point, away, bend_radius in _bend_ends(cylinder, target):
            values = {}
            for name in required:
                given = supplied[name]
                values[name] = (
                    given
                    if given is not None
                    else _relief_default(name, bend_radius, parameters)
                )
            if (
                relief_type is ReliefType.OBROUND
                and values["depth"] <= values["width"] / 2
            ):
                raise ValueError("depth must exceed half the width")
            plans.append((point, away, values))

    # a fresh wrapper, so the record the reliefs chain up starts from this sheet
    target = Shell(target.wrapped)
    for point, away, values in plans:
        target = _cut_bend_relief(target, point, away, relief_type, values, parameters)
    return _publish(context, target)


# ---------------------------------------------------------------------------
# corner relief
#
# A relief is cut in the flat blank before forming, so its boundary is a curve
# that was a circle, slot or rectangle when the sheet was flat. A prismatic 3D
# cutter cannot reproduce that curve once the profile reaches a bend: past the
# bend tangent it runs parallel to the wall and slices a channel instead of a
# hole. These helpers cut in the developed pattern instead, trimming each
# affected face inside its own UV domain. Every sheet face is planar or
# cylindrical, so each has an isometric development and the map from
# flat-pattern coordinates to a face's UV domain is affine; an affine image of
# a circle is a conic, so profiles stay exact - no BSpline approximation.
#
# Flat-pattern coordinates at a corner put the origin on the corner vertex,
# with x measuring the distance past one bend's tangent line and y past the
# other. Which part of the profile lands on which face is not worked out from
# those coordinates: the profile is clipped against each face's own boundary,
# so a bend held back by a flange gap, mitered, or wrapped around a hole
# corner gets exactly the part of the profile that lies on it.
#
# CONSTANT_WIDTH is the exception and is cut in 3D - see
# _constant_width_cutter for why.
# ---------------------------------------------------------------------------


def _negligible_area(shape: Shape) -> float:
    """The most area a strip thinner than TOLERANCE can cover on ``shape``.

    A TOLERANCE-wide band along every edge. A face whose area is below its
    own band is a sliver, and an area taken off a shape that is below the
    shape's band is nothing a boolean has to be trusted about.
    """
    return TOLERANCE * sum(edge.length for edge in shape.edges())


def _affine_frame(
    face: Face,
    origin: Vector,
    axes: tuple[Vector, Vector],
    scales: tuple[float, float] = (1.0, 1.0),
    origin_at: tuple[float, float] = (0.0, 0.0),
) -> UVFrame:
    """The flat frame of a planar or cylindrical face whose flat point (x, y)
    lies at ``origin + axes[0] * (x - origin_at[0]) + axes[1] * (y - origin_at[1])``,
    as far as the face is flat.

    Both surfaces develop affinely: a flat direction's rate of change of a
    parameter is its component along that parameter's derivative over the
    derivative's squared length, the same everywhere on the face. A flat axis
    that runs into a bend is measured on the blank, so it is scaled by the
    surface radius over the neutral one. ``origin_at`` is where ``origin``
    sits on the blank, for a face that starts some way from the flat origin,
    such as the flange past a bend.
    """
    u0, v0 = face.param_at_point(origin, normalize=False)
    d_u = face.derivative_at(u0, v0, 1, 0, normalize=False)
    d_v = face.derivative_at(u0, v0, 0, 1, normalize=False)
    d_u, d_v = d_u / d_u.dot(d_u), d_v / d_v.dot(d_v)
    rates = [
        (axis.dot(d_u) * scale, axis.dot(d_v) * scale)
        for axis, scale in zip(axes, scales)
    ]
    u0 -= rates[0][0] * origin_at[0] + rates[1][0] * origin_at[1]
    v0 -= rates[0][1] * origin_at[0] + rates[1][1] * origin_at[1]
    return UVFrame(
        face,
        Matrix(
            [
                [rates[0][0], rates[1][0], 0.0, u0],
                [rates[0][1], rates[1][1], 0.0, v0],
                [0.0, 0.0, 1.0, 0.0],
            ]
        ),
    )


def _corner_frames(
    shell: Shell, base: Face, corner: Vector, parameters: SheetMetalParameters
) -> tuple[list[UVFrame], list[UVFrame], list[Vector], bool]:
    """Flat frames for the faces meeting at one corner of a planar face.

    All share one flat coordinate system, that of the blank, with its origin
    at ``corner``. Its axes are square to each other and lie either side of
    the corner's miter line, the bisector of the two bends, which is the
    diagonal ``x = y``. At a square corner ``x`` runs straight into one bend
    and ``y`` into the other; at any other corner each leans toward the
    miter by the same amount, so a profile keeps its shape and stays
    symmetric about the miter.

    Returns the base's frame followed by the two bends', then the frames of
    the flanges past the bends - each starting where its bend's blank width
    ends, so a relief wide enough to pass through a bend carries on into the
    flat beyond it as it would on the blank - the 3D directions into the two
    bends, and whether the sheet wraps around the corner rather than
    stopping at it.
    """
    # The two bends whose tangent lines cross at this corner. They are found
    # by line rather than by adjacency, because a flange gap pulls a bend back
    # from the corner without moving the line it folds about - the corner is
    # still where the two fold lines meet.
    touching = []
    for edge in base.edges():
        bends = [
            f
            for f in _neighbours(edge, shell, GeomType.CYLINDER)
            if not f.is_same(base)
        ]
        if not bends:
            continue
        start = edge.position_at(0)
        along = edge.tangent_at()
        offset = corner - start
        if (offset - along * offset.dot(along)).length > TOLERANCE:
            continue  # the corner is not on this fold line
        touching.append((edge, bends[0]))
    if len(touching) != 2:
        raise ValueError(
            f"{len(touching)} fold line(s) pass through this corner, expected 2"
        )

    # each bend unrolls perpendicular to its own tangent line, away from the
    # base. The flat axes are the miter line turned 45 degrees each way, which
    # at a square corner are those two directions themselves
    axis_dir = [_fold_outward(base, edge).normalized() for edge, _ in touching]
    bisector = (axis_dir[0] + axis_dir[1]).normalized()
    square = (axis_dir[0] - axis_dir[1]).normalized()
    flat_axes = ((bisector + square) / sqrt(2), (bisector - square) / sqrt(2))
    frames = [_affine_frame(base, corner, flat_axes)]
    flanges = []
    for (edge, cylinder), outward in zip(touching, axis_dir):
        # measured on the neutral axis, so the flat coordinates are those of
        # the blank rather than of the reference surface: what a flat axis
        # has across the fold line shrinks onto the bend, and what it has
        # along the line does not
        radius = cylinder.radius
        if radius is None:
            raise ValueError("relief expects a cylindrical bend face")
        rolling = neutral_radius(radius, parameters, is_positive_bend(cylinder.wrapped))
        along = edge.tangent_at()
        shrink = radius / rolling
        on_bend = (
            along * flat_axes[0].dot(along)
            + outward * flat_axes[0].dot(outward) * shrink,
            along * flat_axes[1].dot(along)
            + outward * flat_axes[1].dot(outward) * shrink,
        )
        frames.append(_affine_frame(cylinder, corner, on_bend))
        flange_frame = _flange_frame(
            shell, base, edge, cylinder, corner, outward, flat_axes, rolling
        )
        if flange_frame is not None:
            flanges.append(flange_frame)
    return frames, flanges, axis_dir, _corner_is_concave(base, corner, axis_dir)


def _flange_frame(
    shell: Shell,
    base: Face,
    fold: Edge,
    cylinder: Face,
    corner: Vector,
    outward: Vector,
    flat_axes: tuple[Vector, Vector],
    rolling: float,
) -> UVFrame | None:
    """The flat frame of the flange past a bend, in the corner's coordinates.

    On the blank the flange starts one bend width - the neutral radius times
    the bend angle - past the fold line, so its frame places the corner's
    image on its own fold line that far across the fold, along ``outward``.
    Past it, what a flat axis has across the fold line runs into the flange
    and what it has along the line runs along it. None where nothing planar
    follows the bend.
    """
    along = fold.tangent_at()
    far = None
    for candidate in cylinder.edges():
        if candidate.geom_type != GeomType.LINE:
            continue
        if abs(candidate.tangent_at().dot(along)) < 1 - TOLERANCE:
            continue
        planes = [
            f
            for f in _neighbours(candidate, shell, GeomType.PLANE)
            if not f.is_same(base)
        ]
        if planes:
            far = (candidate, planes[0])
            break
    if far is None:
        return None
    far_edge, flat = far
    u_min, u_max, _, _ = cylinder._uv_bounds()
    width = rolling * (u_max - u_min)
    start = far_edge.position_at(0)
    offset = corner - start
    origin = start + along * offset.dot(along)
    into = -_fold_outward(flat, far_edge)
    axes = (
        along * flat_axes[0].dot(along) + into * flat_axes[0].dot(outward),
        along * flat_axes[1].dot(along) + into * flat_axes[1].dot(outward),
    )
    origin_at = (width * outward.dot(flat_axes[0]), width * outward.dot(flat_axes[1]))
    return _affine_frame(flat, origin, axes, origin_at=origin_at)


def _corner_is_concave(base: Face, corner: Vector, axis_dir: list) -> bool:
    """Does the sheet wrap around this corner rather than stop at it?

    Told apart by the quadrant past one fold line but not the other. At a
    corner the sheet stops at, that quadrant holds a bend; at one it wraps
    around, the sheet is still there and both bends unroll into the quadrant
    past both lines instead.
    """
    step = max(min(direction.length for direction in axis_dir) * 1e-5, 1e-5)
    return base.is_inside(corner + (axis_dir[0] - axis_dir[1]) * step)


# --------------------------------------------------------------------------
# trimming
#
# A profile is cut out of each face it crosses in that face's parameter
# space: the face is laid out on the uv plane, the profile's exact image is
# taken out of it there by a planar boolean, and what is left is written back
# onto the surface with its outline as its pcurves. Nothing is intersected in
# 3D, and the topology is settled before any 3D curve is approximated.
# --------------------------------------------------------------------------


def _trim_face(frame: UVFrame, profile: Face) -> Face | None:
    """A flat profile cut out of the frame's face, or None where it misses.

    Raises:
        ValueError: the cut separates part of the face from the rest
    """
    developed = frame.face.uv_face
    pieces = list(_faces_of(developed.cut(frame.lift(profile))))
    if len(pieces) > 1:
        raise ValueError("the cut separates part of the face from the rest")
    if not pieces or abs(pieces[0].area - developed.area) < _negligible_area(developed):
        return None
    return _onto_surface(frame.face, pieces[0])


def _trim_faces(frames: list[UVFrame], profile: Face) -> dict[Face, Face]:
    """Cut a profile into every face it crosses, as ``{face: trimmed face}``."""
    trimmed = {}
    for frame in frames:
        result = _trim_face(frame, profile)
        if result is not None:
            trimmed[frame.face] = result
    return trimmed


# --------------------------------------------------------------------------
# guards
# --------------------------------------------------------------------------


def _check_corner_detached(
    before: Shell, after: Shell, corner: Vector, centred: bool = True
) -> None:
    """A corner relief must remove the corner.

    A profile closed at or before the corner still cuts faithfully - it takes
    a lens off an edge - but leaves the corner vertex in place. One moved
    along the miter line is not ``centred`` and may leave the corner behind
    it on purpose; it still has to remove something.
    """
    if centred and any(
        (Vector(v) - corner).length < TOLERANCE for v in after.vertices()
    ):
        raise ValueError(
            "the corner vertex survived the relief - the profile closes at or "
            "before the corner instead of opening through it"
        )
    if before.area - after.area <= _negligible_area(before):
        raise ValueError("the relief removed nothing")


def _replace_relief_faces(shell: Shell, replacements: dict[Face, Face]) -> Shell:
    """Rebuild a shell with some faces swapped, then re-sew.

    Each replacement carries a record that it was rebuilt from the face it
    stands in for, so the sheet's history follows the face through the cut.
    """
    faces = []
    for face in shell.faces():
        match = next((v for k, v in replacements.items() if k.is_same(face)), None)
        if match is not None:
            match._made_by(ShapeHistory().add_modified(face.wrapped, match.wrapped))
        faces.append(match if match is not None else face)
    result = Shell._make_sheet(faces)
    # one relief follows another on the same shell, so each record carries on
    # from the one before it
    record = ShapeHistory().merge(shell._history).merge(result._history)
    return result._made_by(record)


@dataclass(frozen=True)
class _Corner:
    """A corner of a planar face where two bends meet, laid out flat once.

    The frames map flat-pattern coordinates with their origin on the corner
    into the base and each bend; everything a relief needs at the corner is
    read from them rather than found again from the shell.
    """

    base: Face
    point: Vector
    frames: list[UVFrame]  # the base's frame, then the two bends'
    flanges: list[UVFrame]  # the flats past the bends, where there are any
    axes: list[Vector]  # the 3D directions into the two bends, across their folds
    wrapped: bool  # the sheet wraps around the corner rather than stopping

    @property
    def mirror_normal(self) -> Vector:
        """The normal of the plane bisecting the corner.

        The difference of the two unroll directions lies across the miter
        line, so the two flanges sit symmetrically either side.
        """
        first, second = (axis.normalized() for axis in self.axes)
        return (first - second).normalized()


def _corner_at(
    shell: Shell, base: Face, corner: Vector, parameters: SheetMetalParameters
) -> _Corner:
    """Lay a corner out flat, once, for whatever relief is cut there."""
    frames, flanges, axes, wrapped = _corner_frames(shell, base, corner, parameters)
    return _Corner(base, corner, frames, flanges, axes, wrapped)


def _corner_faces(shell: Shell, at: _Corner) -> list:
    """The bends meeting at a corner and the walls they carry."""
    if at.wrapped:
        raise ValueError(
            "the sheet wraps around this corner, so its flanges have no single "
            "gap to carry through - a constant width relief is not defined here"
        )
    base = at.base
    faces = [frame.face for frame in at.frames[1:]]
    for cylinder in list(faces):
        neighbours = {
            f
            for edge in cylinder.edges()
            for f in _neighbours(edge, shell, GeomType.PLANE)
        }
        faces.extend(f for f in neighbours if not f.is_same(base))
    return faces


def _flange_gap(shell: Shell, at: _Corner, faces: list | None = None) -> float:
    """The gap the two flanges leave at a corner, measured from the sheet.

    A constant width relief has to continue this gap, so its width is a
    property of the part rather than something a user should have to work out.
    Only meaningful when the two flange edges are parallel; anything else has
    no single separation to continue and is rejected. ``faces`` are the
    corner's faces if the caller already has them.
    """
    corner = at.point
    # each bend carries a wall; that wall's free edge nearest the corner is
    # what bounds the gap
    walls = [
        f
        for f in (_corner_faces(shell, at) if faces is None else faces)
        if f.geom_type == GeomType.PLANE
    ]
    if len(walls) != 2:
        raise ValueError(f"corner carries {len(walls)} wall(s), expected 2")

    if any(
        walls[1].is_same(other)
        for edge in walls[0].edges()
        for other in _neighbours(edge, shell)
    ):
        raise ValueError(
            "the flanges touch at this corner, so there is no gap between them "
            "to carry through - a constant width relief is not defined here"
        )

    edges = []
    for wall in walls:
        free = [e for e in wall.edges() if len(_neighbours(e, shell)) == 1]
        if not free:
            raise ValueError("flange wall has no free edge")
        edges.append(min(free, key=lambda e: e.distance_to(corner)))

    directions = [e.tangent_at() for e in edges]
    if directions[0].cross(directions[1]).length > TOLERANCE:
        raise ValueError(
            "flange edges at this corner are not parallel, so the gap between "
            "them is not constant - a constant width relief is not defined here"
        )
    return edges[0].distance_to(edges[1])


def _round_relief_profile(radius: float) -> Face:
    """A circular corner relief, centred on the corner."""
    return Face(Wire.make_circle(radius))


def _square_relief_profile(size: float) -> Face:
    """A square corner relief, aligned with the two bend lines."""
    return Face.make_rect(size, size)


def _obround_relief_profile(length: float, width: float) -> Face:
    """A slotted corner relief lying on the diagonal between the two bends.

    The slot is long along x and turned 45 degrees, so its long axis is the
    corner's diagonal, which runs into the base.
    """
    radius = width / 2
    flank = length / 2 - radius
    slot = Face(
        Wire(
            [
                Edge.make_line((-flank, -radius), (flank, -radius)),
                Edge.make_circle(radius, Plane((flank, 0, 0)), -90, 90),
                Edge.make_line((flank, radius), (-flank, radius)),
                Edge.make_circle(radius, Plane((-flank, 0, 0)), 90, 270),
            ]
        )
    )
    return slot.rotate(Axis.Z, 45)


def _constant_width_cutter(shell: Shell, at: _Corner, depth: float) -> Solid:
    """A solid that cuts a constant width relief at a corner.

    Unlike the other relief shapes this one is not a flat-pattern feature. It
    is defined by the formed part - the gap between the two flanges has to
    carry on unchanged through the corner - and that gap is the distance
    between two planes parallel to the corner's mirror plane. Cutting with a
    solid bounded by those planes reproduces it exactly, and OCCT builds the
    pcurves: an ellipse across each bend and a line across each planar face.

    Drawing the same relief on the blank does not work. A flank that is
    straight in the developed pattern is not at a constant distance from the
    mirror plane once formed, so the gap pinches through the bends.
    """
    base, corner = at.base, at.point
    faces = _corner_faces(shell, at)
    width = _flange_gap(shell, at, faces)
    normal = at.mirror_normal
    up = base.normal_at(base.center())

    # in the base plane, along the mirror plane, pointing away from the base
    along = up.cross(normal).normalized()
    if (base.center() - corner).dot(along) > 0:
        along = -along

    # The rounded end pulls the cut back by its own radius, so the slot has to
    # reach the far side of the corner plus that radius. Falling short leaves a
    # wedge of each bend behind, which shows up as a step along the relief.
    reach = max(
        (Vector(vertex) - corner).dot(along)
        for face in faces
        for vertex in face.vertices()
    )
    overshoot = reach + width / 2 + TOLERANCE

    span = shell.bounding_box().diagonal
    length = depth + overshoot
    body_plane = Plane(
        origin=tuple(corner + along * (overshoot - length / 2) - up * span),
        z_dir=tuple(up),
        x_dir=tuple(along),
    )
    body = Solid.extrude(
        Face.make_rect(width, length, body_plane.rotated((0, 0, 90))),
        up * 2 * span,
    )
    cap_plane = Plane(
        origin=tuple(corner - along * depth - up * span),
        z_dir=tuple(up),
        x_dir=tuple(along),
    )
    cap = Solid.make_cylinder(width / 2, 2 * span, cap_plane)
    return body.fuse(cap).clean()


# --------------------------------------------------------------------------
# bend relief
#
# A bend relief goes where a fold line stops inside the material. In the flat
# blank that end is a reflex corner: the sheet on one side of the line has to
# fold while the sheet beyond the end has to stay flat, and forming it tears.
# The relief notches the face the material carries on into, so the line ends
# on a free edge instead.
#
# Flat-pattern coordinates at a bend end put the origin on the end of the fold
# line, with x running along the line away from the bend and y past the line
# into the bend. The face being relieved occupies y < 0, the bend unrolls into
# x < 0 < y, and the quadrant past both holds no material. A notch that stays
# in y < 0 is cut as an open chain across that one face; a round relief is a
# hole centred on the end of the line, so it reaches into the bend as well and
# is trimmed in the developed pattern the way a corner relief is.
# --------------------------------------------------------------------------

_RELIEF_PROBE = 1e-3  # fraction of the local size used when testing for material


def _reject_unwanted_relief_keywords(
    relief_type: ReliefType, supplied: dict, required: tuple[str, ...]
) -> None:
    """Refuse, by name, dimension keywords a relief type does not take."""
    extra = sorted(
        name
        for name, value in supplied.items()
        if value is not None and name not in required
    )
    if extra:
        raise ValueError(
            f"{relief_type} does not accept {', '.join(extra)} - "
            f"it takes {', '.join(required)}"
        )


def _relief_default(
    name: str, bend_radius: float, parameters: SheetMetalParameters
) -> float:
    """The conventional relief size, measured from the fold line."""
    if name in ("width", "radius"):
        # a hole is bounded by the sheet left past the bend end, which is
        # often only the gap the flange leaves, so it does not follow depth
        return parameters.thickness
    return bend_radius + parameters.thickness


def _fold_outward(face: Face, fold: Edge) -> Vector:
    """The direction across a fold line that points away from a planar face.

    Read from how the face walks the line rather than from where its centre
    lies: a centre says nothing useful about a fold line bounding a hole,
    where it sits inside the hole and the material is on the far side.
    """
    return -_topods_material_side(face.wrapped, fold.wrapped)


def _bend_end_probe(
    point: Vector, away: Vector, outward: Vector, step: float
) -> Vector:
    """A point just past a bend end and just inside the face beside it.

    It is on material exactly when the sheet carries on past the end of the
    fold line, which is what makes that end need relief - and once relieved,
    it is the material the notch has to have taken away.
    """
    return point + away * step - outward * step


def _bend_folds(cylinder: Face, shell: Shell) -> list:
    """The fold lines of a bend, each with the planar face it joins."""
    folds = []
    for edge in cylinder.edges():
        if edge.geom_type != GeomType.LINE:
            continue
        planes = _neighbours(edge, shell, GeomType.PLANE)
        if len(planes) == 1:
            folds.append((edge, planes[0]))
    if not folds:
        raise ValueError("bend_relief expects a bend joined to a planar face")
    return folds


def _bend_ends(cylinder: Face, shell: Shell) -> list:
    """Each end of a bend that stops inside material.

    Returns ``(point, away, radius)`` per end, ``away`` pointing along the
    fold line out of the bend. An end that runs to the edge of the blank needs no relief
    and is left out. An end with material on both sides of the line calls for
    the sheet to be ripped rather than notched, which is not a cut this
    operation can make.
    """
    radius = cylinder.radius
    if radius is None:
        raise ValueError("bend_relief takes only cylindrical bend faces")
    folds = _bend_folds(cylinder, shell)
    first = folds[0][0]
    along = first.tangent_at()
    step = _RELIEF_PROBE * min(first.length, radius)
    middle = cylinder.center()

    ends = []
    for direction in (along, -along):
        found = []
        for edge, plane in folds:
            corners = [edge.position_at(end) for end in (0.0, 1.0)]
            reach = [(corner - middle).dot(direction) for corner in corners]
            point = corners[0] if reach[0] > reach[1] else corners[1]
            outward = _fold_outward(plane, edge)
            probe = _bend_end_probe(point, direction, outward, step)
            if plane.distance_to(probe) < step / 2:
                found.append(point)
        if len(found) > 1:
            raise ValueError(
                "this bend ends with material on both sides of the fold line, "
                "which needs the sheet ripped rather than notched"
            )
        if found:
            ends.append((found[0], direction, radius))
    return ends


def _bend_end_frames(
    shell: Shell, point: Vector, away: Vector, parameters: SheetMetalParameters
) -> tuple:
    """Flat frames for the two faces meeting at the end of a fold line.

    Both share one flat coordinate system with its origin on that end: ``x``
    runs along the line away from the bend and ``y`` past the line into the
    bend. Returns ``([base frame, bend frame], probe, step, reach)``, where
    ``reach`` is how far the base carries on past the fold line beside the
    bend end: nothing when the fold line is the blank's edge, and the bend's
    setback when a ``BendPosition`` pulled the line back from it. An end with
    material on both sides of the line never gets here; ``_bend_ends``
    refuses it.

    The fold is found afresh on the shell as it is now, by the point the end
    sits at, rather than taken from the bend end that asked for the relief.
    Each relief rebuilds the faces it trims, so after the first cut on a base
    the fold's faces are new ones, and the frames have to be built on those
    for the trim to find them.
    """
    fold = None
    for edge in shell.edges():
        if edge.geom_type != GeomType.LINE:
            continue
        corners = [edge.position_at(end) for end in (0.0, 1.0)]
        if min((corner - point).length for corner in corners) > TOLERANCE:
            continue
        if abs(edge.tangent_at().dot(away)) < 1 - TOLERANCE:
            continue  # a fold line crossing this one, not the one ending here
        planes = _neighbours(edge, shell, GeomType.PLANE)
        bends = _neighbours(edge, shell, GeomType.CYLINDER)
        if len(planes) == 1 and len(bends) == 1:
            fold = (edge, planes[0], bends[0])
            break
    if fold is None:
        raise ValueError("no fold line ends at this point")

    edge, base, cylinder = fold
    outward = _fold_outward(base, edge)
    radius = cylinder.radius
    if radius is None:
        raise ValueError("relief expects a cylindrical bend face")
    # measured on the neutral axis, so the flat coordinates are the blank's
    rolling = neutral_radius(radius, parameters, is_positive_bend(cylinder.wrapped))
    frames = [
        _affine_frame(base, point, (away, outward)),
        _affine_frame(cylinder, point, (away, outward), (1.0, radius / rolling)),
    ]
    step = _RELIEF_PROBE * min(edge.length, radius)
    # the notch's open ends stop where the base does, a probe's step past it so
    # the clip finds the crossing; on the blank's own edge, or a hole's, there
    # is nothing past the line to take
    setback = _base_reach(base, point + away * step, outward, step)
    reach = setback + step if setback > TOLERANCE else 0.0
    return frames, _bend_end_probe(point, away, outward, step), step, reach


def _base_reach(base: Face, start: Vector, outward: Vector, step: float) -> float:
    """How far a face's material carries on from ``start`` along ``outward``.

    Nothing unless the face is there just past ``start``; otherwise the
    distance to the first of the face's edges, of any wire, along the ray.
    """
    if not base.is_inside(start + outward * step):
        return 0.0
    ray = Axis(start, outward)
    distances = [
        (Vector(hit) - start).dot(outward)
        for edge in base.edges()
        for hit in (edge.intersect(ray) or [])
    ]
    ahead = [d for d in distances if d > step]
    return min(ahead) if ahead else 0.0


def _bend_square_profile(depth: float, width: float, reach: float = 0.0) -> Face:
    """A square-cornered notch across the fold line.

    It stops ``reach`` past the line, just beyond the base's free edge, so
    the notch also takes the strip a bend's setback leaves beside its end.
    """
    return Face.make_rect(width, depth + reach).moved(
        Location((width / 2, (reach - depth) / 2, 0))
    )


def _bend_obround_profile(depth: float, width: float, reach: float = 0.0) -> Face:
    """A round-ended notch across the fold line; see the square one."""
    radius = width / 2
    flank = depth - radius
    return Face(
        Wire(
            [
                Edge.make_line((0, reach), (0, -flank)),
                Edge.make_circle(radius, Plane((radius, -flank, 0)), 180, 360),
                Edge.make_line((width, -flank), (width, reach)),
                Edge.make_line((width, reach), (0, reach)),
            ]
        )
    )


def _cut_bend_relief(
    shell: Shell,
    point: Vector,
    away: Vector,
    relief_type: ReliefType,
    values: dict,
    parameters: SheetMetalParameters,
) -> Shell:
    """Notch one end of a fold line, by whichever route the shape needs."""
    frames, probe, step, reach = _bend_end_frames(shell, point, away, parameters)

    if relief_type is ReliefType.ROUND:
        profile = _round_relief_profile(values["radius"])
    else:
        shape = (
            _bend_square_profile
            if relief_type is ReliefType.SQUARE
            else _bend_obround_profile
        )
        profile = shape(values["depth"], values["width"], reach)

    # a notch stops at the fold line, so it lands on the base alone; a round
    # relief is a hole centred on the end of the line and reaches into the
    # bend as well
    result = _replace_relief_faces(shell, _trim_faces(frames, profile))
    _check_bend_end_relieved(result, probe, step)
    return result


def _check_bend_end_relieved(after: Shell, probe: Vector, step: float) -> None:
    """The relief must take away the material past the end of the fold line.

    That material is the whole point of the cut. A profile placed on the
    wrong side of the bend end never touches it, and one overlapping a notch
    already cut there has edges over empty space, which the split ignores.
    """
    if after.distance_to(probe) < step / 2:
        raise ValueError(
            "the sheet still carries on past the end of the bend - the relief "
            "did not cut it away"
        )


# --------------------------------------------------------------------------
# folding
#
# A fold runs along an edge the sheet already has, between two coplanar faces.
# That edge is what makes the operation unambiguous: naming one of the faces
# beside it says which side of the sheet stays put, with no rule about halves
# or handedness in between. How a flat blank comes to carry such an edge -
# imported with the outline, or marked on a sketch - is a separate question.
#
# The bend takes a strip of the sheet with it as it rolls up, as wide as its
# own arc on the reference surface, so the sheet keeps the length it was drawn
# with. How much blank that turns into is a question for unfold.
# --------------------------------------------------------------------------


def _selected_face(bend_line: Edge) -> Face:
    """The face a bend line was selected through.

    An edge lies between two faces, and the route it was selected by is what
    says which of them was meant: the innermost face of its ``topo_path``,
    whether the edge came off that face or off one of its wires. A route that
    never passed through a face leaves nothing to go on, and the topology
    cannot make up the difference - both faces are equally the edge's own.
    """
    for step in reversed(bend_line.topo_path):
        if isinstance(step, Face):
            return step
    raise ValueError(
        "bend_line was not selected through a face, so which side of it stays "
        "put is unknown - take the edge from the face that stays, as in "
        "sheet.faces()[0].edges()[0]"
    )


def _fold_face(target: Shell, line: Edge, what: str) -> Face:
    """The planar face of a sheet that a fold line was selected through."""
    selected = _selected_face(line)
    face = next((f for f in target.faces() if f.is_same(selected)), None)
    if face is None:
        raise ValueError(
            f"the face {what} was selected from is not part of the sheet being folded"
        )
    if face.geom_type != GeomType.PLANE:
        raise ValueError(f"{what} must be selected through a planar face")
    return face


def _reachable_faces(shell: Shell, seeds: list, blocked: Face) -> list:
    """Faces reached from ``seeds`` without passing through ``blocked``."""
    found = list(seeds)
    frontier = list(seeds)
    while frontier:
        current = frontier.pop()
        for edge in current.edges():
            for neighbour in _neighbours(edge, shell):
                if neighbour.is_same(blocked):
                    continue
                if any(neighbour.is_same(seen) for seen in found):
                    continue
                found.append(neighbour)
                frontier.append(neighbour)
    return found


def _fold_partner(shell: Shell, face: Face, bend_line: Edge) -> Face:
    """The coplanar face on the other side of a bend line."""
    beyond = [
        other for other in _neighbours(bend_line, shell) if not other.is_same(face)
    ]
    if len(beyond) != 1:
        raise ValueError(
            "bend_line must be shared with exactly one other face, and "
            f"{len(beyond)} were found"
        )
    partner = beyond[0]
    if partner.geom_type != GeomType.PLANE:
        raise ValueError("the face across bend_line is already bent, not flat")
    normal, other_normal = (f.normal_at(f.center()) for f in (face, partner))
    if normal.cross(other_normal).length > TOLERANCE:
        raise ValueError("the face across bend_line is not coplanar with it")
    return partner


def _fold_moving_faces(shell: Shell, face: Face, partner: Face) -> list:
    """Everything that swings with the far side of a bend line."""
    moving = _reachable_faces(shell, [partner], face)
    staying = _reachable_faces(shell, [face], partner)
    if any(near.is_same(far) for near in staying for far in moving):
        raise ValueError(
            "material reaches around the bend line to both sides, so the fold "
            "would tear it rather than carry it"
        )
    return moving


@dataclass(frozen=True)
class _FoldSite:
    """A fold line on a sheet, with the frame the fold is made in.

    The fixed face is split at the bend's near tangent line: what lies before
    it stays put, and what lies beyond it is the start of the strip that rolls
    into the bend. The far face is sorted into what rolls and what is carried.
    """

    partner: Face  # the coplanar face across the line, which swings
    moving: list[Face]  # everything that swings with it
    normal: Vector  # the fixed face's normal, the side a positive angle folds to
    across: Vector  # across the line, away from the fixed face
    near: Vector  # a point on the bend's near tangent line
    fixed: list[Face]  # what stays flat: the fixed face before the near line,
    # and any of the far face hinged to the fold from behind
    beyond: list[Face]  # the fixed face past the near line, taken by a set-back bend
    rolled: list[Face]  # the far face's pieces the fold rolls
    carried: list[Face]  # the far face's pieces that swing rigidly with it


def _touch_along_an_edge(first: Shape, second: Shape) -> bool:
    """Whether two shapes share a stretch of boundary, not just a point.

    Pieces cut from one face meet along the cut lines, and a piece meets a
    neighbouring face along that face's own edges, so it is enough to look
    for an edge of either whose middle lies on the other.
    """
    for one, other in ((first, second), (second, first)):
        for edge in one.edges():
            if all(
                other.distance_to(edge.position_at(t)) < TOLERANCE
                for t in (0.25, 0.5, 0.75)
            ):
                return True
    return False


def _fold_site(
    shell: Shell, face: Face, line: Edge, setback: float, reach: float, what: str
) -> _FoldSite:
    """Where a fold along a line of a planar face happens, and what it moves.

    ``setback`` is how far before the line the fold's near tangent line sits,
    and ``reach`` how far past the line the flat the fold consumes ends. The
    face across the line is cut at those two lines and its pieces sorted by
    what they are joined to: a piece between the lines that meets the fold
    line, or another stretch of it past a cut-out, rolls into the fold; a
    piece before the near line that meets a rolled piece stays flat, hinged
    to it; everything else is carried rigidly with
    the far side, whichever side of the lines it lies on - a blank widening
    past the line's ends, or the rest of a body that a tear has freed from
    the fold. A piece that would have to stay flat but is also joined to what
    swings would tear the sheet, so that fold is refused.

    The fixed face gives up the set-back strip beside the rolled pieces, as
    the face behind a flange gives up the strip beside the flange.
    """
    partner = _fold_partner(shell, face, line)
    moving = _fold_moving_faces(shell, face, partner)
    zone = _bend_zone(line, face, (0.0, 0.0), setback)
    across, normal = zone.outward, zone.normal
    near = zone.near.position_at(0)
    far = near + across * (setback + reach)

    before = _planar_pieces(_fold_pieces(partner, near, across, False))
    band: list[Face] = []
    onward: list[Face] = []
    for piece in _fold_pieces(partner, near, across, True):
        band += _planar_pieces(_fold_pieces(piece, far, across, False))
        onward += _planar_pieces(_fold_pieces(piece, far, across, True))
    # A cut-out on the line leaves it in several stretches, each an edge the
    # two faces share. They are one fold: folding only the stretch that was
    # selected would tear the sheet along the others
    start, direction = line.position_at(0), line.tangent_at()
    stretches = [
        edge
        for edge in face.edges().filter_by(GeomType.LINE)
        if any(other.is_same(partner) for other in _neighbours(edge, shell))
        and all(
            (edge.position_at(t) - start).cross(direction).length < TOLERANCE
            for t in (0, 1)
        )
    ]
    rolled = [
        piece
        for piece in band
        if any(_touch_along_an_edge(piece, stretch) for stretch in stretches)
    ]
    stays = [
        piece
        for piece in before
        if any(_touch_along_an_edge(piece, other) for other in rolled)
    ]
    carried = (
        [piece for piece in band if not any(piece is r for r in rolled)]
        + [piece for piece in before if not any(piece is k for k in stays)]
        + onward
    )
    if len(carried) > 1:  # one rigid piece again where the cut lines divided it
        carried = _planar_pieces(carried[0].fuse(*carried[1:]))
    swinging = carried + [other for other in moving if not other.is_same(partner)]
    if any(_touch_along_an_edge(kept, other) for kept in stays for other in swinging):
        raise ValueError(
            f"the face across the {what} line reaches back behind the line, and "
            "that material is joined to what the fold moves, so the fold would tear "
            "it - split the sheet so the line runs across it, or relieve it"
        )

    if setback < TOLERANCE:
        fixed, beyond = [face], []
    else:
        low, high = _zone_span(line, face, zone, (0.0, 0.0), setback)
        tangent = zone.near.tangent_at()
        for piece in rolled:
            for vertex in piece.vertices():
                along = (Vector(vertex) - near).dot(tangent)
                low, high = min(low, along), max(high, along)
        take = _strip_take(zone, (low, high), setback)
        beyond = _planar_pieces(face.intersect(take))
        fixed = _planar_pieces(face.cut(take))
    if not fixed:
        raise ValueError(
            f"the {what} does not fit - it takes {setback:.4g} of sheet before its line"
        )
    return _FoldSite(
        partner, moving, normal, across, near, fixed + stays, beyond, rolled, carried
    )


def _reassemble(
    shell: Shell, face: Face, site: _FoldSite, faces: list[Face], carried
) -> Shell:
    """The folded shell: the faces a fold made, and the rest, moved if they swung."""
    rebuilt = list(faces)
    for other in shell.faces():
        if other.is_same(face) or other.is_same(site.partner):
            continue
        swings = any(other.is_same(moved) for moved in site.moving)
        rebuilt.append(carried(other) if swings else other)
    return Shell._make_sheet(rebuilt)


def _fold_pieces(
    face: Face, origin: Vector, across: Vector, beyond: bool
) -> list[Face]:
    """The parts of a planar face on one side of a line through it."""
    plane = Plane(origin=tuple(origin), z_dir=tuple(across))
    return list(_faces_of(face.split(plane, keep=Keep.TOP if beyond else Keep.BOTTOM)))


def _wrap_strip(
    strip: Face,
    near: Vector,
    across: Vector,
    normal: Vector,
    angle: float,
    surface_radius: float,
    allowance: float,
) -> Face:
    """Roll a flat strip of the blank onto the bend's cylinder, exactly.

    A face on a surface is its outline in the surface's parameters, and a
    planar strip's parameters are flat distances. Rolling it is the affine
    change from those to the cylinder's: distance past the near line becomes
    angle about the axis, at ``angle / allowance`` per unit of blank, and
    distance along the line becomes distance along the axis. So the strip is
    moved into the frame of the roll and written onto the cylinder through a
    frame with that map - the reverse of what ``unfold`` does to a bend.
    Holes, notches, tapers and corner rounds come with it.
    """
    sign = 1.0 if angle > 0 else -1.0
    along = (across.cross(normal) * sign).normalized()  # the cylinder's axis
    spoke = (-normal * sign).normalized()  # from the axis to the near line
    axis_point = near + normal * (surface_radius * sign)
    surface = Geom_CylindricalSurface(
        gp_Ax3(axis_point.to_pnt(), along.to_dir(), spoke.to_dir()), surface_radius
    )
    cylinder = Face(BRepBuilderAPI_MakeFace(surface, TOLERANCE).Face())
    # the strip in the frame of the roll: x past the near line, y along it
    frame = Plane(origin=near, x_dir=across, z_dir=across.cross(along))
    flat = frame.to_local_coords(strip)
    # distance past the near line becomes angle about the axis
    turn = radians(abs(angle)) / allowance
    to_angle = Matrix(
        [[turn, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
    )
    (rolled,) = UVFrame(cylinder, to_angle).write_face(flat)
    return rolled


def _fold_setback(
    position: BendPosition,
    angle: float,
    radius: float,
    thickness: float,
    allowance: float,
) -> float:
    """How far back from the bend line the bend's near tangent sits."""
    if position is BendPosition.BEND_OUTSIDE:
        return 0.0
    if position is BendPosition.CENTER:
        return allowance / 2
    return _virtual_sharp(
        angle, radius, thickness, position is BendPosition.MATERIAL_OUTSIDE, position
    )


def _virtual_sharp(
    angle: float, radius: float, thickness: float, outer: bool, asked_by: object
) -> float:
    """How far past the bend tangent line the virtual sharp lies.

    The virtual sharp is the corner the part would have if it were folded
    sharp, where the extended faces of its two legs meet - the inner faces for
    the inner sharp, the outer faces for the outer one. It is the same distance
    from either tangent line, and does not exist for a fold of 180 degrees or
    more, where the legs never meet.
    """
    if abs(angle) >= 180:
        raise ValueError(
            f"{asked_by} needs a mould line, where the extended faces of the "
            "formed part meet, and the faces of a 180 degree bend never meet"
        )
    reach = tan(radians(abs(angle)) / 2)
    return (radius + thickness if outer else radius) * reach


def _fold(
    shell: Shell,
    face: Face,
    bend_line: Edge,
    angle: float,
    radius: float,
    position: BendPosition,
    parameters: SheetMetalParameters,
) -> Shell:
    """Fold a shell along an edge of one of its planar faces."""
    # The bend face is drawn at the reference surface's radius, but the flat it
    # consumes is the bend allowance, the arc of the neutral fibre
    surface_radius = reference_radius(radius, parameters, angle)
    allowance = bend_allowance(radius, angle, parameters)
    setback = _fold_setback(position, angle, radius, parameters.thickness, allowance)
    site = _fold_site(shell, face, bend_line, setback, allowance - setback, "bend")
    near, across, normal = site.near, site.across, site.normal

    # The strip from the near line to the far one rolls into the bend, with
    # whatever the blank's outline does there - holes, notches, tapers - and
    # what lies beyond the far line swings round after it
    flat = site.beyond + site.rolled
    bend_faces, folded = _roll(
        flat, near, across, normal, angle, surface_radius, allowance
    )
    moving_legs = _band(flat, near, across, allowance, None) + site.carried
    if not bend_faces or not moving_legs:
        raise ValueError(
            f"the bend does not fit - it takes {allowance:.4g} of sheet past the "
            f"bend line and {setback:.4g} before it"
        )
    faces = site.fixed + bend_faces + [folded(leg) for leg in moving_legs]
    return _reassemble(shell, face, site, faces, folded)
