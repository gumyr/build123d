"""
build123d topology

name: one_d.py
by:   Gumyr
date: January 07, 2025

desc:

This module defines the classes and methods for one-dimensional geometric entities in the build123d
CAD library. It focuses on `Edge` and `Wire`, representing essential topological elements like
curves and connected sequences of curves within a 3D model. These entities are pivotal for
constructing complex shapes, boundaries, and paths in CAD applications.

Key Features:
- **Edge Class**:
  - Represents curves such as lines, arcs, splines, and circles.
  - Supports advanced operations like trimming, offsetting, splitting, and projecting onto shapes.
  - Includes methods for geometric queries like finding tangent angles, normals, and intersection
    points.

- **Wire Class**:
  - Represents a connected sequence of edges forming a continuous path.
  - Supports operations such as closure, projection, and edge manipulation.

- **Mixin1D**:
  - Shared functionality for both `Edge` and `Wire` classes, enabling splitting, extrusion, and
    1D-specific operations.

This module integrates deeply with OpenCascade, leveraging its robust geometric and topological
operations. It provides utility functions to create, manipulate, and query 1D geometric entities,
ensuring precise and efficient workflows in 3D modeling tasks.

license:

    Copyright 2025 Gumyr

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

import copy
import warnings
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations
from math import atan2, ceil, copysign, cos, floor, inf, isclose, pi, radians
from typing import TYPE_CHECKING, ClassVar, NamedTuple
from typing import cast as tcast
from typing import overload

import numpy as np
import OCP.TopAbs as ta
from OCP.BOPAlgo import BOPAlgo_Splitter
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_CompCurve, BRepAdaptor_Curve
from OCP.BRepAlgoAPI import (
    BRepAlgoAPI_Common,
    BRepAlgoAPI_Section,
)
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_DisconnectedWire,
    BRepBuilderAPI_EmptyWire,
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_NonManifoldWire,
    BRepBuilderAPI_Transform,
)
from OCP.BRepExtrema import BRepExtrema_DistShapeShape, BRepExtrema_SupportType
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet2d
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepLib import BRepLib, BRepLib_FindSurface
from OCP.BRepLProp import BRepLProp
from OCP.BRepOffset import BRepOffset_MakeOffset
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
from OCP.BRepProj import BRepProj_Projection
from OCP.BRepTools import BRepTools, BRepTools_ReShape, BRepTools_WireExplorer
from OCP.ElCLib import ElCLib
from OCP.Extrema import Extrema_ExtPC
from OCP.GC import (
    GC_MakeArcOfCircle,
    GC_MakeArcOfEllipse,
    GC_MakeArcOfHyperbola,
    GC_MakeArcOfParabola,
)
from OCP.GCPnts import (
    GCPnts_AbscissaPoint,
    GCPnts_QuasiUniformDeflection,
    GCPnts_UniformDeflection,
)
from OCP.Geom import (
    Geom_BezierCurve,
    Geom_BSplineCurve,
    Geom_ConicalSurface,
    Geom_CylindricalSurface,
    Geom_Line,
    Geom_Plane,
    Geom_Surface,
    Geom_TrimmedCurve,
)
from OCP.Geom2d import (
    Geom2d_Curve,
    Geom2d_Line,
    Geom2d_TrimmedCurve,
)
from OCP.Geom2dAPI import Geom2dAPI_InterCurveCurve
from OCP.GeomAbs import (
    GeomAbs_C0,
    GeomAbs_C1,
    GeomAbs_C2,
    GeomAbs_C3,
    GeomAbs_Circle,
    GeomAbs_CN,
    GeomAbs_G1,
    GeomAbs_G2,
    GeomAbs_JoinType,
)
from OCP.GeomAdaptor import GeomAdaptor_Curve
from OCP.GeomAPI import (
    GeomAPI_Interpolate,
    GeomAPI_PointsToBSpline,
    GeomAPI_ProjectPointOnCurve,
)
from OCP.GeomConvert import (
    GeomConvert_ApproxCurve,
    GeomConvert_CompCurveToBSplineCurve,
)
from OCP.GeomFill import (
    GeomFill_CorrectedFrenet,
    GeomFill_Frenet,
    GeomFill_TrihedronLaw,
)
from OCP.gp import (
    gp_Ax1,
    gp_Ax2,
    gp_Ax3,
    gp_Circ,
    gp_Dir,
    gp_Dir2d,
    gp_Elips,
    gp_Hypr,
    gp_Lin,
    gp_Parab,
    gp_Pnt,
    gp_Pnt2d,
    gp_Trsf,
    gp_Vec,
)
from OCP.GProp import GProp_GProps
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.ShapeAnalysis import (
    ShapeAnalysis_CanonicalRecognition,
    ShapeAnalysis_FreeBounds,
)
from OCP.ShapeFix import ShapeFix_Shape, ShapeFix_Wireframe
from OCP.Standard import Standard_ConstructionError
from OCP.collections import (
    Array1_double,
    Array1_gp_Pnt,
    Array1_gp_Vec,
    Array1_int,
    HArray1_bool,
    HArray1_double,
    HArray1_gp_Pnt,
    HSequence_TopoDS_Shape,
    IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher,
    IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher,
    List_TopoDS_Shape,
    Map_TopoDS_Shape_TopTools_ShapeMapHasher,
)
from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import (
    TopoDS,
    TopoDS_Compound,
    TopoDS_Edge,
    TopoDS_Face,
    TopoDS_Shape,
    TopoDS_Vertex,
    TopoDS_Wire,
)
from scipy.optimize import minimize_scalar
from scipy.spatial import ConvexHull, cKDTree
from typing_extensions import Self, deprecated

from build123d.build_enums import (
    AngularDirection,
    CenterOf,
    ContinuityLevel,
    Convexity,
    FrameMethod,
    GeomType,
    Hit,
    Kind,
    PositionMode,
    Sagitta,
    Select,
    Side,
    Tangency,
    Unit,
)
from build123d.geometry import (
    DEG2RAD,
    TOL_DIGITS,
    TOLERANCE,
    Axis,
    Color,
    Location,
    Plane,
    Vector,
    VectorLike,
    logger,
)

from .constrained_lines import (
    _make_2tan_lines,
    _make_2tan_on_arcs,
    _make_2tan_rad_arcs,
    _make_3tan_arcs,
    _make_tan_cen_arcs,
    _make_tan_on_rad_arcs,
    _make_tan_oriented_lines,
)
from .history import ShapeHistory, tracked_subshapes
from .kernel import list_shapes
from .shape_core import (
    TOPODS,
    Shape,
    ShapeList,
    SkipClean,
    _topods_entities,
    downcast,
    find_same_topods,
    get_top_level_topods_shapes,
    relocation_between,
    topods_dim,
    unwrap_topods_compound,
)
from .utils import _extrude_topods_shape, _make_topods_face_from_wires, isclose_b
from .zero_d import Vertex, topo_explore_common_vertex

if TYPE_CHECKING:  # pragma: no cover
    from .composite import Compound, Curve, Part, Sketch  # pylint: disable=R0801
    from .three_d import Solid  # pylint: disable=R0801
    from .two_d import Face, Shell  # pylint: disable=R0801
    from .silhouette import visible_curves


@dataclass(frozen=True)
class _WireFilletCorner:
    """Context needed to fillet a single planar wire corner."""

    wire: Wire
    vertex: Vertex
    all_edges: ShapeList[Edge]
    connected_edges: ShapeList[Edge]
    connected_edge_indices: list[int]


@dataclass(frozen=True)
class _WireFilletSolution:
    """Replacement edges for a filleted wire corner."""

    trimmed_topods_edges: list[TopoDS_Edge | None]
    fillet_topods_edge: TopoDS_Edge


def _analyze_wire_fillet_corner(
    wire: Wire, vertex: Vertex, *, original_vertex: Vertex | None = None
) -> _WireFilletCorner:
    """Collect the topology needed to fillet a single wire corner."""

    all_edges = wire.edges()
    connected_edges = all_edges.filter_by(
        lambda edge: any(
            edge_vertex.wrapped.IsSame(vertex.wrapped)
            for edge_vertex in edge.vertices()
        )
    )
    vertex_label = str(original_vertex if original_vertex is not None else vertex)
    if not connected_edges:
        raise ValueError(f"Could not find shared vertex on wire: {vertex_label}")
    if len(connected_edges) != 2:
        raise ValueError(f"Vertex must connect exactly two edges: {vertex_label}")

    connected_edge_indices = [all_edges.index(e) for e in connected_edges]

    return _WireFilletCorner(
        wire=wire,
        vertex=vertex,
        all_edges=all_edges,
        connected_edges=connected_edges,
        connected_edge_indices=connected_edge_indices,
    )


def _topods_edge_contains_vertex(
    topods_edge: TopoDS_Edge, topods_vertex: TopoDS_Vertex
) -> bool:
    """Check whether an edge has the given vertex as one of its endpoints."""

    edge_vertex0 = TopExp.FirstVertex_s(topods_edge)
    edge_vertex1 = TopExp.LastVertex_s(topods_edge)
    vertex_point = BRep_Tool.Pnt_s(topods_vertex)
    return (
        BRep_Tool.Pnt_s(edge_vertex0).Distance(vertex_point) < TOLERANCE
        or BRep_Tool.Pnt_s(edge_vertex1).Distance(vertex_point) < TOLERANCE
    )


def _split_edge_at_vertex(edge: Edge, split_vertex: Vertex) -> list[TopoDS_Edge]:
    """Split an edge at a vertex and return the resulting edge segments."""

    splitter = BOPAlgo_Splitter()
    splitter.AddArgument(edge.wrapped)
    splitter.AddTool(split_vertex.wrapped)
    splitter.Perform()

    split_shape = splitter.Shape()
    split_edges = []
    explorer = TopExp_Explorer(split_shape, ta.TopAbs_EDGE)
    while explorer.More():
        split_edges.append(TopoDS.Edge(explorer.Current()))
        explorer.Next()

    return split_edges


def _wire_fillet_corner_is_tangent_continuous(corner: _WireFilletCorner) -> bool:
    """Determine if two incident edges are tangent-continuous at a corner."""

    tangent0 = corner.connected_edges[0].tangent_at(corner.vertex)
    tangent1 = corner.connected_edges[1].tangent_at(corner.vertex)
    if tangent0.cross(tangent1).length > TOLERANCE:
        return False

    sample_length = min(edge.length for edge in corner.connected_edges) * 1e-3
    sample_length = min(
        sample_length, *(edge.length * 0.25 for edge in corner.connected_edges)
    )
    sample_length = max(sample_length, TOLERANCE * 100)

    reflected_points = []
    for edge in corner.connected_edges:
        if TopExp.FirstVertex_s(edge.wrapped).IsSame(corner.vertex.wrapped):
            sample_point = edge.position_at(sample_length, PositionMode.LENGTH)
        else:
            sample_point = edge.position_at(
                edge.length - sample_length, PositionMode.LENGTH
            )
        reflected_points.append(Vector(corner.vertex) * 2 - Vector(sample_point))

    return min(
        corner.connected_edges[1].distance_to(reflected_points[0]),
        corner.connected_edges[0].distance_to(reflected_points[1]),
    ) <= max(TOLERANCE * 10, sample_length * 0.25)


def _solve_wire_fillet_corner_geom2dgcc_circ2d2tanrad(
    corner: _WireFilletCorner, radius: float
) -> _WireFilletSolution | None:
    """Fallback fillet using the ``Geom2dGcc_Circ2d2TanRad`` tangent-arc solver."""

    fillet_arcs = _make_2tan_rad_arcs(
        *corner.connected_edges,
        radius=radius,
        sagitta=Sagitta.BOTH,
        edge_factory=Edge,
    )
    if not fillet_arcs:
        return None

    fillet_arc = fillet_arcs.sort_by_distance(corner.vertex)[0]

    trimmed_topods_edges = []
    for connected_edge in corner.connected_edges:
        other_vertex = [v for v in connected_edge.vertices() if v != corner.vertex][0]
        fillet_vertex = fillet_arc.vertices().sort_by_distance(connected_edge)[0]
        split_vertex = Vertex(
            BRepBuilderAPI_MakeVertex(Vector(fillet_vertex).to_pnt()).Vertex()
        )
        split_edges = _split_edge_at_vertex(copy.deepcopy(connected_edge), split_vertex)
        edge_result = next(
            (
                edge
                for edge in split_edges
                if _topods_edge_contains_vertex(edge, other_vertex.wrapped)
                and not _topods_edge_contains_vertex(edge, corner.vertex.wrapped)
            ),
            None,
        )
        trimmed_topods_edges.append(edge_result)

    return _WireFilletSolution(
        trimmed_topods_edges=trimmed_topods_edges,
        fillet_topods_edge=fillet_arc.wrapped,  # pylint: disable=no-member
    )


def _splice_wire_fillet_corner(
    corner: _WireFilletCorner, solution: _WireFilletSolution
) -> Wire:
    """Replace two connected edges with a fillet and rebuild the wire.

    The wire returned carries the record of the corner: the vertex removed, the
    edges beside it trimmed, the arc generated from the vertex, and every other
    edge modified into the copy ``BRepBuilderAPI_MakeWire`` makes of it.
    """

    all_topods_edges = [edge.wrapped for edge in corner.all_edges]
    # which original edge each entry came from, for the record
    sources: list[TopoDS_Shape | None] = list(all_topods_edges)
    history = ShapeHistory()

    # Flip any edges that were reversed during trimming
    indices_to_remove = set()
    for i, trimmed in enumerate(solution.trimmed_topods_edges):
        edge_idx = corner.connected_edge_indices[i]
        if trimmed is None:
            indices_to_remove.add(edge_idx)
            history.wrapped.Remove(corner.connected_edges[i].wrapped)
            continue

        if trimmed.Orientation() != corner.connected_edges[i].wrapped.Orientation():
            trimmed.Reverse()
        all_topods_edges[edge_idx] = trimmed

    # Calculate insert index before removal (in original index space)
    n = len(all_topods_edges)
    if corner.connected_edge_indices[1] == (corner.connected_edge_indices[0] + 1) % n:
        insert_index = corner.connected_edge_indices[0] + 1
    else:
        insert_index = corner.connected_edge_indices[1] + 1

    # Remove consumed edges in reverse order to preserve indices during deletion
    for idx in sorted(indices_to_remove, reverse=True):
        all_topods_edges.pop(idx)
        sources.pop(idx)
        if idx < insert_index:
            insert_index -= 1

    all_topods_edges.insert(insert_index, solution.fillet_topods_edge)
    sources.insert(insert_index, None)  # the arc comes from the vertex, not an edge

    # MakeWire copies each edge so that neighbours share vertices, so add them
    # one at a time and record each as it was placed in the wire
    corner_vertex = corner.vertex.wrapped
    wire_builder = BRepBuilderAPI_MakeWire()
    for topods_edge, source in zip(all_topods_edges, sources):
        wire_builder.Add(topods_edge)
        placed = wire_builder.Edge()
        if source is None:
            history.wrapped.AddGenerated(corner_vertex, placed)
            for arc_end in tracked_subshapes([placed]):
                if arc_end.ShapeType() == ta.TopAbs_VERTEX:
                    history.wrapped.AddGenerated(corner_vertex, arc_end)
        else:
            if not placed.IsSame(source):
                history.wrapped.AddModified(source, placed)
            _record_matching_vertices(history, source, placed)
    history.wrapped.Remove(corner_vertex)
    wire_builder.Build()
    return Wire(wire_builder.Wire())._made_by(history)


def _offset_curves_to_bsplines(wire: Wire) -> Wire:
    """Replace the offset curves in an offset wire with B-splines fitted to them

    The offset of anything but a line or a circle is not a curve of the same
    kind, and the kernel returns it as a curve defined by the offset itself.
    STEP export, among others, cannot handle those, so each is replaced by a
    B-spline within a tenth of TOLERANCE of it. A wire without offset curves
    is returned as it is.
    """
    edges = wire.edges()
    if all(edge.geom_type != GeomType.OFFSET for edge in edges):
        return wire

    fitted_edges: list[Edge] = []
    for edge in edges:
        if edge.geom_type != GeomType.OFFSET:
            fitted_edges.append(edge)
            continue
        adaptor = edge.geom_adaptor()
        # Fit only the part of the offset curve that the edge uses
        approximation = GeomConvert_ApproxCurve(
            Geom_TrimmedCurve(
                adaptor.Curve().Curve(),
                adaptor.FirstParameter(),
                adaptor.LastParameter(),
            ),
            TOLERANCE / 10,
            GeomAbs_C2,
            100,  # maximum number of segments
            9,  # maximum degree
        )
        if not approximation.HasResult():  # pragma: no cover
            raise RuntimeError("2D offset curve could not be converted to a spline")
        fitted = BRepBuilderAPI_MakeEdge(approximation.Curve()).Edge()
        # The curve is stored without the placement or direction of its edge
        fitted.Location(edge.wrapped.Location())
        fitted.Orientation(edge.wrapped.Orientation())
        fitted_edges.append(Edge(fitted))

    # The edges were taken from the wire with its direction already applied to
    # them, so the wire made from them winds the way the original does
    return Wire(fitted_edges)


def _joined_wire(
    edges: Sequence[Edge],
    before: Iterable[TopoDS_Shape],
    brought: Iterable[TopoDS_Shape],
) -> Wire:
    """A wire from connected edges, with the record of what became of each.

    ``BRepBuilderAPI_MakeWire`` copies every edge so that neighbours share
    vertices, so each input edge is recorded as modified into the result edge
    with the same geometry, and its vertices into the ones at the same points.
    """
    wire = Wire(edges)
    history = ShapeHistory(before=before, brought=brought)
    placed = wire.edges()
    midpoints = [e.position_at(0.5) for e in placed]
    for source in edges:
        midpoint = source.position_at(0.5)
        distances = [(m - midpoint).length for m in midpoints]
        match = placed[distances.index(min(distances))]
        if min(distances) > TOLERANCE:
            continue  # pragma: no cover - MakeWire keeps every edge it is given
        if not match.wrapped.IsSame(source.wrapped):
            history.wrapped.AddModified(source.wrapped, match.wrapped)
        _record_matching_vertices(history, source.wrapped, match.wrapped)
    return wire._made_by(history)


def _record_matching_vertices(
    history: ShapeHistory, source: TopoDS_Shape, placed: TopoDS_Shape
) -> None:
    """Record the vertices of a rebuilt edge as modified from those at the same points."""
    placed_vertices = [
        v for v in tracked_subshapes([placed]) if v.ShapeType() == ta.TopAbs_VERTEX
    ]
    for old in tracked_subshapes([source]):
        if old.ShapeType() != ta.TopAbs_VERTEX:
            continue
        old_point = BRep_Tool.Pnt_s(TopoDS.Vertex(old))
        for new in placed_vertices:
            if new.IsSame(old):
                break
            if BRep_Tool.Pnt_s(TopoDS.Vertex(new)).Distance(old_point) < TOLERANCE:
                history.wrapped.AddModified(old, new)
                break


def _fillet_wire_corner(
    wire: Wire, vertex: Vertex, radius: float, *, original_vertex: Vertex | None = None
) -> Wire:
    """Fillet a single planar wire corner with the available 2D fillet solvers."""

    corner = _analyze_wire_fillet_corner(wire, vertex, original_vertex=original_vertex)
    if _wire_fillet_corner_is_tangent_continuous(corner):
        return wire

    vertex_label = str(original_vertex if original_vertex is not None else vertex)
    solution = _solve_wire_fillet_corner_geom2dgcc_circ2d2tanrad(corner, radius)

    if solution is not None:
        new_wire = _splice_wire_fillet_corner(corner, solution)
        if not wire.is_closed or new_wire.is_closed:
            return new_wire

    if solution is None:
        raise ValueError(
            f"Fillet algorithm failed for {vertex_label} with radius {radius}"
        )

    raise ValueError("Filleting failed to create a closed wire.")


def _ellipse_through(edge: Edge, tolerance: float) -> gp_Elips | None:
    """The ellipse an edge lies on, if it lies on one

    The conic through points of the edge is the null space of a small linear
    system, which finds an ellipse wherever it lies; the kernel's own
    recognition misses most that are not flat on Plane.XY along its x axis.
    """
    plane = edge.common_plane(tolerance=tolerance)
    if plane is None:
        return None

    # Points of the edge in its plane: every other one is fitted, and the ones
    # between are used to check the fit
    adaptor = edge.geom_adaptor()
    first, last = adaptor.FirstParameter(), adaptor.LastParameter()
    points = [Vector(adaptor.Value(first + (last - first) * i / 24)) for i in range(25)]
    local = np.array([tuple(plane.to_local_coords(p))[:2] for p in points[::2]])

    # Centred and scaled so the system is as well conditioned as it can be
    middle = local.mean(axis=0)
    scale = np.ptp(local, axis=0).max()
    u, v = ((local - middle) / scale).T
    design = np.column_stack([u * u, u * v, v * v, u, v, np.ones_like(u)])
    a, b, c, d, e, f = np.linalg.svd(design)[2][-1]
    if b * b - 4 * a * c >= 0:
        return None  # a parabola or a hyperbola, or no conic at all

    quadratic = np.array([[a, b / 2], [b / 2, c]])
    center = np.linalg.solve(2 * quadratic, [-d, -e])
    constant = center @ quadratic @ center + np.array([d, e]) @ center + f
    eigenvalues, axes = np.linalg.eigh(quadratic)
    with np.errstate(divide="ignore", invalid="ignore"):
        radii = np.sqrt(-constant / eigenvalues) * scale
    if not (np.all(np.isfinite(radii)) and radii.min() > tolerance):
        return None

    major = int(np.argmax(radii))
    center = center * scale + middle
    ellipse = gp_Elips(
        gp_Ax2(
            plane.from_local_coords((center[0], center[1], 0)).to_pnt(),
            plane.z_dir.to_dir(),
            (plane.x_dir * axes[0, major] + plane.y_dir * axes[1, major]).to_dir(),
        ),
        float(radii[major]),
        float(radii[1 - major]),
    )
    whole = Edge(BRepBuilderAPI_MakeEdge(ellipse).Edge())
    if any(whole.distance_to(p) > tolerance for p in points[1::2]):
        return None
    return ellipse


def _kernel_shape(topods_edge: TopoDS_Edge) -> Callable[[Shape], TopoDS_Shape]:
    """What ``Shape._copied`` asks for, where the copy is to wrap this edge"""
    return lambda _: topods_edge


def _periodic_range(
    start: float, middle: float, end: float, period: float
) -> tuple[float, float]:
    """The stretch of a periodic curve an open edge covers, as the parameter it
    starts at and its span in the direction the parameter grows, from the
    parameters of the edge's start, middle and end whichever way the edge runs"""
    span = (end - start) % period
    if (middle - start) % period > span:
        return end, period - span  # the edge runs against the parameter
    return start, span


def _extended_to(
    base: Edge, extra: Edge, tolerance: float, deflection: float | None
) -> TopoDS_Edge | None:
    """``base`` extended along its own curve to take in ``extra``, if ``extra``
    lies on that curve and the two touch or overlap. See :meth:`Edge.merge`"""
    first, last = BRep_Tool.Range_s(base.wrapped)
    curve = BRep_Tool.Curve_s(base.wrapped, first, last)
    if isinstance(curve, Geom_TrimmedCurve):
        curve = curve.BasisCurve()

    # Where the ends and the middle of extra are on the curve of base
    params = []
    for u in (0, 0.5, 1):
        projector = GeomAPI_ProjectPointOnCurve(
            extra.position_at(u, PositionMode.PARAMETER).to_pnt(), curve
        )
        if projector.NbPoints() == 0 or projector.LowerDistance() > tolerance:
            return None
        params.append(projector.LowerDistanceParameter())
    slack = tolerance * (last - first) / base.length  # tolerance as a parameter

    if curve.IsPeriodic():
        period = curve.Period()
        start, span = _periodic_range(params[0], params[1], params[2], period)
        offset = (start - first) % period
        if offset <= last - first + slack:
            # extra starts within base, or where base ends
            low, high = first, first + max(last - first, offset + span)
        elif offset + span >= period - slack:
            # extra starts beyond base and comes round to where base starts
            low, high = start, start + max(span, period - offset + last - first)
        else:
            return None
        high = min(high, low + period)
    else:
        low, high = sorted((params[0], params[2]))
        if low > last + slack or high < first - slack:
            return None
        low, high = min(low, first), max(high, last)

    builder = BRepBuilderAPI_MakeEdge(curve, low, high)
    if not builder.IsDone():
        return None
    # The ends and the middle of extra are on the curve: is the rest of it?
    if not extra.is_subset_of(Edge(builder.Edge()), tolerance, deflection):
        return None
    return builder.Edge()


def _analytic_subset(inner: Edge, outer: Edge, tolerance: float) -> bool:
    """Does one line lie on another, or one arc of a circle or an ellipse on
    another? See :meth:`Edge.is_subset_of`

    ``inner`` must lie on the line or conic that carries ``outer``, and the
    stretch of it that ``inner`` covers within the stretch ``outer`` does.
    """
    adaptor = outer.geom_adaptor()
    first, last = adaptor.FirstParameter(), adaptor.LastParameter()
    carrier: gp_Lin | gp_Circ | gp_Elips
    if outer.geom_type == GeomType.LINE:
        carrier = adaptor.Line()
    elif outer.geom_type == GeomType.CIRCLE:
        carrier = adaptor.Circle()
    else:
        carrier = adaptor.Ellipse()

    # Two points fix a line and five a conic
    points = [
        inner.position_at(i / 4, PositionMode.PARAMETER).to_pnt() for i in range(5)
    ]
    params = [ElCLib.Parameter_s(carrier, point) for point in points]
    if any(
        point.Distance(ElCLib.Value_s(param, carrier)) > tolerance
        for point, param in zip(points, params)
    ):
        return False

    if isinstance(carrier, gp_Lin):
        low, high = sorted((params[0], params[-1]))
        return first - tolerance <= low and high <= last + tolerance

    # A conic's parameter is an angle that comes round again: compare the
    # ranges as a start and a span, both counter clockwise
    if isinstance(carrier, gp_Circ):
        slack = tolerance / carrier.Radius()
    else:
        slack = tolerance / carrier.MinorRadius()
    outer_span = last - first
    if outer_span >= 2 * pi - slack:
        return True
    if inner.is_closed:
        return False
    start, span = _periodic_range(params[0], params[2], params[-1], 2 * pi)
    offset = (start - first) % (2 * pi)
    if offset > 2 * pi - slack:
        offset -= 2 * pi  # a start just short of outer's is at it
    return offset >= -slack and offset + span <= outer_span + slack


class DrawingViewOutput(NamedTuple):
    """What :meth:`~topology.Mixin1D.drawing_view` gives back: the edges of the shape as
    seen from the viewpoint, split by hidden-line removal.

    ``visible, hidden = part.drawing_view(viewpoint)`` unpacks it, and the fields are
    there by name too.

    Args:
        visible (ShapeList[Edge]): edges in sight from the viewpoint
        hidden (ShapeList[Edge]): edges behind the shape's own surface
    """

    visible: ShapeList[Edge]
    hidden: ShapeList[Edge]


def _drop_subset_edges(
    edges: list[Edge], references: list[Edge] | None, tolerance: float
) -> list[Edge]:
    """Remove the edges that lie on another edge

    With ``references``, an edge is dropped when it is a subset of one of them;
    without, when it is a subset of another of ``edges``, keeping one of each
    set of identical edges. The order of the kept edges is unchanged.
    """
    boxes = [edge.bounding_box(optimal=False) for edge in edges]
    if references is None:
        # Longest first, so each edge is tested against those that can hold it
        kept: list[int] = []
        for i in sorted(range(len(edges)), key=lambda i: -edges[i].length):
            if not any(
                boxes[i].intersects(boxes[k], tolerance)
                and edges[i].is_subset_of(edges[k], tolerance)
                for k in kept
            ):
                kept.append(i)
        return [edges[i] for i in sorted(kept)]

    reference_boxes = [edge.bounding_box(optimal=False) for edge in references]
    return [
        edge
        for edge, box in zip(edges, boxes)
        if not any(
            box.intersects(reference_box, tolerance)
            and edge.is_subset_of(reference, tolerance)
            for reference, reference_box in zip(references, reference_boxes)
        )
    ]


def _merge_edges(edges: list[Edge], tolerance: float) -> list[Edge]:
    """Merge every pair of edges that lie on the same curve and touch or overlap"""
    merged = list(edges)
    boxes = [edge.bounding_box(optimal=False) for edge in merged]
    i = 0
    while i < len(merged):
        j = i + 1
        while j < len(merged):
            both = (
                merged[i].merge(merged[j], tolerance)
                if boxes[i].intersects(boxes[j], tolerance)
                else None
            )
            if both is None:
                j += 1
                continue
            # Grow edge i and check it again against everything after it
            merged[i], boxes[i] = both, both.bounding_box(optimal=False)
            del merged[j], boxes[j]
            j = i + 1
        i += 1
    return merged


class Mixin1D(Shape[TOPODS]):
    """Methods to add to the Edge and Wire classes"""

    # ---- Properties ----

    @property
    def _dim(self) -> int:
        """Dimension of Edges and Wires"""
        return 1

    @property
    def is_closed(self) -> bool:
        """Are the start and end points equal?"""
        if self.is_empty:
            raise ValueError("Can't determine if empty Edge or Wire is closed")
        return BRep_Tool.IsClosed_s(self.wrapped)

    @property
    def is_forward(self) -> bool:
        """Does the Edge/Wire loop forward or reverse"""
        if self.is_empty:
            raise ValueError("Can't determine direction of empty Edge or Wire")
        return self.wrapped.Orientation() == TopAbs_Orientation.TopAbs_FORWARD

    @property
    def convexity(self) -> Convexity:
        """How the shape this edge was selected from sits around it.

        An edge of a solid or shell is a crease between two faces, and the
        dihedral angle through the material says which way the crease turns:
        ``CONVEX`` on the outer edge of a box, ``CONCAVE`` at the inner corner
        of a pocket, ``SMOOTH`` where a fillet meets the face it blends into.
        The angle is sampled along the edge, so one that turns one way at one
        end and the other way at the other is a ``SADDLE``. A seam edge, with
        the same face on both sides, is ``SMOOTH``.

        The faces come from ``topo_parent``, so the edge has to have been
        selected from a shape rather than built on its own. See
        :class:`~build_enums.Convexity`.

        Raises:
            ValueError: the edge has no ``topo_parent``; it lies on one face
                only, as a boundary edge of a face or open shell does; or more
                than two faces meet at it
        """
        faces = topo_explore_connected_faces(self)
        if len(faces) == 1:
            if _edge_is_seam_of(self.wrapped, faces[0]):
                return Convexity.SMOOTH
            raise ValueError(
                "this edge lies on one face only, so there is no crease to "
                "classify - convexity needs an edge shared by two faces"
            )
        if len(faces) != 2:
            raise ValueError(
                f"{len(faces)} faces meet at this edge - convexity needs exactly two"
            )
        return _dihedral_convexity(self.wrapped, faces[0], faces[1])

    @property
    def is_interior(self) -> bool:
        """Is this a concave edge of the shape it was selected from?

        Equivalent to ``edge.convexity == Convexity.CONCAVE``: the material
        closes around the edge by more than half a turn, as at the inner
        corner of a pocket. See :attr:`convexity`.

        Raises:
            ValueError: the edge cannot be classified, see :attr:`convexity`
        """
        return self.convexity == Convexity.CONCAVE

    @property
    def length(self) -> float:
        """Edge or Wire length"""
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(self.wrapped, props)
        return props.Mass()

    @property
    def radius(self) -> float:
        """Calculate the radius.

        Note that when applied to a Wire, the radius is simply the radius of the first edge.

        Args:

        Returns:
          radius

        Raises:
          ValueError: if kernel can not reduce the shape to a circular edge

        """
        geom = self.geom_adaptor()
        if isinstance(geom, BRepAdaptor_CompCurve):
            # Wire: delegate to the first edge (CompCurve reports OtherCurve)
            # pylint: disable=[no-member]
            return self.edges().first.radius
        if geom.GetType() != GeomAbs_Circle:
            raise ValueError("Shape could not be reduced to a circle")
        return geom.Circle().Radius()

    @property
    def volume(self) -> float:
        """volume - the volume of this Edge or Wire, which is always zero"""
        return 0.0

    def mass(self, mass_unit: Unit = Unit.G, length_unit: Unit = Unit.MM) -> float:
        """mass - the mass of this Edge or Wire, which is always zero"""
        del mass_unit, length_unit  # a 1D shape has no mass to express in them
        return 0.0

    # ---- Class Methods ----

    @classmethod
    def extrude(
        cls, obj: Shape, direction: VectorLike
    ) -> Edge | Face | Shell | Solid | Compound:
        """Unused - only here because Mixin1D is a subclass of Shape"""
        return NotImplemented

    # ---- Static Methods ----

    @staticmethod
    def _to_param(edge_wire: Mixin1D, value: float | VectorLike, name: str) -> float:
        """Convert a float or VectorLike into a curve parameter."""
        if isinstance(value, (int, float)):
            return float(value)
        try:
            point = Vector(value)
        except TypeError as exc:
            raise TypeError(
                f"{name} must be a float or VectorLike, not {value!r}"
            ) from exc
        return edge_wire.param_at_point(point)

    # ---- Instance Methods ----

    @overload
    def __add__(self, other: None) -> Self: ...
    @overload
    def __add__(self, other: Shape | Iterable[Shape]) -> Edge | Wire | Curve: ...
    def __add__(
        self, other: None | Shape | Iterable[Shape]
    ) -> Edge | Wire | Curve | Self:
        """fuse shape to wire/edge operator +"""

        # Convert `other` to list of base topods objects and filter out None values
        if other is None:
            topods_summands = []
        else:
            topods_summands = [
                shape
                # for o in (other if isinstance(other, (list, tuple)) else [other])
                for o in ([other] if isinstance(other, Shape) else other)
                for shape in get_top_level_topods_shapes(o.wrapped if o else None)
            ]
        # If there is nothing to add return the original object
        if not topods_summands:
            return self

        if not all(topods_dim(summand) == 1 for summand in topods_summands):
            raise ValueError("Only shapes with the same dimension can be added")

        # Convert back to Edge/Wire objects now that it's safe to do so
        summands = ShapeList(
            [tcast(Edge | Wire, Mixin1D.cast(s)) for s in topods_summands]
        )
        summand_edges = [e for summand in summands for e in summand.edges()]
        brought = [s.wrapped for s in summands]

        # An edge lying on another connects to it at the end they share, so
        # joining would keep both, one on top of the other; a fuse merges them
        own_edges = [] if self.is_empty else list(self.edges())
        doubled = any(
            shorter.is_subset_of(longer)
            for index, summand_edge in enumerate(summand_edges)
            for placed in own_edges + summand_edges[:index]
            for shorter, longer in [
                sorted((summand_edge, placed), key=lambda edge: edge.length)
            ]
        )

        if self.is_empty:  # an empty object
            if len(summands) == 1:
                sum_shape: Edge | Wire | Shape = summands[0]
            else:
                try:
                    if doubled:
                        raise ValueError("Edges lying on one another are fused")
                    sum_shape = _joined_wire(summand_edges, [], brought)
                except (ValueError, RuntimeError, Standard_ConstructionError):
                    # pylint: disable=[no-member]
                    sum_shape = summands.first.fuse(*summands[1:])
                    if sum_shape._history is not None:
                        sum_shape._history.with_inputs([], brought)
        else:
            try:
                if doubled:
                    raise ValueError("Edges lying on one another are fused")
                sum_shape = _joined_wire(
                    self.edges() + ShapeList(summand_edges), [self.wrapped], brought
                )
            except (ValueError, RuntimeError, Standard_ConstructionError):
                sum_shape = self.fuse(*summands)

        if SkipClean.clean:
            sum_shape = sum_shape.clean()

        # If there is only one Edge, return that, with the record of how it was made
        if len(sum_shape.edges()) == 1:
            sum_shape = sum_shape.edge()._made_by(sum_shape._history)  # type: ignore

        return sum_shape

    def __matmul__(self, position: float) -> Vector:
        """Position on wire operator @"""
        return self.position_at(position)

    def __mod__(self, position: float) -> Vector:
        """Tangent on wire operator %"""
        return self.tangent_at(position)

    def __xor__(self, position: float) -> Location:
        """Location on wire caret operator ^"""
        return self.location_at(position)

    def center(self, center_of: CenterOf = CenterOf.GEOMETRY) -> Vector:
        """Center of object

        Return the center based on center_of

        Args:
            center_of (CenterOf, optional): centering option. Defaults to CenterOf.GEOMETRY.

        Returns:
            Vector: center
        """
        self._needs_geometry("center")
        if center_of == CenterOf.GEOMETRY:
            middle = self.position_at(0.5)
        elif center_of == CenterOf.MASS:
            properties = GProp_GProps()
            BRepGProp.LinearProperties_s(self.wrapped, properties)
            middle = Vector(properties.CentreOfMass())
        else:  # center_of == CenterOf.BOUNDING_BOX:
            middle = self.bounding_box().center()
        return middle

    def common_plane(
        self, *lines: Edge | Wire | None, tolerance: float = TOLERANCE
    ) -> None | Plane:
        """common_plane

        Find the plane containing all the edges/wires (including self). If there
        is no common plane return None. If the edges are coaxial, select one
        of the infinite number of valid planes.

        Args:
            lines (sequence of Edge | Wire): edges in common with self
            tolerance (float): amount lines can deviate from plane. Defaults to TOLERANCE.

        Returns:
            None |  Plane: Either the common plane or None
        """
        # Note: BRepLib_FindSurface is not helpful as it requires the
        # Edges to form a surface perimeter.
        points: list[Vector] = []
        all_lines: list[Edge | Wire] = [
            line for line in [self, *lines] if line is not None
        ]
        if any(not isinstance(line, (Edge, Wire)) for line in all_lines):
            raise ValueError("Only Edges or Wires are valid")
        if any(line.is_empty for line in all_lines):
            return None  # nothing lies in no plane

        result = None
        # Are they all co-axial - if so, select one of the infinite planes
        all_edges: list[Edge] = [e for l in all_lines for e in l.edges()]
        if all(e.geom_type == GeomType.LINE for e in all_edges):
            as_axis = [Axis(e @ 0, e % 0) for e in all_edges]
            if all(a0.is_coaxial(a1) for a0, a1 in combinations(as_axis, 2)):
                origin = as_axis[0].position
                x_dir = as_axis[0].direction
                z_dir = Plane(as_axis[0]).x_dir
                result = Plane(origin, z_dir=z_dir)

        if result is None:  # not coaxial
            # Shorten any infinite lines (from converted Axis)
            normal_lines = list(filter(lambda line: line.length <= 1e50, all_lines))
            infinite_lines = filter(lambda line: line.length > 1e50, all_lines)
            shortened_lines = [l.trim_to_length(0.5, 10) for l in infinite_lines]
            all_lines = normal_lines + shortened_lines

            for line in all_lines:
                num_points = 2 if line.geom_type == GeomType.LINE else 8
                points.extend(
                    [line.position_at(i / (num_points - 1)) for i in range(num_points)]
                )
            points = list(dict.fromkeys(points))  # unique points, preserving deterministic order
            extreme_areas = {}
            for subset in combinations(points, 3):
                vector1 = subset[1] - subset[0]
                vector2 = subset[2] - subset[0]
                area = 0.5 * (vector1.cross(vector2).length)
                extreme_areas[area] = subset
            # The points that create the largest area make the most accurate plane
            extremes = extreme_areas[sorted(list(extreme_areas.keys()))[-1]]

            # Create a plane from these points
            x_dir = (extremes[1] - extremes[0]).normalized()
            z_dir = (extremes[2] - extremes[0]).cross(x_dir)
            try:
                c_plane = Plane(
                    origin=(sum(extremes, Vector(0, 0, 0)) / 3), z_dir=z_dir
                )
            except ValueError:
                # There is no valid common plane
                result = None
            else:
                # Are all of the points on the common plane
                common = all(c_plane.contains(p, tolerance) for p in points)
                result = c_plane if common else None

        if result is None:
            return result

        # Center the plane on the lines
        # pylint: disable=consider-using-generator
        global_center = sum(
            [e.position_at(0.5) for e in all_lines], start=Vector(0, 0, 0)
        ) / len(all_lines)
        center_axis = Axis(global_center, result.z_dir)
        plane_origin = result.intersect(center_axis)
        assert isinstance(plane_origin, Vector)

        return result.shift_origin(plane_origin)

    def curvature_comb(
        self, count: int = 100, max_tooth_size: float | None = None
    ) -> ShapeList[Edge]:
        """
        Build a *curvature comb* for a planar (XY) 1D curve.

        A curvature comb is a set of short line segments (“teeth”) erected
        perpendicular to the curve that visualize the signed curvature κ(u).
        Tooth length is proportional to the magnitude of κ and the direction
        encodes the sign (left normal for κ>0, right normal for κ<0). This is
        useful for inspecting fairness and continuity (C0/C1/C2) of edges and
        wires.

        Args:
            count (int, optional): Number of uniformly spaced samples over the normalized
                parameter. Increase for a denser comb. Defaults to 100.
            max_tooth_size (float | None, optional): Maximum tooth height in model units.
                If None, set to 10% maximum curve dimension. Defaults to None.

        Raises:
            ValueError: Empty curve.
            ValueError: If the curve is not planar on `Plane.XY`.

        Returns:
            ShapeList[Edge]: A list of short `Edge` objects (lines) anchored on the curve
            and oriented along the left normal `n̂ = normalize(t) × +Z`.

        Notes:
            - On circles, κ = 1/R so tooth length is constant.
            - On straight segments, κ = 0 so no teeth are drawn.
            - At inflection points κ→0 and the tooth flips direction.
            - At C0 corners the tangent is discontinuous; nearby teeth may jump.
              C1 yields continuous direction; C2 yields continuous magnitude as well.

        Example:
            >>> comb = my_wire.curvature_comb(count=200, max_tooth_size=2.0)
            >>> show(my_wire, Curve(comb))

        """
        if self.is_empty:
            raise ValueError("Can't create curvature_comb for empty curve")
        pln = self.common_plane()
        if pln is None or not isclose(abs(pln.z_dir.Z), 1.0, abs_tol=TOLERANCE):
            raise ValueError("curvature_comb only works for curves on Plane.XY")

        # If periodic the first and last tooth would be the same so skip them
        u_values = np.linspace(0, 1, count, endpoint=not self.is_closed)

        # first pass: gather kappas for scaling
        kappas = []
        tangents, curvatures = [], []
        for u in u_values:
            tangent = self.derivative_at(u, 1)
            curvature = self.derivative_at(u, 2)
            tangents.append(tangent)
            curvatures.append(curvature)
            cross = tangent.cross(curvature)
            kappa = cross.length / (tangent.length**3 + TOLERANCE)
            # signed for XY:
            sign = 1.0 if cross.Z >= 0 else -1.0
            kappas.append(sign * kappa)

        # choose a scale so the tallest tooth is max_tooth_size
        max_kappa_size = max(TOLERANCE, max(abs(k) for k in kappas))
        curve_size = max(self.bounding_box().size)
        max_tooth_size = (
            max_tooth_size if max_tooth_size is not None else curve_size / 10
        )
        scale = max_tooth_size / max_kappa_size

        comb_edges = ShapeList[Edge]()
        for u, kappa, tangent in zip(u_values, kappas, tangents):
            # Avoid tiny teeth
            if abs(length := scale * kappa) < TOLERANCE:
                continue
            pnt_on_curve = self @ u
            # left normal in XY (principal normal direction for a planar curve)
            kappa_dir = tangent.normalized().cross(Vector(0, 0, 1))
            comb_edges.append(
                Edge.make_line(pnt_on_curve, pnt_on_curve + length * kappa_dir)
            )

        return comb_edges

    def derivative_at(
        self,
        position: float | VectorLike,
        order: int = 2,
        position_mode: PositionMode = PositionMode.PARAMETER,
    ) -> Vector:
        """Derivative At

        Generate a derivative along the underlying curve.

        Args:
            position (float | VectorLike): distance, parameter value or point
            order (int): derivative order. Defaults to 2
            position_mode (PositionMode, optional): position calculation mode. Defaults to
                PositionMode.PARAMETER.

        Raises:
            ValueError: position must be a float or a point

        Returns:
            Vector: position on the underlying curve
        """
        if isinstance(position, (float, int)):
            comp_curve, occt_param, closest_forward = self._occt_param_at(
                position, position_mode
            )
        else:
            try:
                point_on_curve = Vector(position)
            except Exception as exc:
                raise ValueError("position must be a float or a point") from exc
            if isinstance(self, Wire):
                closest = min(self.edges(), key=lambda e: e.distance_to(point_on_curve))
            else:
                closest = self
            u_value = closest.param_at_point(point_on_curve)
            comp_curve, occt_param, closest_forward = closest._occt_param_at(u_value)

        derivative_gp_vec = comp_curve.DN(occt_param, order)
        if derivative_gp_vec.Magnitude() == 0:
            return Vector(0, 0, 0)

        derivative = Vector(derivative_gp_vec)
        # Potentially flip the direction of the derivative
        if order % 2 == 1:
            if isinstance(self, Wire):
                edge_same_as_wire = closest_forward == self.is_forward
                derivative = derivative if edge_same_as_wire else -derivative
            else:
                derivative = derivative if self.is_forward else -derivative

        return derivative

    def end_point(self) -> Vector:
        """The end point of this edge.

        Note that circles may have identical start and end points.
        """
        curve = self.geom_adaptor()
        umax = curve.LastParameter() if self.is_forward else curve.FirstParameter()

        return Vector(curve.Value(umax))

    def _intersect(
        self,
        other: Shape | Vector | Location | Axis | Plane,
        tolerance: float = 1e-6,
        include_touched: bool = False,
    ) -> ShapeList | None:
        """Single-object intersection for Edge/Wire.

        Returns same-dimension overlap or crossing geometry:
        - 1D + 1D → Edge (collinear overlap) + Vertex (crossing)
        - 1D + Face/Solid/Compound → delegates to other._intersect(self)

        Args:
            other: Shape or geometry object to intersect with
            tolerance: tolerance for intersection detection
            include_touched: if True, include boundary contacts
                (only relevant when Solids are involved)
        """
        # Convert geometry objects to shapes
        if isinstance(other, Vector):
            other = Vertex(other)
        elif isinstance(other, Location):
            other = Vertex(other.position)
        elif isinstance(other, Axis):
            other = Edge(other)

        results: ShapeList = ShapeList()

        # Trim infinite edges before OCCT operations
        if isinstance(other, Edge) and other.is_infinite:
            bbox = self.bounding_box(optimal=False)
            other = other.trim_infinite(
                bbox.diagonal + (other.center() - bbox.center()).length
            )

        # 1D + Plane: run Section directly with OCP Face
        if isinstance(other, Plane):
            face: Shape = Shape(BRepBuilderAPI_MakeFace(other.wrapped).Face())
            section = self._bool_op_list((self,), (face,), BRepAlgoAPI_Section())
            results.extend(section.expand())

        # 1D + 1D: Common (collinear overlap) + Section (crossing vertices)
        elif isinstance(other, (Edge, Wire)):
            common = self._bool_op_list((self,), (other,), BRepAlgoAPI_Common())
            results.extend(common.expand())
            section = self._bool_op_list((self,), (other,), BRepAlgoAPI_Section())
            # Extract vertices from section (edges already in Common for wires)
            for shape in section:
                if isinstance(shape, Vertex) and not shape.is_empty:
                    results.append(shape)

        # 1D + Vertex: point containment on edge
        elif isinstance(other, Vertex):
            if other.distance_to(self) <= tolerance:
                results.append(other)

        # Delegate to higher-order shapes (Face, Solid, etc.)
        else:
            result = other._intersect(self, tolerance, include_touched)
            if result:
                results.extend(result)

        return results if results else None

    def location_at(
        self,
        distance: float,
        position_mode: PositionMode = PositionMode.PARAMETER,
        frame_method: FrameMethod = FrameMethod.FRENET,
        x_dir: VectorLike | None = None,
    ) -> Location:
        """Locations along curve

        Generate a location along the underlying curve (also available via the
        caret operator ``^``, e.g., ``edge ^ 0.5``).

        Args:
            distance (float): normalized parameter or length value
            position_mode (PositionMode, optional): position calculation mode.
                Defaults to PositionMode.PARAMETER.
            frame_method (FrameMethod, optional): moving frame calculation method.
                The FRENET frame can “twist” or flip unexpectedly, especially near flat
                spots. The CORRECTED frame behaves more like a “camera dolly” or
                sweep profile would — it's smoother and more stable. Both are
                worked out on one edge at a time, so along a Wire the frame can
                roll about the tangent from one edge to the next. The CONTINUOUS
                frame is the CORRECTED frame carried from edge to edge without
                that roll, as a section swept along the Wire is carried; on an
                Edge it is the CORRECTED frame. Defaults to FrameMethod.FRENET.
            x_dir (VectorLike, optional): override the x_dir to help with plane
                creation along a 1D shape. Must be perpendicular to shapes tangent.
                Defaults to None.

        Note:
            Numeric values are normally within the shape: ``[0.0, 1.0]`` in
            parameter mode or ``[0.0, length]`` in length mode. Values outside
            that range extrapolate or wrap on an Edge where its underlying curve
            supports it, while a Wire clamps them to its first or last point.

        Returns:
            Location: A Location object representing local coordinate system
                at the specified distance.
        """
        curve = self.geom_adaptor()

        if frame_method == FrameMethod.CONTINUOUS:
            if isinstance(self, Wire) and x_dir is None:
                return self._continuous_location(distance, position_mode)
            # One edge has nothing to carry, and an x_dir sets the roll itself
            frame_method = FrameMethod.CORRECTED

        # param_at and _occt_param_at measure a reversed shape from its other end
        if isinstance(self, Wire):
            if frame_method == FrameMethod.CORRECTED:
                # BRep_CompCurve parameter
                if position_mode == PositionMode.PARAMETER:
                    param = self.param_at(distance)
                else:
                    param = self.param_at(distance / self.length)
            else:
                # A BRep_Curve parameter taken from a Edge based curve
                if position_mode == PositionMode.PARAMETER:
                    curve, param, _ = self._occt_param_at(
                        distance * self.length, PositionMode.LENGTH
                    )
                else:
                    curve, param, _ = self._occt_param_at(distance, PositionMode.LENGTH)

        else:  # Edge
            if position_mode == PositionMode.PARAMETER:
                param = self.param_at(distance)
            else:
                param = self.param_at(distance / self.length)
            curve = self.geom_adaptor()

        law: GeomFill_TrihedronLaw
        if frame_method == FrameMethod.FRENET:
            law = GeomFill_Frenet()
        else:
            law = GeomFill_CorrectedFrenet()
        law.SetCurve(curve)
        return self._frame_location(curve, param, law, x_dir)

    def _frame_location(
        self,
        curve: BRepAdaptor_Curve | BRepAdaptor_CompCurve,
        param: float,
        law: GeomFill_TrihedronLaw,
        x_dir: VectorLike | None,
    ) -> Location:
        """The Location at a curve parameter, framed by a trihedron law on that curve"""
        tangent, normal, binormal = gp_Vec(), gp_Vec(), gp_Vec()
        law.D0(param, tangent, normal, binormal)
        pnt = curve.Value(param)
        transformation = gp_Trsf()
        if x_dir is not None:
            try:
                transformation.SetTransformation(
                    gp_Ax3(pnt, gp_Dir(tangent.XYZ()), Vector(x_dir).to_dir()), gp_Ax3()
                )
            except Standard_ConstructionError as exc:
                raise ValueError(
                    f"Unable to create location with given x_dir {x_dir}. "
                    f"x_dir must be perpendicular to shape's tangent "
                    f"{tuple(Vector(tangent))}."
                ) from exc
        else:
            transformation.SetTransformation(
                gp_Ax3(pnt, gp_Dir(tangent.XYZ()), gp_Dir(normal.XYZ())), gp_Ax3()
            )
        loc = Location(TopLoc_Location(transformation))
        if self.is_forward:
            return loc
        return -loc

    def locations(
        self,
        distances: Iterable[float] | None = None,
        position_mode: PositionMode = PositionMode.PARAMETER,
        frame_method: FrameMethod = FrameMethod.FRENET,
        x_dir: VectorLike | None = None,
        deflection: float | None = None,
    ) -> list[Location]:
        """Locations along curve

        Generate locations along the curve, either at the given ``distances``
        or, with ``deflection``, wherever the curve needs one for the polygon
        through the locations to stay within that distance of it. Deflection
        gives a wire with many edges its locations in one pass over the whole
        curve, where each distance is located on its own.

        Args:
            distances (Iterable[float] | None, optional): distance or parameter
                values. Defaults to None.
            position_mode (PositionMode, optional): position calculation mode only
                applies when using distances. Defaults to PositionMode.PARAMETER.
            frame_method (FrameMethod, optional): moving frame calculation method.
                Defaults to FrameMethod.FRENET.
            x_dir (VectorLike, optional): override the x_dir to help with plane
                creation along a 1D shape. Must be perpendicular to shapes tangent.
                Defaults to None.
            deflection (float | None, optional): maximum deflection between the
                curve and the polygon through the locations. Defaults to None.

        Raises:
            ValueError: neither distances nor deflection given

        Returns:
            list[Location]: A list of Location objects representing local coordinate
                systems along the curve.
        """
        if deflection is not None:
            curve, params = self._deflection_parameters(deflection)
            law: GeomFill_TrihedronLaw
            if frame_method == FrameMethod.FRENET:
                law = GeomFill_Frenet()
            else:
                law = GeomFill_CorrectedFrenet()
            law.SetCurve(curve)
            return [self._frame_location(curve, p, law, x_dir) for p in params]
        if distances is not None:
            return [
                self.location_at(d, position_mode, frame_method, x_dir)
                for d in distances
            ]
        raise ValueError("Either distances or deflection must be provided")

    def normal(self) -> Vector:
        """Calculate the normal Vector. Only possible for planar curves.

        :return: normal vector

        Args:

        Returns:

        """
        if self.is_empty:
            raise ValueError("Can't find normal of empty edge/wire")

        curve = self.geom_adaptor()
        gtype = self.geom_type

        if gtype == GeomType.CIRCLE:
            circ = curve.Circle()
            return_value = Vector(circ.Axis().Direction())
        elif gtype == GeomType.ELLIPSE:
            ell = curve.Ellipse()
            return_value = Vector(ell.Axis().Direction())
        else:
            find_surface = BRepLib_FindSurface(self.wrapped, OnlyPlane=True)
            surf = find_surface.Surface()

            if isinstance(surf, Geom_Plane):
                pln = surf.Pln()
                return_value = Vector(pln.Axis().Direction())
            else:
                raise ValueError("Normal not defined")

        return return_value

    def offset_2d(
        self,
        distance: float,
        kind: Kind = Kind.ARC,
        side: Side = Side.BOTH,
        closed: bool = True,
        plane: Plane | None = None,
        as_bspline: bool = True,
    ) -> Edge | Wire:
        """2d Offset

        Offsets a planar edge/wire within its plane.

        Left and right are those of someone travelling along the edge/wire from
        its start with the normal of the plane pointing up. The plane is
        ``plane`` if given, otherwise the one the edge/wire lies in, with its
        normal taken from the location of the edge/wire or from Plane.XY where
        one of them matches. A straight edge/wire lies in many planes: that of
        its location is used if the line is in it, then Plane.XY.

        The offset of a line is a line and that of a circle is a circle, but
        the offset of any other curve is not a curve of the same kind. The
        kernel describes it as an offset curve: the original curve and a
        distance. By default each of these is replaced by a B-spline within a
        tenth of TOLERANCE of it, as some operations - STEP export among them -
        cannot handle offset curves.

        Args:
            distance (float): distance from edge/wire to offset
            kind (Kind, optional): offset corner transition. Defaults to Kind.ARC.
            side (Side, optional): side to place offset. Defaults to Side.BOTH.
            closed (bool, optional): if Side!=BOTH, close the LEFT or RIGHT
                offset of an open edge/wire. Defaults to True.
            plane (Plane, optional): plane of the offset. Needed for a straight
                edge/wire that is in neither the plane of its location nor
                Plane.XY, and to set which side is left where the normal can't
                be found. Defaults to None.
            as_bspline (bool, optional): replace the kernel's offset curves with
                B-splines; when False they are returned as they are, with a
                geom_type of GeomType.OFFSET. Defaults to True.
        Raises:
            RuntimeError: 2D offset calculation failed
            RuntimeError: Multiple Wires generated
            RuntimeError: Unexpected result type
            ValueError: Nothing is left of the offset on the requested side

        Returns:
            Wire: offset wire
        """
        # pylint: disable=too-many-locals, too-many-branches, too-many-statements
        kind_dict = {
            Kind.ARC: GeomAbs_JoinType.GeomAbs_Arc,
            Kind.INTERSECTION: GeomAbs_JoinType.GeomAbs_Intersection,
            Kind.TANGENT: GeomAbs_JoinType.GeomAbs_Tangent,
        }
        line = self if isinstance(self, Wire) else Wire([self])
        line_edges = line.edges()
        start = line.position_at(0)
        tangent = line.tangent_at(0)
        start_axis = Axis(start, tangent)
        is_straight = all(
            edge.geom_type == GeomType.LINE
            and Axis(edge @ 0, edge % 0).is_coaxial(start_axis)
            for edge in line_edges
        )

        # The normal of the plane of the offset. The edge/wire fixes the plane
        # but not which way its normal points, and a straight one doesn't fix
        # the plane either, so both are settled by the location the edge/wire
        # carries from the plane it was made on, or failing that by Plane.XY.
        references = [
            self.location.z_axis.direction,
            line_edges[0].location.z_axis.direction,
            Vector(0, 0, 1),
        ]
        normal: Vector | None = None
        if plane is not None:
            normal = plane.z_dir
        elif is_straight:
            for reference in references:
                if abs(reference.dot(tangent)) < TOLERANCE:
                    normal = reference
                    break
        else:
            own_plane = line.common_plane()
            if own_plane is not None:
                normal = own_plane.z_dir
                for reference in references:
                    if abs(normal.dot(reference)) > 1 - TOLERANCE:
                        normal = reference
                        break

        signed_distance = distance
        if side != Side.BOTH and line.is_closed and normal is not None:
            # The kernel offsets a closed wire outwards for a positive distance.
            # Which side is the outside depends on the way round the wire runs.
            steps = max(16, 8 * len(line_edges))
            points = [line.position_at(i / steps) for i in range(steps)]
            twice_area = sum(
                (points[i] - points[0]).cross(points[i + 1] - points[0]).dot(normal)
                for i in range(1, steps - 1)
            )
            left_is_outside = twice_area < 0
            outwards = left_is_outside == (side == Side.LEFT)
            signed_distance = abs(distance) if outwards else -abs(distance)

        # Avoiding a bug when the wire contains a single Edge
        if len(line_edges) == 1:
            edge = line_edges[0]
            # pylint: disable=[no-member]
            edges = [edge.trim(0.0, 0.5), edge.trim(0.5, 1.0)]
            topods_wire = Wire(edges).wrapped
        else:
            topods_wire = line.wrapped
        assert topods_wire is not None

        offset_builder = BRepOffsetAPI_MakeOffset()
        if is_straight and normal is not None:
            # A straight line has no plane of its own to offset within
            spine = BRepBuilderAPI_MakeFace(Plane(start, z_dir=normal).wrapped).Face()
            offset_builder.Init(spine, kind_dict[kind])
        else:
            offset_builder.Init(kind_dict[kind])
        # offset_builder.SetApprox(True)
        offset_builder.AddWire(topods_wire)
        offset_builder.Perform(signed_distance)
        if not offset_builder.IsDone():
            raise RuntimeError(f"2D offset failed with distance {distance}")

        obj = downcast(offset_builder.Shape())
        if isinstance(obj, TopoDS_Compound):
            obj = unwrap_topods_compound(obj, fully=True)
        if isinstance(obj, TopoDS_Wire):
            offset_wire = Wire(obj)
            if as_bspline:
                offset_wire = _offset_curves_to_bsplines(offset_wire)
        else:  # Likely multiple Wires were generated
            raise RuntimeError("Unexpected result type")

        if side != Side.BOTH and not line.is_closed:
            # Find and remove the end arcs
            endpoints = (line.position_at(0), line.position_at(1))
            offset_edges = offset_wire.edges().filter_by(
                lambda e: (
                    e.geom_type == GeomType.CIRCLE
                    and any((e.arc_center - pt).length < TOLERANCE for pt in endpoints)
                ),
                reverse=True,
            )
            wires = edges_to_wires(offset_edges)
            if normal is None:
                centers = [w.position_at(0.5) for w in wires]
                angles = [
                    line.tangent_at(0).get_signed_angle(c - line.position_at(0))
                    for c in centers
                ]
                if side == Side.LEFT:
                    offset_wire = wires[int(angles[0] > angles[1])]
                else:
                    offset_wire = wires[int(angles[0] <= angles[1])]
            else:
                # Each side starts beside the start of the line, to its left or
                # right. A side can be missing: offsetting an arc by more than
                # its radius leaves nothing on the inside.
                to_the_left = normal.cross(tangent)
                on_side = []
                for wire in wires:
                    beside_start = min(
                        (wire.position_at(0), wire.position_at(1)),
                        key=lambda end: (end - start).length,
                    )
                    is_left = (beside_start - start).dot(to_the_left) > 0
                    if is_left == (side == Side.LEFT):
                        on_side.append(wire)
                if not on_side:
                    raise ValueError(
                        f"Nothing is left of an offset of {distance} on the "
                        f"{side.name} side - reduce the distance or use the "
                        "other side"
                    )
                offset_wire = on_side[0]

            if closed:
                self0 = line.position_at(0)
                self1 = line.position_at(1)
                end0 = offset_wire.position_at(0)  # pylint: disable=no-member
                end1 = offset_wire.position_at(1)  # pylint: disable=no-member
                if (self0 - end0).length - abs(distance) <= TOLERANCE:
                    edge0 = Edge.make_line(self0, end0)
                    edge1 = Edge.make_line(self1, end1)
                else:
                    edge0 = Edge.make_line(self0, end1)
                    edge1 = Edge.make_line(self1, end0)
                offset_wire = Wire(
                    line.edges() + offset_wire.edges() + ShapeList([edge0, edge1])
                )

        offset_edges = offset_wire.edges()
        return offset_edges[0] if len(offset_edges) == 1 else offset_wire

    def perpendicular_line(
        self, length: float, u_value: float, plane: Plane = Plane.XY
    ) -> Edge:
        """perpendicular_line

        Create a line on the given plane perpendicular to and centered on beginning of self

        Args:
            length (float): line length
            u_value (float): position along line between 0.0 and 1.0
            plane (Plane, optional): plane containing perpendicular line. Defaults to Plane.XY.

        Returns:
            Edge: perpendicular line
        """
        start = self.position_at(u_value)
        local_plane = Plane(
            origin=start, x_dir=self.tangent_at(u_value), z_dir=plane.z_dir
        )
        line = Edge.make_line(
            start + local_plane.y_dir * length / 2,
            start - local_plane.y_dir * length / 2,
        )
        return line

    def position_at(
        self, position: float, position_mode: PositionMode = PositionMode.PARAMETER
    ) -> Vector:
        """Position At

        Generate a position along the underlying 1D shape.

        Args:
            position (float): normalized parameter or length value
            position_mode (PositionMode, optional): position calculation mode. Defaults to
                PositionMode.PARAMETER.

        Note:
            Numeric values are normally within the shape: ``[0.0, 1.0]`` in
            parameter mode or ``[0.0, length]`` in length mode. Values outside
            that range extrapolate or wrap on an Edge where its underlying curve
            supports it, while a Wire clamps them to its first or last point.

        Returns:
            Vector: position on the underlying curve
        """
        # Find the TopoDS_Edge and parameter on that edge at given position
        edge_curve_adaptor, occt_edge_param, _ = self._occt_param_at(
            position, position_mode
        )

        return Vector(edge_curve_adaptor.Value(occt_edge_param))

    def positions(
        self,
        distances: Iterable[float] | None = None,
        position_mode: PositionMode = PositionMode.PARAMETER,
        deflection: float | None = None,
    ) -> list[Vector]:
        """Positions along curve

        Generate positions along the underlying curve

        Args:
            distances (Iterable[float] | None, optional): distance or parameter values.
                Defaults to None.
            position_mode (PositionMode, optional): position calculation mode only applies
                when using distances. Defaults to PositionMode.PARAMETER.
            deflection (float | None, optional): maximum deflection between the curve and
                the polygon that results from the computed points. Defaults to None.


        Returns:
            list[Vector]: positions along curve
        """
        if deflection is not None:
            curve, params = self._deflection_parameters(deflection)
            return [Vector(curve.Value(p)) for p in params]
        if distances is not None:
            return [self.position_at(d, position_mode) for d in distances]
        raise ValueError("Either distances or deflection must be provided")

    def _deflection_parameters(
        self, deflection: float
    ) -> tuple[BRepAdaptor_Curve | BRepAdaptor_CompCurve, list[float]]:
        """The curve and the parameters along it that keep a polygon through
        them within ``deflection`` of the curve"""
        curve: BRepAdaptor_Curve | BRepAdaptor_CompCurve = self.geom_adaptor()
        # GCPnts_UniformDeflection provides the best results but is limited
        if curve.Continuity() in (GeomAbs_C2, GeomAbs_C3, GeomAbs_CN):
            discretizer: GCPnts_UniformDeflection | GCPnts_QuasiUniformDeflection = (
                GCPnts_UniformDeflection()
            )
        else:
            discretizer = GCPnts_QuasiUniformDeflection()

        discretizer.Initialize(
            curve,
            deflection,
            curve.FirstParameter(),
            curve.LastParameter(),
        )
        if not discretizer.IsDone() or discretizer.NbPoints() == 0:
            raise RuntimeError("Deflection calculation failed")
        return curve, [
            discretizer.Parameter(i + 1) for i in range(discretizer.NbPoints())
        ]

    @deprecated("project is deprecated; use project_to_shape instead.")
    def project(
        self, face: Face, direction: VectorLike, closest: bool = True
    ) -> Edge | Wire | ShapeList[Edge | Wire]:
        """Project onto a face along the specified direction

        .. deprecated::
            Use :meth:`project_to_shape` instead; ``[0]`` of its result is the
            nearest piece.

        Args:
          face: Face:
          direction: VectorLike:
          closest: bool:  (Default value = True)

        Returns:

        """
        if self.is_empty or not face:
            raise ValueError("Can't project an empty Edge or Wire onto empty Face")

        bldr = BRepProj_Projection(
            self.wrapped, face.wrapped, Vector(direction).to_dir()
        )
        shapes: TopoDS_Compound = bldr.Shape()

        # select the closest projection if requested
        return_value: Edge | Wire | ShapeList[Edge | Wire]

        if closest:
            dist_calc = BRepExtrema_DistShapeShape()
            dist_calc.LoadS1(self.wrapped)

            min_dist = inf

            # for shape in shapes:
            for shape in get_top_level_topods_shapes(shapes):
                dist_calc.LoadS2(shape)
                dist_calc.Perform()
                dist = dist_calc.Value()

                if dist < min_dist:
                    min_dist = dist
                    return_value = Mixin1D.cast(shape)

        else:
            return_value = ShapeList(
                Mixin1D.cast(shape) for shape in get_top_level_topods_shapes(shapes)
            )

        return return_value

    def drawing_view(
        self,
        viewpoint: VectorLike,
        up: VectorLike = (0, 0, 1),
        look_at: VectorLike | None = None,
        focus: float | None = None,
    ) -> DrawingViewOutput:
        """drawing_view

        The line drawing of this shape as seen from a viewpoint: its edges,
        split into visible and hidden by hidden-line removal.

        Each line of the drawing is returned once. Edges that lie on another
        visible edge are dropped, as are hidden edges that lie under a visible
        one, and the remaining edges that lie on the same curve and touch or
        overlap, such as the two copies of the join between unfused parts or
        the pieces of an edge split by hidden-line removal, are merged into
        one. Visible and hidden edges are merged separately.

        Edges that the kernel returns as splines but which are straight,
        circular or elliptical come back as lines, circles and ellipses.

        Args:
            viewpoint (VectorLike): where the view is taken from
            up (VectorLike, optional): direction of the view's y axis.
                Defaults to (0, 0, 1).
            look_at (VectorLike, optional): point the view is centred on.
                Defaults to None (center of shape).
            focus (float, optional): the focal length for a perspective view.
                Defaults to None (orthographic view).

        Returns:
            DrawingViewOutput: visible and hidden edges
        """

        def extract_edges(compound):
            edges = []  # List to store the extracted edges

            # Create a TopExp_Explorer to traverse the sub-shapes of the compound
            explorer = TopExp_Explorer(compound, TopAbs_ShapeEnum.TopAbs_EDGE)

            # Loop through the sub-shapes and extract edges
            while explorer.More():
                edge = downcast(explorer.Current())
                edges.append(edge)
                explorer.Next()

            return edges

        if self.is_empty:
            raise ValueError("Can't project empty edge/wire")

        # Setup the projector
        hidden_line_removal = HLRBRep_Algo()
        hidden_line_removal.Add(self.wrapped)

        eye = Vector(viewpoint)
        look_at = Vector(look_at) if look_at else self.center()
        projection_dir: Vector = (eye - look_at).normalized()
        up = Vector(up).normalized()
        camera_coordinate_system = gp_Ax2()
        camera_coordinate_system.SetAxis(gp_Ax1(eye.to_pnt(), projection_dir.to_dir()))
        camera_coordinate_system.SetYDirection(up.to_dir())
        projector = (
            HLRAlgo_Projector(camera_coordinate_system, focus)
            if focus
            else HLRAlgo_Projector(camera_coordinate_system)
        )

        hidden_line_removal.Projector(projector)
        hidden_line_removal.Update()
        hidden_line_removal.Hide()

        hlr_shapes = HLRBRep_HLRToShape(hidden_line_removal)

        # Create the visible edges
        visible_edges = []
        for edges in [
            hlr_shapes.VCompound(),
            hlr_shapes.Rg1LineVCompound(),
            hlr_shapes.OutLineVCompound(),
        ]:
            if not edges.IsNull():
                visible_edges.extend(extract_edges(downcast(edges)))

        # Create the hidden edges
        hidden_edges = []
        for edges in [
            hlr_shapes.HCompound(),
            hlr_shapes.OutLineHCompound(),
            hlr_shapes.Rg1LineHCompound(),
        ]:
            if not edges.IsNull():
                hidden_edges.extend(extract_edges(downcast(edges)))

        # Fix the underlying geometry - otherwise we will get segfaults
        for edge in visible_edges:
            BRepLib.BuildCurves3d_s(edge, TOLERANCE)
        for edge in hidden_edges:
            BRepLib.BuildCurves3d_s(edge, TOLERANCE)

        # convert to native shape objects, as lines, circles and ellipses
        # where the kernel returned those as splines
        visible = [Edge(e).to_analytic() for e in visible_edges]
        hidden = [Edge(e).to_analytic() for e in hidden_edges]

        # The kernel can return the same line more than once: in two of the
        # compounds above, once per part where unfused parts meet, or hidden
        # under a visible line. Keep each line once, as visible or as hidden.
        visible = _merge_edges(_drop_subset_edges(visible, None, TOLERANCE), TOLERANCE)
        hidden = _drop_subset_edges(hidden, visible, TOLERANCE)
        hidden = _merge_edges(hidden, TOLERANCE)

        return DrawingViewOutput(ShapeList(visible), ShapeList(hidden))

    @deprecated("project_to_viewport is deprecated; use drawing_view instead.")
    def project_to_viewport(
        self,
        viewport_origin: VectorLike,
        viewport_up: VectorLike = (0, 0, 1),
        look_at: VectorLike | None = None,
        focus: float | None = None,
    ) -> DrawingViewOutput:
        """project_to_viewport

        .. deprecated::
            Use :meth:`drawing_view` instead.
        """
        return self.drawing_view(viewport_origin, viewport_up, look_at, focus)

    def start_point(self) -> Vector:
        """The start point of this edge

        Note that circles may have identical start and end points.
        """
        curve = self.geom_adaptor()
        umin = curve.FirstParameter() if self.is_forward else curve.LastParameter()

        return Vector(curve.Value(umin))

    def tangent_angle_at(
        self,
        location_param: float = 0.5,
        position_mode: PositionMode = PositionMode.PARAMETER,
        plane: Plane = Plane.XY,
    ) -> float:
        """tangent_angle_at

        Compute the tangent angle at the specified location

        Args:
            location_param (float, optional): distance or parameter value. Defaults to 0.5.
            position_mode (PositionMode, optional): position calculation mode.
                Defaults to PositionMode.PARAMETER.
            plane (Plane, optional): plane line was constructed on. Defaults to Plane.XY.

        Returns:
            float: angle in degrees between 0 and 360
        """
        tan_vector = self.tangent_at(location_param, position_mode)
        angle = (plane.x_dir.get_signed_angle(tan_vector, plane.z_dir) + 360) % 360.0
        return angle

    def tangent_at(
        self,
        position: float | VectorLike = 0.5,
        position_mode: PositionMode = PositionMode.PARAMETER,
    ) -> Vector:
        """tangent_at

        Find the tangent at a given position on the 1D shape where the position
        is either a float (or int) parameter or a point that lies on the shape.

        Args:
            position (float |  VectorLike): distance, parameter value, or
                point on shape. Defaults to 0.5.
            position_mode (PositionMode, optional): position calculation mode.
                Defaults to PositionMode.PARAMETER.

        Note:
            Numeric positions are normally within the shape: ``[0.0, 1.0]`` in
            parameter mode or ``[0.0, length]`` in length mode. Values outside
            that range evaluate the tangent of an extrapolated or periodic Edge
            where supported, while a Wire uses its first or last tangent.

        Returns:
            Vector: tangent value
        """
        return self.derivative_at(position, 1, position_mode).normalized()


class Edge(Mixin1D[TopoDS_Edge]):
    """An Edge in build123d is a fundamental element in the topological data structure
    representing a one-dimensional geometric entity within a 3D model. It encapsulates
    information about a curve, which could be a line, arc, or other parametrically
    defined shape. Edge is crucial in for precise modeling and manipulation of curves,
    facilitating operations like filleting, chamfering, and Boolean operations. It
    serves as a building block for constructing complex structures, such as wires
    and faces."""

    build123d_type: ClassVar[str] = "Edge"
    order = 1.0
    # ---- Constructor ----

    def __init__(
        self,
        obj: TopoDS_Edge | Axis | None | None = None,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build an Edge from an OCCT TopoDS_Shape/TopoDS_Edge

        Args:
            obj (TopoDS_Edge | Axis, optional): OCCT Edge or Axis.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

        if isinstance(obj, Axis):
            obj = BRepBuilderAPI_MakeEdge(
                Geom_Line(
                    obj.position.to_pnt(),
                    obj.direction.to_dir(),
                )
            ).Edge()

        super().__init__(
            obj=obj,
            label=label,
            color=color,
            parent=parent,
        )

    # ---- Properties ----

    @property
    def arc_center(self) -> Vector:
        """center of an underlying circle or ellipse geometry."""

        geom_type = self.geom_type
        geom_adaptor = self.geom_adaptor()

        if geom_type == GeomType.CIRCLE:
            return_value = Vector(geom_adaptor.Circle().Position().Location())
        elif geom_type == GeomType.ELLIPSE:
            return_value = Vector(geom_adaptor.Ellipse().Position().Location())
        else:
            raise ValueError(f"{geom_type} has no arc center")

        return return_value

    # ---- Class Methods ----

    @classmethod
    def extrude(cls, obj: Vertex, direction: VectorLike) -> Edge:
        """extrude

        Extrude a Vertex into an Edge.

        Args:
            direction (VectorLike): direction and magnitude of extrusion

        Raises:
            ValueError: Unsupported class
            RuntimeError: Generated invalid result

        Returns:
            Edge: extruded shape
        """
        if not obj:
            raise ValueError("Can't extrude empty vertex")
        return Edge(TopoDS.Edge(_extrude_topods_shape(obj.wrapped, direction)))

    @classmethod
    def make_bezier(
        cls, *cntl_pnts: VectorLike, weights: list[float] | None = None
    ) -> Edge:
        """make_bezier

        Create a rational (with weights) or non-rational bezier curve.  The first and last
        control points represent the start and end of the curve respectively.  If weights
        are provided, there must be one provided for each control point.

        Args:
            cntl_pnts (sequence[VectorLike]): points defining the curve
            weights (list[float], optional): control point weights list. Defaults to None.

        Raises:
            ValueError: Too few control points
            ValueError: Too many control points
            ValueError: A weight is required for each control point

        Returns:
            Edge: bezier curve
        """
        if len(cntl_pnts) < 2:
            raise ValueError(
                "At least two control points must be provided (start, end)"
            )
        if len(cntl_pnts) > 25:
            raise ValueError("The maximum number of control points is 25")
        if weights:
            if len(cntl_pnts) != len(weights):
                raise ValueError("A weight must be provided for each control point")

        cntl_gp_pnts = [Vector(cntl_pnt).to_pnt() for cntl_pnt in cntl_pnts]

        # The poles are stored in an OCCT Array object
        poles = Array1_gp_Pnt(1, len(cntl_gp_pnts))
        for i, cntl_gp_pnt in enumerate(cntl_gp_pnts):
            poles.SetValue(i + 1, cntl_gp_pnt)

        if weights:
            pole_weights = Array1_double(1, len(weights))
            for i, weight in enumerate(weights):
                pole_weights.SetValue(i + 1, float(weight))
            bezier_curve = Geom_BezierCurve(poles, pole_weights)
        else:
            bezier_curve = Geom_BezierCurve(poles)

        return cls(BRepBuilderAPI_MakeEdge(bezier_curve).Edge())

    @classmethod
    def make_circle(
        cls,
        radius: float,
        plane: Plane = Plane.XY,
        start_angle: float = 360.0,
        end_angle: float = 360,
        angular_direction: AngularDirection = AngularDirection.COUNTER_CLOCKWISE,
    ) -> Edge:
        """make circle

        Create a circle centered on the origin of plane

        Args:
            radius (float): circle radius
            plane (Plane, optional): base plane. Defaults to Plane.XY.
            start_angle (float, optional): start of arc angle. Defaults to 360.0.
            end_angle (float, optional): end of arc angle. Defaults to 360.
            angular_direction (AngularDirection, optional): arc direction.
                Defaults to AngularDirection.COUNTER_CLOCKWISE.

        Returns:
            Edge: full or partial circle
        """
        circle_gp = gp_Circ(plane.to_gp_ax2(), radius)

        if start_angle == end_angle:  # full circle case
            return_value = cls(BRepBuilderAPI_MakeEdge(circle_gp).Edge())
        else:  # arc case
            ccw = angular_direction == AngularDirection.COUNTER_CLOCKWISE
            if ccw:
                start = radians(start_angle)
                end = radians(end_angle)
            else:
                start = radians(end_angle)
                end = radians(start_angle)
            circle_geom = GC_MakeArcOfCircle(circle_gp, start, end, ccw).Value()
            return_value = cls(BRepBuilderAPI_MakeEdge(circle_geom).Edge())
        return return_value

    @overload
    @classmethod
    def make_constrained_arcs(
        cls,
        tangency_one: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        tangency_two: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        *,
        radius: float,
        sagitta: Sagitta = Sagitta.SHORT,
    ) -> ShapeList[Edge]:
        """
        Create all planar circular arcs of a given radius that are tangent to curve
        inputs or pass through point inputs on the XY plane.
        Args:
            tangency_one, tangency_two
                (tuple[Axis | Edge, PositionConstraint] | Axis | Edge | Vertex | VectorLike):
                Curve tangency targets or point-incidence targets for the circle(s)
            radius (float): arc radius
            sagitta (LengthConstraint, optional): returned arc selector
                (i.e. either the short, long or both arcs). Defaults to
                LengthConstraint.SHORT.

        Returns:
            ShapeList[Edge]: tangent arcs
        """

    @overload
    @classmethod
    def make_constrained_arcs(
        cls,
        tangency_one: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        tangency_two: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        *,
        center_on: Axis | Edge,
        sagitta: Sagitta = Sagitta.SHORT,
    ) -> ShapeList[Edge]:
        """
        Create all planar circular arcs whose circle is tangent to two objects and whose
        CENTER lies on a given locus (line/circle/curve) on the XY plane.

        Args:
            tangency_one, tangency_two
                (tuple[Axus | Edge, PositionConstraint] | Axis | Edge | Vertex | VectorLike):
                Curve tangency targets or point-incidence targets for the circle(s)
            center_on (Axis | Edge): center must lie on this object
            sagitta (LengthConstraint, optional): returned arc selector
                (i.e. either the short, long or both arcs). Defaults to
                LengthConstraint.SHORT.

        Returns:
            ShapeList[Edge]: tangent arcs
        """

    @overload
    @classmethod
    def make_constrained_arcs(
        cls,
        tangency_one: tuple[Axis | Edge, Tangency] | Axis | Edge,
        tangency_two: tuple[Axis | Edge, Tangency] | Axis | Edge,
        tangency_three: tuple[Axis | Edge, Tangency] | Axis | Edge,
        *,
        sagitta: Sagitta = Sagitta.SHORT,
    ) -> ShapeList[Edge]:
        """
        Create planar circular arc(s) on XY tangent to three provided objects.

        Args:
            tangency_one, tangency_two, tangency_three
                (tuple[Axis | Edge, PositionConstraint] | Axis | Edge):
                Curve tangency targets for the circle(s)
            sagitta (LengthConstraint, optional): returned arc selector
                (i.e. either the short, long or both arcs). Defaults to
                LengthConstraint.SHORT.

        Returns:
            ShapeList[Edge]: tangent arcs
        """

    @overload
    @classmethod
    def make_constrained_arcs(
        cls,
        tangency_one: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        *,
        center: VectorLike,
    ) -> ShapeList[Edge]:
        """make_constrained_arcs

        Create planar circle(s) on XY whose center is fixed and that are tangent to a
        curve input or pass through a point input.

        Args:
            tangency_one
                (tuple[Axis | Edge, PositionConstraint] | Axis | Edge | Vertex | VectorLike):
                Curve tangency target or point-incidence target for the circle(s)
            center (VectorLike): center position

        Returns:
            ShapeList[Edge]: tangent arcs
        """

    @overload
    @classmethod
    def make_constrained_arcs(
        cls,
        tangency_one: tuple[Axis | Edge, Tangency] | Axis | Edge | Vertex | VectorLike,
        *,
        radius: float,
        center_on: Edge,
    ) -> ShapeList[Edge]:
        """make_constrained_arcs

        Create planar circle(s) on XY that:
        - are tangent to a curve input or pass through a point input, and
        - have a fixed radius, and
        - have their CENTER constrained to lie on a given locus curve.

        Args:
            tangency_one
                (tuple[Axis | Edge, PositionConstraint] | Axis | Edge | Vertex | VectorLike):
                Curve tangency target or point-incidence target for the circle(s)
            radius (float): arc radius
            center_on (Axis | Edge): center must lie on this object

        Returns:
            ShapeList[Edge]: tangent arcs
        """

    @classmethod
    # pylint: disable=missing-function-docstring
    def make_constrained_arcs(
        cls,
        *args,
        sagitta: Sagitta = Sagitta.SHORT,
        **kwargs,
    ) -> ShapeList[Edge]:

        tangency_one = args[0] if len(args) > 0 else None
        tangency_two = args[1] if len(args) > 1 else None
        tangency_three = args[2] if len(args) > 2 else None

        tangency_one = kwargs.pop("tangency_one", tangency_one)
        tangency_two = kwargs.pop("tangency_two", tangency_two)
        tangency_three = kwargs.pop("tangency_three", tangency_three)

        radius = kwargs.pop("radius", None)
        center = kwargs.pop("center", None)
        center_on = kwargs.pop("center_on", None)

        # Handle unexpected kwargs
        if kwargs:
            raise TypeError(f"Unexpected argument(s): {', '.join(kwargs.keys())}")

        tangency_args = [
            t for t in (tangency_one, tangency_two, tangency_three) if t is not None
        ]
        tangencies: list[tuple[Edge, Tangency] | Edge | Vector] = []
        for tangency_arg in tangency_args:
            if isinstance(tangency_arg, Axis):
                tangencies.append(Edge(tangency_arg))
                continue
            if isinstance(tangency_arg, Edge):
                tangencies.append(tangency_arg)
                continue
            if isinstance(tangency_arg, tuple):
                if isinstance(tangency_arg[0], Axis):
                    tangencies.append((Edge(tangency_arg[0]), tangency_arg[1]))
                    continue
                if isinstance(tangency_arg[0], Edge):
                    tangencies.append(tangency_arg)
                    continue
            if isinstance(tangency_arg, Vertex):
                tangencies.append(Vector(tangency_arg) + tangency_arg.position)
                continue

            # if not Axes, Edges, constrained Edges or Vertex convert to Vectors
            try:
                tangencies.append(Vector(tangency_arg))
            except Exception as exc:
                raise TypeError(f"Invalid tangency: {tangency_arg!r}") from exc

        # Sort the tangency inputs so points are always last, recording where the
        # first two land as the arcs run from the first tangency to the second
        order = sorted(
            range(len(tangencies)), key=lambda i: isinstance(tangencies[i], Vector)
        )
        tangencies = [tangencies[i] for i in order]
        arc_ends = (order.index(0), order.index(1)) if len(order) > 1 else (0, 1)

        tan_count = len(tangencies)
        if not 1 <= tan_count <= 3:
            raise TypeError("Provide 1 to 3 tangency targets.")

        # Radius sanity
        if radius is not None and radius <= 0:
            raise ValueError("radius must be > 0.0")

        if center_on is not None and isinstance(center_on, Axis):
            center_on = Edge(center_on)

        # --- decide problem kind ---
        if (
            tan_count == 2
            and radius is not None
            and center is None
            and center_on is None
        ):
            return _make_2tan_rad_arcs(
                *tangencies,
                radius=radius,
                sagitta=sagitta,
                arc_ends=arc_ends,
                edge_factory=cls,
            )
        if (
            tan_count == 2
            and center_on is not None
            and radius is None
            and center is None
        ):
            return _make_2tan_on_arcs(
                *tangencies,
                center_on=center_on,
                sagitta=sagitta,
                arc_ends=arc_ends,
                edge_factory=cls,
            )
        if tan_count == 3 and radius is None and center is None and center_on is None:
            return _make_3tan_arcs(
                *tangencies, sagitta=sagitta, arc_ends=arc_ends, edge_factory=cls
            )
        if (
            tan_count == 1
            and center is not None
            and radius is None
            and center_on is None
        ):
            return _make_tan_cen_arcs(*tangencies, center=center, edge_factory=cls)
        if tan_count == 1 and center_on is not None and radius is not None:
            return _make_tan_on_rad_arcs(
                *tangencies, center_on=center_on, radius=radius, edge_factory=cls
            )

        raise ValueError("Unsupported or ambiguous combination of constraints.")

    @overload
    @classmethod
    def make_constrained_lines(
        cls,
        tangency_one: tuple[Edge, Tangency] | Axis | Edge,
        tangency_two: tuple[Edge, Tangency] | Axis | Edge,
    ) -> ShapeList[Edge]:
        """
        Create all planar line(s) on the XY plane tangent to two provided curves.

        Args:
            tangency_one, tangency_two
                (tuple[Edge, Tangency] | Axis | Edge):
                Curves to which the line(s) must be tangent.

        Returns:
            ShapeList[Edge]: tangent lines
        """

    @overload
    @classmethod
    def make_constrained_lines(
        cls,
        tangency_one: tuple[Edge, Tangency] | Edge,
        tangency_two: Vector,
    ) -> ShapeList[Edge]:
        """
        Create all planar line(s) on the XY plane tangent to one curve and passing
        through a fixed point.

        Args:
            tangency_one
                (tuple[Edge, Tangency] | Edge):
                Curve to which the line(s) must be tangent.
            tangency_two (Vector):
                Fixed point through which the line(s) must pass.

        Returns:
            ShapeList[Edge]: tangent lines
        """

    @overload
    @classmethod
    def make_constrained_lines(
        cls,
        tangency_one: tuple[Edge, Tangency] | Edge,
        tangency_two: Axis,
        *,
        angle: float | None = None,
        direction: VectorLike | None = None,
    ) -> ShapeList[Edge]:
        """
        Create all planar line(s) on the XY plane tangent to one curve with a
        fixed orientation, defined either by an angle measured from a reference
        axis or by a direction vector.

        Args:
            tangency_one (Edge): edge that line will be tangent to
            tangency_two (Axis): reference axis from which the angle is measured
            angle : float, optional
                Line orientation in degrees (measured CCW from the X-axis).
            direction : VectorLike, optional
                Direction vector for the line (only X and Y components are used).
            Note: one of angle or direction must be provided

        Returns:
            ShapeList[Edge]: tangent lines
        """

    @classmethod
    def make_constrained_lines(cls, *args, **kwargs) -> ShapeList[Edge]:
        """
        Create planar line(s) on XY subject to tangency, point-incidence, or
        orientation constraints.

        Supported cases
        ---------------
        1. Tangent to two curves
        2. Tangent to one curve and passing through a given point
        3. Tangent to one curve with a fixed orientation
        """
        tangency_one = args[0] if len(args) > 0 else None
        tangency_two = args[1] if len(args) > 1 else None

        tangency_one = kwargs.pop("tangency_one", tangency_one)
        tangency_two = kwargs.pop("tangency_two", tangency_two)

        angle = kwargs.pop("angle", None)
        direction = kwargs.pop("direction", None)
        direction = Vector(direction) if direction is not None else None

        is_ref = angle is not None or direction is not None
        # Handle unexpected kwargs
        if kwargs:
            raise TypeError(f"Unexpected argument(s): {', '.join(kwargs.keys())}")

        tangency_args = [t for t in (tangency_one, tangency_two) if t is not None]
        if len(tangency_args) != 2:
            raise TypeError("Provide exactly 2 tangency targets.")

        tangencies: list[tuple[Edge, Tangency] | Axis | Edge | Vector] = []
        for i, tangency_arg in enumerate(tangency_args):
            if isinstance(tangency_arg, Axis):
                if i == 1 and is_ref:
                    tangencies.append(tangency_arg)
                else:
                    tangencies.append(Edge(tangency_arg))
                continue
            if isinstance(tangency_arg, Edge):
                tangencies.append(tangency_arg)
                continue
            if isinstance(tangency_arg, tuple) and isinstance(tangency_arg[0], Edge):
                tangencies.append(tangency_arg)
                continue
            # Fallback: treat as a point
            try:
                tangencies.append(Vector(tangency_arg))
            except Exception as exc:
                raise TypeError(f"Invalid tangency: {tangency_arg!r}") from exc

        # Sort so Vector (point) | Axis is always last
        tangencies = sorted(tangencies, key=lambda x: isinstance(x, (Axis, Vector)))

        # --- decide problem kind ---
        if angle is not None or direction is not None:
            if isinstance(tangencies[0], tuple):
                assert isinstance(
                    tangencies[0][0], Edge
                ), "Internal error - 1st tangency must be Edge"
            else:
                assert isinstance(
                    tangencies[0], Edge
                ), "Internal error - 1st tangency must be Edge"
            if angle is not None:
                ang_rad = radians(angle)
            else:
                assert direction is not None
                ang_rad = atan2(direction.Y, direction.X)
            assert isinstance(
                tangencies[1], Axis
            ), "Internal error - 2nd tangency must be an Axis"
            return _make_tan_oriented_lines(
                tangencies[0], tangencies[1], ang_rad, edge_factory=cls
            )

        assert not isinstance(
            tangencies[0], (Axis, Vector)
        ), "Internal error - 1st tangency can't be an Axis | Vector"
        assert not isinstance(
            tangencies[1], Axis
        ), "Internal error - 2nd tangency can't be an Axis"

        return _make_2tan_lines(tangencies[0], tangencies[1], edge_factory=cls)

    @classmethod
    def make_ellipse(
        cls,
        x_radius: float,
        y_radius: float,
        plane: Plane = Plane.XY,
        start_angle: float = 360.0,
        end_angle: float = 360.0,
        angular_direction: AngularDirection = AngularDirection.COUNTER_CLOCKWISE,
    ) -> Edge:
        """make ellipse

        Makes an ellipse centered at the origin of plane.

        Args:
            x_radius (float): x radius of the ellipse (along the x-axis of plane)
            y_radius (float): y radius of the ellipse (along the y-axis of plane)
            plane (Plane, optional): base plane. Defaults to Plane.XY.
            start_angle (float, optional): Defaults to 360.0.
            end_angle (float, optional): Defaults to 360.0.
            angular_direction (AngularDirection, optional): arc direction.
                Defaults to AngularDirection.COUNTER_CLOCKWISE.

        Returns:
            Edge: full or partial ellipse
        """
        ax1 = gp_Ax1(plane.origin.to_pnt(), plane.z_dir.to_dir())

        if y_radius > x_radius:
            # swap x and y radius and rotate by 90° afterwards to create an ellipse
            # with x_radius < y_radius
            correction_angle = 90.0 * DEG2RAD
            ellipse_gp = gp_Elips(plane.to_gp_ax2(), y_radius, x_radius).Rotated(
                ax1, correction_angle
            )
        else:
            correction_angle = 0.0
            ellipse_gp = gp_Elips(plane.to_gp_ax2(), x_radius, y_radius)

        if start_angle == end_angle:  # full ellipse case
            ellipse = cls(BRepBuilderAPI_MakeEdge(ellipse_gp).Edge())
        else:  # arc case
            # radians, apply correction
            a1 = (start_angle * DEG2RAD) - correction_angle
            a2 = (end_angle * DEG2RAD) - correction_angle

            if angular_direction == AngularDirection.COUNTER_CLOCKWISE:
                # ensure a2 > a1
                if a2 <= a1:
                    a2 += 2 * pi
                sense = True
                alpha1, alpha2 = a1, a2
            else:
                # CLOCKWISE: want decreasing angle
                if a2 >= a1:
                    a2 -= 2 * pi
                # make alpha1 < alpha2 by swapping and reversing sense
                sense = False
                alpha1, alpha2 = a2, a1

            ellipse_geom = GC_MakeArcOfEllipse(
                ellipse_gp, alpha1, alpha2, sense
            ).Value()
            ellipse = cls(BRepBuilderAPI_MakeEdge(ellipse_geom).Edge())

        return ellipse

    @classmethod
    def make_parabola(
        cls,
        focal_length: float,
        plane: Plane = Plane.XY,
        start_angle: float = 0.0,
        end_angle: float = 90.0,
        angular_direction: AngularDirection = AngularDirection.COUNTER_CLOCKWISE,
    ) -> Edge:
        """make parabola

        Makes an parabola centered at the origin of plane.

        Args:
            focal_length (float): focal length the parabola (distance from the
                vertex to focus along the x-axis of plane)
            plane (Plane, optional): base plane. Defaults to Plane.XY.
            start_angle (float, optional): Defaults to 0.0.
            end_angle (float, optional): Defaults to 90.0.
            angular_direction (AngularDirection, optional): arc direction.
                Defaults to AngularDirection.COUNTER_CLOCKWISE.

        Returns:
            Edge: full or partial parabola
        """
        parabola_gp = gp_Parab(plane.to_gp_ax2(), focal_length)

        parabola_geom = GC_MakeArcOfParabola(
            parabola_gp,
            start_angle * DEG2RAD,
            end_angle * DEG2RAD,
            angular_direction == AngularDirection.COUNTER_CLOCKWISE,
        ).Value()
        parabola = cls(BRepBuilderAPI_MakeEdge(parabola_geom).Edge())

        return parabola

    @classmethod
    def make_hyperbola(
        cls,
        x_radius: float,
        y_radius: float,
        plane: Plane = Plane.XY,
        start_angle: float = 360.0,
        end_angle: float = 360.0,
        angular_direction: AngularDirection = AngularDirection.COUNTER_CLOCKWISE,
    ) -> Edge:
        """make hyperbola

        Makes a hyperbola centered at the origin of plane.

        Args:
            x_radius (float): x radius of the hyperbola (along the x-axis of plane)
            y_radius (float): y radius of the hyperbola (along the y-axis of plane)
            plane (Plane, optional): base plane. Defaults to Plane.XY.
            start_angle (float, optional): Defaults to 360.0.
            end_angle (float, optional): Defaults to 360.0.
            angular_direction (AngularDirection, optional): arc direction.
                Defaults to AngularDirection.COUNTER_CLOCKWISE.

        Returns:
            Edge: full or partial hyperbola
        """
        ax1 = gp_Ax1(plane.origin.to_pnt(), plane.z_dir.to_dir())

        if y_radius > x_radius:
            # swap x and y radius and rotate by 90° afterwards to create an ellipse
            # with x_radius < y_radius
            correction_angle = 90.0 * DEG2RAD
            hyperbola_gp = gp_Hypr(plane.to_gp_ax2(), y_radius, x_radius).Rotated(
                ax1, correction_angle
            )
        else:
            correction_angle = 0.0
            hyperbola_gp = gp_Hypr(plane.to_gp_ax2(), x_radius, y_radius)

        if start_angle == end_angle:  # full hyperbola case
            hyperbola = cls(BRepBuilderAPI_MakeEdge(hyperbola_gp).Edge())
        else:  # arc case
            # take correction_angle into account
            hyperbola_geom = GC_MakeArcOfHyperbola(
                hyperbola_gp,
                start_angle * DEG2RAD - correction_angle,
                end_angle * DEG2RAD - correction_angle,
                angular_direction == AngularDirection.COUNTER_CLOCKWISE,
            ).Value()
            hyperbola = cls(BRepBuilderAPI_MakeEdge(hyperbola_geom).Edge())

        return hyperbola

    @classmethod
    def make_helix(
        cls,
        pitch: float,
        height: float,
        radius: float,
        center: VectorLike = (0, 0, 0),
        normal: VectorLike = (0, 0, 1),
        angle: float = 0.0,
        lefthand: bool = False,
    ) -> Wire:
        """make_helix

        Make a helix with a given pitch, height and radius. By default a cylindrical surface is
        used to create the helix. If the :angle: is set (the apex given in degree) a conical
        surface is used instead.

        Args:
            pitch (float): distance per revolution along normal
            height (float): total height
            radius (float):
            center (VectorLike, optional): Defaults to (0, 0, 0).
            normal (VectorLike, optional): Defaults to (0, 0, 1).
            angle (float, optional): conical angle. Defaults to 0.0.
            lefthand (bool, optional): Defaults to False.

        Returns:
            Wire: helix
        """
        # 1. build underlying cylindrical/conical surface
        if angle == 0.0:
            geom_surf: Geom_Surface = Geom_CylindricalSurface(
                gp_Ax3(Vector(center).to_pnt(), Vector(normal).to_dir()), radius
            )
        else:
            geom_surf = Geom_ConicalSurface(
                gp_Ax3(Vector(center).to_pnt(), Vector(normal).to_dir()),
                angle * DEG2RAD,
                radius,
            )

        # 2. construct an segment in the u,v domain

        # Determine the length of the 2d line which will be wrapped around the surface
        line_sign = -1 if lefthand else 1
        line_dir = Vector(line_sign * 2 * pi, pitch).normalized()
        line_len = (height / line_dir.Y) / cos(radians(angle))

        # Create an infinite 2d line in the direction of the  helix
        helix_line = Geom2d_Line(gp_Pnt2d(0, 0), gp_Dir2d(line_dir.X, line_dir.Y))
        # Trim the line to the desired length
        helix_curve = Geom2d_TrimmedCurve(
            helix_line, 0, line_len, theAdjustPeriodic=True
        )

        # 3. Wrap the line around the surface
        edge_builder = BRepBuilderAPI_MakeEdge(helix_curve, geom_surf)
        topods_edge = edge_builder.Edge()

        # 4. Convert the edge made with 2d geometry to 3d
        BRepLib.BuildCurves3d_s(topods_edge, 1e-9, MaxSegment=2000)

        return cls(topods_edge)

    @classmethod
    def make_line(cls, point1: VectorLike, point2: VectorLike) -> Edge:
        """Create a line between two points

        Args:
          point1: VectorLike: that represents the first point
          point2: VectorLike: that represents the second point

        Returns:
          A linear edge between the two provided points

        """
        return cls(
            BRepBuilderAPI_MakeEdge(
                Vector(point1).to_pnt(), Vector(point2).to_pnt()
            ).Edge()
        )

    @classmethod
    def make_mid_way(cls, first: Edge, second: Edge, middle: float = 0.5) -> Edge:
        """make line between edges

        Create a new linear Edge between the two provided Edges. If the Edges run in
        opposite directions one Edge is flipped such that the mid way Edge isn't
        truncated.

        Args:
            first (Edge): first reference Edge
            second (Edge): second reference Edge
            middle (float, optional): factional distance between Edges. Defaults to 0.5.

        Returns:
            Edge: linear Edge between two Edges
        """
        # The ends are paired by the way each Edge runs, which position_at follows.
        # An Axis made from an Edge ignores a reversed orientation, so it can't be
        # used to decide this.
        first_run = first.position_at(1) - first.position_at(0)
        second_run = second.position_at(1) - second.position_at(0)
        flip = first_run.dot(second_run) < 0
        pnts = [
            Edge.make_line(
                first.position_at(i), second.position_at(1 - i if flip else i)
            ).position_at(middle)
            for i in [0, 1]
        ]
        return Edge.make_line(*pnts)

    @classmethod
    def make_spline(
        cls,
        points: list[VectorLike],
        tangents: list[VectorLike] | None = None,
        periodic: bool = False,
        parameters: list[float] | None = None,
        scale: bool = True,
        tol: float = 1e-6,
    ) -> Edge:
        """Spline

        Interpolate a spline through the provided points.

        Args:
            points (list[VectorLike]):  the points defining the spline
            tangents (list[VectorLike], optional): start and finish tangent.
                Defaults to None.
            periodic (bool, optional): creation of periodic curves. Defaults to False.
            parameters (list[float], optional): the value of the parameter at each
                interpolation point. (The interpolated curve is represented as a vector-valued
                function of a scalar parameter.) If periodic == True, then len(parameters)
                must be len(interpolation points) + 1, otherwise len(parameters)
                must be equal to len(interpolation points). Defaults to None.
            scale (bool, optional): whether to scale the specified tangent vectors before
                interpolating. Each tangent is scaled, so it's length is equal to the derivative
                of the Lagrange interpolated curve. I.e., set this to True, if you want to use
                only the direction of the tangent vectors specified by `tangents` , but not
                their magnitude. Defaults to True.
            tol (float, optional): tolerance of the algorithm (consult OCC documentation).
                Used to check that the specified points are not too close to each other, and
                that tangent vectors are not too short. (In either case interpolation may fail.).
                Defaults to 1e-6.

        Raises:
            ValueError: Parameter for each interpolation point
            ValueError: Tangent for each interpolation point
            ValueError: B-spline interpolation failed

        Returns:
            Edge: the spline
        """
        point_vectors = [Vector(point) for point in points]
        if tangents:
            tangent_vectors = tuple(Vector(v) for v in tangents)
        pnts = HArray1_gp_Pnt(1, len(point_vectors))
        for i, point in enumerate(point_vectors):
            pnts.SetValue(i + 1, point.to_pnt())

        if parameters is None:
            spline_builder = GeomAPI_Interpolate(pnts, periodic, tol)
        else:
            if len(parameters) != (len(point_vectors) + periodic):
                raise ValueError(
                    "There must be one parameter for each interpolation point "
                    "(plus one if periodic), or none specified. Parameter count: "
                    f"{len(parameters)}, point count: {len(point_vectors)}"
                )
            parameters_array = HArray1_double(1, len(parameters))
            for p_index, p_value in enumerate(parameters):
                parameters_array.SetValue(p_index + 1, p_value)

            spline_builder = GeomAPI_Interpolate(pnts, parameters_array, periodic, tol)

        if tangents:
            if len(tangent_vectors) == 2 and len(point_vectors) != 2:
                # Specify only initial and final tangent:
                spline_builder.Load(
                    tangent_vectors[0].wrapped, tangent_vectors[1].wrapped, scale
                )
            else:
                if len(tangent_vectors) != len(point_vectors):
                    raise ValueError(
                        f"There must be one tangent for each interpolation point, "
                        f"or just two end point tangents. Tangent count: "
                        f"{len(tangent_vectors)}, point count: {len(point_vectors)}"
                    )

                # Specify a tangent for each interpolation point:
                tangents_array = Array1_gp_Vec(1, len(tangent_vectors))
                tangent_enabled_array = HArray1_bool(1, len(tangent_vectors))
                for t_index, t_value in enumerate(tangent_vectors):
                    tangent_enabled_array.SetValue(t_index + 1, t_value is not None)
                    tangent_vec = t_value if t_value is not None else Vector()
                    tangents_array.SetValue(t_index + 1, tangent_vec.wrapped)

                spline_builder.Load(tangents_array, tangent_enabled_array, scale)

        spline_builder.Perform()
        if not spline_builder.IsDone():
            raise ValueError("B-spline interpolation failed")

        spline_geom = spline_builder.Curve()

        return cls(BRepBuilderAPI_MakeEdge(spline_geom).Edge())

    @classmethod
    def make_bspline(
        cls,
        control_points: Iterable[VectorLike],
        knots: Iterable[float],
        degree: int,
        weights: Iterable[float] | None = None,
        periodic: bool = False,
    ) -> Edge:
        """Create an exact B-spline edge from control points and knot data.

        Args:
            control_points (Iterable[VectorLike]): Control points (poles) defining
                the spline shape.
            knots (Iterable[float]): Knot sequence for the spline. Repeated knot
                values are converted to unique knot values plus multiplicities.
            degree (int): Polynomial degree of the spline.
            weights (Iterable[float] | None, optional): Optional per-control-point
                weights for rational B-splines. Defaults to ``None``.
            periodic (bool, optional): Whether to create a periodic spline.
                Defaults to ``False``.

        Raises:
            ValueError: B-spline requires at least one knot.

        Returns:
            Edge: the B-spline edge
        """

        knot_list = list(knots)
        if not knot_list:
            raise ValueError("B-spline requires at least one knot")

        point_vectors = [Vector(point) for point in control_points]
        unique_knots = [knot_list[0]]
        multiplicities = [1]
        for knot in knot_list[1:]:
            if abs(knot - unique_knots[-1]) <= TOLERANCE:
                multiplicities[-1] += 1
            else:
                unique_knots.append(knot)
                multiplicities.append(1)

        poles_array = Array1_gp_Pnt(1, len(point_vectors))
        for index, point in enumerate(point_vectors, start=1):
            poles_array.SetValue(index, point.to_pnt())

        knots_array = Array1_double(1, len(unique_knots))
        for index, knot in enumerate(unique_knots, start=1):
            knots_array.SetValue(index, float(knot))

        multiplicities_array = Array1_int(1, len(multiplicities))
        for index, multiplicity in enumerate(multiplicities, start=1):
            multiplicities_array.SetValue(index, multiplicity)

        weights_list = list(weights) if weights is not None else []
        if weights_list:
            weights_array = Array1_double(1, len(weights_list))
            for index, weight in enumerate(weights_list, start=1):
                weights_array.SetValue(index, float(weight))
            spline_geom = Geom_BSplineCurve(
                poles_array,
                weights_array,
                knots_array,
                multiplicities_array,
                degree,
                periodic,
            )
        else:
            spline_geom = Geom_BSplineCurve(
                poles_array,
                knots_array,
                multiplicities_array,
                degree,
                periodic,
            )

        return cls(BRepBuilderAPI_MakeEdge(spline_geom).Edge())

    @classmethod
    def make_spline_approx(
        cls,
        points: list[VectorLike],
        tol: float = 1e-3,
        smoothing: tuple[float, float, float] | None = None,
        min_deg: int = 1,
        max_deg: int = 6,
    ) -> Edge:
        """make_spline_approx

        Approximate a spline through the provided points.

        Args:
            points (list[Vector]):
            tol (float, optional): tolerance of the algorithm. Defaults to 1e-3.
            smoothing (Tuple[float, float, float], optional): optional tuple of 3 weights
                use for variational smoothing. Defaults to None.
            min_deg (int, optional): minimum spline degree. Enforced only when smoothing
                is None. Defaults to 1.
            max_deg (int, optional): maximum spline degree. Defaults to 6. Raised
                to 6 when smoothing is used, the lowest degree that can meet the
                C2 continuity the smoothing algorithm requires.

        Raises:
            ValueError: B-spline approximation failed

        Returns:
            Edge: spline
        """
        pnts = HArray1_gp_Pnt(1, len(points))
        for i, point in enumerate(points):
            pnts.SetValue(i + 1, Vector(point).to_pnt())

        if smoothing:
            # The smoothing overload asks OCCT for C2 continuity; its Jacobi
            # basis needs a work degree of at least 2 * (2 + 1) = 6 for that
            # (PLib_JacobiPolynomial rejects anything smaller since OCCT 8)
            spline_builder = GeomAPI_PointsToBSpline(
                pnts, *smoothing, DegMax=max(max_deg, 6), Tol3D=tol
            )
        else:
            spline_builder = GeomAPI_PointsToBSpline(
                pnts, DegMin=min_deg, DegMax=max_deg, Tol3D=tol
            )

        if not spline_builder.IsDone():
            raise ValueError("B-spline approximation failed")

        spline_geom = spline_builder.Curve()

        return cls(BRepBuilderAPI_MakeEdge(spline_geom).Edge())

    @classmethod
    def make_tangent_arc(
        cls, start: VectorLike, tangent: VectorLike, end: VectorLike
    ) -> Edge:
        """Tangent Arc

        Makes a tangent arc from point start, in the direction of tangent and ends at end.

        Args:
            start (VectorLike): start point
            tangent (VectorLike): start tangent
            end (VectorLike): end point

        Returns:
            Edge: circular arc
        """
        circle_geom = GC_MakeArcOfCircle(
            Vector(start).to_pnt(), Vector(tangent).wrapped, Vector(end).to_pnt()
        ).Value()

        return cls(BRepBuilderAPI_MakeEdge(circle_geom).Edge())

    @classmethod
    def make_three_point_arc(
        cls, point1: VectorLike, point2: VectorLike, point3: VectorLike
    ) -> Edge:
        """Three Point Arc

        Makes a three point arc through the provided points

        Args:
            point1 (VectorLike): start point
            point2 (VectorLike): middle point
            point3 (VectorLike): end point

        Returns:
            Edge: a circular arc through the three points
        """
        circle_geom = GC_MakeArcOfCircle(
            Vector(point1).to_pnt(), Vector(point2).to_pnt(), Vector(point3).to_pnt()
        ).Value()

        return cls(BRepBuilderAPI_MakeEdge(circle_geom).Edge())

    # ---- Instance Methods ----

    def close(self) -> Edge | Wire:
        """Close an Edge"""
        if not self.is_closed:
            return_value = Wire([self]).close()
        else:
            return_value = self

        return return_value

    def distribute_locations(
        self: Wire | Edge,
        count: int,
        start: float = 0.0,
        stop: float = 1.0,
        positions_only: bool = False,
    ) -> list[Location]:
        """Distribute Locations

        Distribute locations along edge or wire.

        Args:
          self: Wire:Edge:
          count(int): Number of locations to generate
          start(float): position along Edge|Wire to start. Defaults to 0.0.
          stop(float): position along Edge|Wire to end. Defaults to 1.0.
          positions_only(bool): only generate position not orientation. Defaults to False.

        Returns:
          list[Location]: locations distributed along Edge|Wire

        Raises:
          ValueError: count must be two or greater

        """
        if count < 2:
            raise ValueError("count must be two or greater")

        t_values = [start + i * (stop - start) / (count - 1) for i in range(count)]

        locations = self.locations(t_values)
        if positions_only:
            for loc in locations:
                loc.orientation = Vector(0, 0, 0)

        return locations

    def find_intersection_points(
        self, other: Axis | Edge | None = None, tolerance: float = TOLERANCE
    ) -> ShapeList[Vector]:
        """find_intersection_points

        Determine the points where a 2D edge crosses itself or another 2D edge

        Args:
            other (Axis | Edge): curve to compare with
            tolerance (float, optional): the precision of computing the intersection points.
                 Defaults to TOLERANCE.

        Raises:
            ValueError: empty edge

        Returns:
            ShapeList[Vector]: list of intersection points
        """
        if self.is_empty:
            raise ValueError("Can't find intersections of empty edge")

        # Convert an Axis into an edge at least as large as self and Axis start point
        if isinstance(other, Axis):
            pos = tcast(Vector, other.position)
            self_bbox_w_edge = self.bounding_box().add(Vertex(pos).bounding_box())
            other = Edge.make_line(
                pos + other.direction * (-1 * self_bbox_w_edge.diagonal),
                pos + other.direction * self_bbox_w_edge.diagonal,
            )
        # To determine the 2D plane to work on
        plane = self.common_plane(other)
        if plane is None:
            raise ValueError("All objects must be on the same plane")
        # Convert the plane into a Geom_Surface
        pln_shape = BRepBuilderAPI_MakeFace(plane.wrapped).Face()
        edge_surface = BRep_Tool.Surface_s(pln_shape)

        self_2d_curve: Geom2d_Curve = BRep_Tool.CurveOnPlane_s(
            self.wrapped,
            edge_surface,
            TopLoc_Location(),
            float(),
            float(),
        )
        if other is not None and not other.is_empty:
            edge_2d_curve: Geom2d_Curve = BRep_Tool.CurveOnPlane_s(
                other.wrapped,
                edge_surface,
                TopLoc_Location(),
                float(),
                float(),
            )
            intersector = Geom2dAPI_InterCurveCurve(
                self_2d_curve, edge_2d_curve, tolerance
            )
        else:
            intersector = Geom2dAPI_InterCurveCurve(self_2d_curve, tolerance)

        crosses = [
            Vector(intersector.Point(i + 1).X(), intersector.Point(i + 1).Y())
            for i in range(intersector.NbPoints())
        ]
        # Convert back to global coordinates
        crosses = [plane.from_local_coords(p) for p in crosses]

        # crosses may contain points beyond the ends of the edge so
        # .. filter those out
        valid_crosses = []
        for pnt in crosses:
            try:
                if other is not None:
                    if (
                        self.distance_to(pnt) <= TOLERANCE
                        and other.distance_to(pnt) <= TOLERANCE
                    ):
                        valid_crosses.append(pnt)
                else:
                    if self.distance_to(pnt) <= TOLERANCE:
                        valid_crosses.append(pnt)
            except ValueError:
                pass  # skip invalid points

        return ShapeList(valid_crosses)

    def find_tangent(
        self,
        angle: float,
    ) -> list[float]:
        """find_tangent

        Find the parameter values of self where the tangent is equal to angle.

        Args:
            angle (float): target angle in degrees

        Returns:
            list[float]: u values between 0.0 and 1.0
        """
        angle = angle % 360  # angle needs to always be positive 0..360
        u_values: list[float]

        if self.geom_type == GeomType.LINE:
            if self.tangent_angle_at(0) == angle:
                u_values = [0]
            else:
                u_values = []
        else:
            # Solve this problem geometrically by creating a tangent curve and finding intercepts
            periodic = int(self.is_closed)  # if closed don't include end point
            tan_pnts: list[VectorLike] = []
            previous_tangent = None

            # When angles go from 360 to 0 a discontinuity is created so add 360 to these
            # values and intercept another line
            discontinuities = 0.0
            for i in range(101 - periodic):
                tangent = self.tangent_angle_at(i / 100) + discontinuities * 360
                if (
                    previous_tangent is not None
                    and abs(previous_tangent - tangent) > 300
                ):
                    discontinuities = copysign(1.0, previous_tangent - tangent)
                    tangent += 360 * discontinuities
                previous_tangent = tangent
                tan_pnts.append((i / 100, tangent))

            # Generate a first differential curve from the tangent points
            tan_curve = Edge.make_spline(tan_pnts)

            # Use the bounding box to find the min and max values
            tan_curve_bbox = tan_curve.bounding_box()
            min_range = 360 * (floor(tan_curve_bbox.min.Y / 360))
            max_range = 360 * (ceil(tan_curve_bbox.max.Y / 360))

            # Create a horizontal line for each 360 cycle and intercept it
            intercept_pnts: list[Vector] = []
            for i in range(min_range, max_range + 1, 360):
                line = Edge.make_line((0, angle + i, 0), (100, angle + i, 0))
                intercept_pnts.extend(tan_curve.find_intersection_points(line))

            u_values = [p.X for p in intercept_pnts]

        return u_values

    def geom_adaptor(self) -> BRepAdaptor_Curve:
        """Return the Geom Curve from this Edge"""
        if self.is_empty:
            raise ValueError("Can't find adaptor for empty edge")
        return BRepAdaptor_Curve(self.wrapped)

    def geom_equal(
        self,
        other: Edge,
        tol: float = 1e-6,
        num_interpolation_points: int = 5,
    ) -> bool:
        """Compare two edges for geometric equality within tolerance.

        This compares the geometric properties of two edges, not their topological
        identity. Two independently created edges with the same geometry will
        return True.

        Args:
            other: Edge to compare with
            tol: Tolerance for numeric comparisons. Defaults to 1e-6.
            num_interpolation_points: Number of points to sample for unknown
                curve types. Defaults to 5.

        Returns:
            bool: True if edges are geometrically equal within tolerance
        """
        # pylint: disable=too-many-return-statements
        if not isinstance(other, Edge):
            return False

        # geom_type must match
        if self.geom_type != other.geom_type:
            return False

        # Common: start and end points
        if (self @ 0) != (other @ 0) or (self @ 1) != (other @ 1):
            return False

        ga1 = self.geom_adaptor()
        ga2 = other.geom_adaptor()

        match self.geom_type:
            case GeomType.LINE:
                # Line: fully defined by endpoints (already checked)
                return True

            case GeomType.CIRCLE:
                c1, c2 = ga1.Circle(), ga2.Circle()
                return (
                    abs(c1.Radius() - c2.Radius()) < tol
                    and Vector(c1.Location()) == Vector(c2.Location())
                    and Vector(c1.Axis().Direction()) == Vector(c2.Axis().Direction())
                )

            case GeomType.ELLIPSE:
                e1, e2 = ga1.Ellipse(), ga2.Ellipse()
                return (
                    abs(e1.MajorRadius() - e2.MajorRadius()) < tol
                    and abs(e1.MinorRadius() - e2.MinorRadius()) < tol
                    and Vector(e1.Location()) == Vector(e2.Location())
                    and Vector(e1.Axis().Direction()) == Vector(e2.Axis().Direction())
                )

            case GeomType.HYPERBOLA:
                h1, h2 = ga1.Hyperbola(), ga2.Hyperbola()
                return (
                    abs(h1.MajorRadius() - h2.MajorRadius()) < tol
                    and abs(h1.MinorRadius() - h2.MinorRadius()) < tol
                    and Vector(h1.Location()) == Vector(h2.Location())
                    and Vector(h1.Axis().Direction()) == Vector(h2.Axis().Direction())
                )

            case GeomType.PARABOLA:
                p1, p2 = ga1.Parabola(), ga2.Parabola()
                return (
                    abs(p1.Focal() - p2.Focal()) < tol
                    and Vector(p1.Location()) == Vector(p2.Location())
                    and Vector(p1.Axis().Direction()) == Vector(p2.Axis().Direction())
                )

            case GeomType.BEZIER:
                b1, b2 = ga1.Bezier(), ga2.Bezier()
                if b1.Degree() != b2.Degree() or b1.NbPoles() != b2.NbPoles():
                    return False
                for i in range(1, b1.NbPoles() + 1):
                    if Vector(b1.Pole(i)) != Vector(b2.Pole(i)):
                        return False
                    if b1.IsRational() and abs(b1.Weight(i) - b2.Weight(i)) >= tol:
                        return False
                return True

            case GeomType.BSPLINE:
                s1, s2 = ga1.BSpline(), ga2.BSpline()
                if s1.Degree() != s2.Degree():
                    return False
                if s1.IsPeriodic() != s2.IsPeriodic():
                    return False
                if s1.NbPoles() != s2.NbPoles() or s1.NbKnots() != s2.NbKnots():
                    return False
                for i in range(1, s1.NbPoles() + 1):
                    if Vector(s1.Pole(i)) != Vector(s2.Pole(i)):
                        return False
                    if s1.IsRational() and abs(s1.Weight(i) - s2.Weight(i)) >= tol:
                        return False
                for i in range(1, s1.NbKnots() + 1):
                    if abs(s1.Knot(i) - s2.Knot(i)) >= tol:
                        return False
                    if s1.Multiplicity(i) != s2.Multiplicity(i):
                        return False
                return True

            case GeomType.OFFSET:
                oc1, oc2 = ga1.OffsetCurve(), ga2.OffsetCurve()
                # Compare offset values and directions
                if abs(oc1.Offset() - oc2.Offset()) >= tol:
                    return False
                if Vector(oc1.Direction()) != Vector(oc2.Direction()):
                    return False
                # Compare basis curves (recursive)
                basis1 = Edge(BRepBuilderAPI_MakeEdge(oc1.BasisCurve()).Edge())
                basis2 = Edge(BRepBuilderAPI_MakeEdge(oc2.BasisCurve()).Edge())
                return basis1.geom_equal(basis2, tol)

            case _:  # pragma: no cover
                # I don't think, GeomAbs_OtherCurve can be created in Python
                # OTHER/unknown: compare sample points
                for i in range(1, num_interpolation_points + 1):
                    t = i / (num_interpolation_points + 1)
                    if (self @ t) != (other @ t):
                        return False
                return True

    def is_subset_of(
        self,
        other: Edge,
        tolerance: float = TOLERANCE,
        deflection: float | None = None,
    ) -> bool:
        """is_subset_of

        Does this edge lie entirely on ``other``? The test is of where the
        edges are, not of how they were made: two separately created edges
        along the same stretch of the same curve are subsets of each other,
        whichever way each runs and whatever kind of curve the kernel has
        described them with.

        Both edges are first taken to their analytic form with
        :meth:`to_analytic`. Two lines, or two arcs of circles or ellipses, are
        then compared exactly: this edge must lie on the line or conic of
        ``other``, within the stretch of it that ``other`` covers. Any other
        pair is compared by sampling: points are taken along this edge, close
        enough that the polygon through them stays within ``deflection`` of
        it, and each of them, and a point between each two, must lie on
        ``other``. The stretch of ``other`` that this edge covers is sampled
        the same way, and must lie on this edge. Sampling can miss a departure
        smaller than the spacing of the points, so a result of True is then
        only as sure as ``deflection`` is small.

        Args:
            other (Edge): the edge that may contain this one
            tolerance (float, optional): how far off ``other`` a point of this
                edge may be and still count as on it. Defaults to TOLERANCE.
            deflection (float | None, optional): how closely the sampled points
                follow the edges, where sampling is used. Defaults to None, a
                thousandth of this edge's length.

        Raises:
            ValueError: either edge is empty

        Returns:
            bool: True if this edge lies on ``other``
        """
        if self.is_empty or other.is_empty:
            raise ValueError("Can't compare empty edges")
        if self.wrapped.IsSame(other.wrapped):
            return True
        # Both ends of a subset lie on other, which rules most edges out cheaply
        if any(other.distance_to(self @ u) > tolerance for u in (0, 1)):
            return False

        inner, outer = self.to_analytic(tolerance), other.to_analytic(tolerance)
        conic_types = {GeomType.CIRCLE, GeomType.ELLIPSE}
        if (inner.geom_type == outer.geom_type == GeomType.LINE) or (
            inner.geom_type in conic_types and outer.geom_type in conic_types
        ):
            return _analytic_subset(inner, outer, tolerance)

        if deflection is None:
            deflection = inner.length / 1000
        curve, params = inner._deflection_parameters(deflection)
        between = [(a + b) / 2 for a, b in zip(params, params[1:])]
        if any(
            outer.distance_to(Vector(curve.Value(param))) > tolerance
            for param in between + params[1:-1]
        ):
            return False

        # Those points are where this edge bends, not where other does. The
        # stretch of other that this edge covers must lie on this edge too.
        low, middle, high = (
            outer.param_at_point(
                outer.distance_to_with_closest_points(inner @ u)[1], normalize=False
            )
            for u in (0, 0.5, 1)
        )
        low, high = sorted((low, high))
        direct = low <= middle <= high  # or round the other way, if other is closed
        curve, params = outer._deflection_parameters(deflection)
        between = [(a + b) / 2 for a, b in zip(params, params[1:])]
        return all(
            inner.distance_to(Vector(curve.Value(param))) <= tolerance
            for param in between + params
            if (low < param < high) == direct
        )

    def _occt_param_at(
        self, position: float, position_mode: PositionMode = PositionMode.PARAMETER
    ) -> tuple[BRepAdaptor_Curve, float, bool]:
        """
        Map a position on this edge to its underlying OCCT parameter.

        This returns the OCCT `BRepAdaptor_CompCurve` for the edge together with
        the corresponding (non-normalized) curve parameter at the given position.
        The interpretation of `position` depends on `position_mode`:

        - ``PositionMode.PARAMETER``: `position` is a normalized curve parameter in [0, 1].
        - ``PositionMode.DISTANCE``: `position` is an arc length distance along the edge.

        Edge orientation (`is_forward`) is taken into account so that positions are
        measured consistently along the geometric curve.

        Args:
            position (float): Position along the edge, either a normalized parameter
                (0-1) or a distance, depending on `position_mode`.
            position_mode (PositionMode, optional): How to interpret `position`.
                Defaults to ``PositionMode.PARAMETER``.

        Returns:
            tuple[BRepAdaptor_CompCurve, float, bool]: The curve adaptor for this edge,
            the corresponding OCCT curve parameter and is_forward.
        """
        comp_curve = self.geom_adaptor()
        length = GCPnts_AbscissaPoint.Length_s(comp_curve)

        if position_mode == PositionMode.PARAMETER:
            if not self.is_forward:
                position = 1 - position
            value = position
        else:
            if not self.is_forward:
                position = self.length - position
            value = position / self.length

        occt_param = GCPnts_AbscissaPoint(
            comp_curve, length * value, comp_curve.FirstParameter()
        ).Parameter()
        return comp_curve, occt_param, self.is_forward

    def merge(
        self,
        other: Edge,
        tolerance: float = TOLERANCE,
        deflection: float | None = None,
    ) -> Edge | None:
        """merge

        One edge in place of two that lie on the same curve and touch or
        overlap: collinear lines become one line, arcs of one circle or
        ellipse one arc or the whole of it, and pieces of one spline one
        piece. Where one of the edges already contains the other, that edge
        is the result.

        The result runs the way this edge does, and is one of the two edges
        themselves where no new edge was needed.

        Args:
            other (Edge): the edge to merge with this one
            tolerance (float, optional): how far apart the edges may be and
                still count as touching and as on the same curve. Defaults to
                TOLERANCE.
            deflection (float | None, optional): as for :meth:`is_subset_of`,
                where edges are compared by sampling. Defaults to None.

        Raises:
            ValueError: either edge is empty

        Returns:
            Edge | None: the merged edge, or None if the edges are apart or do
            not lie on the same curve
        """
        if self.is_empty or other.is_empty:
            raise ValueError("Can't merge empty edges")
        if self.distance_to(other) > tolerance:
            return None

        merged: Edge | None = None
        if other.is_subset_of(self, tolerance, deflection):
            return self
        if self.is_subset_of(other, tolerance, deflection):
            merged = other
        else:
            first, second = self.to_analytic(tolerance), other.to_analytic(tolerance)
            for base, extra in ((first, second), (second, first)):
                extended = _extended_to(base, extra, tolerance, deflection)
                if extended is not None:
                    merged = self._copied(_kernel_shape(extended), keep_history=False)
                    break
        if merged is None:
            return None

        # Run the result the way this edge runs
        on_merged = merged.distance_to_with_closest_points(self.position_at(0.5))[1]
        along = merged.tangent_at(merged.param_at_point(on_merged))
        if along.dot(self.tangent_at(0.5)) < 0:
            merged = merged.reversed()
        return merged

    def param_at(self, position: float) -> float:
        """
        Map a normalized arc-length position to the underlying OCCT parameter.

        Returns the native OCCT curve parameter corresponding to the given
        normalized `position`, where 0.0 is the start of the edge and 1.0 its end
        as the edge is oriented, the same convention as `position_at`. On a
        reversed edge the position is therefore measured from the curve's last
        parameter, and `param_at(0)` is larger than `param_at(1)`; use
        `BRep_Tool.Range_s` for the curve's parameter range. For closed/periodic
        edges, OCCT may return a value **outside** the edge's nominal parameter
        range `[param_min, param_max]` (e.g., by adding/subtracting multiples of
        the period). If you require a value folded into the edge's range, apply a
        modulo with the parameter span.

        Args:
            position (float): Normalized arc-length position along the shape,
                where `0.0` is the start and `1.0` is the end. Values outside
                `[0.0, 1.0]` are not validated and yield OCCT-dependent results.

        Returns:
            float: OCCT curve parameter, the value `param_at_point` returns with
            `normalize=False` for the point at `position`.

        """
        return self._occt_param_at(position)[1]

    def param_at_point(self, point: VectorLike, normalize: bool = True) -> float:
        """
        Return the parameter of the location on this edge closest to `point`.

        With `normalize=True`, return the arc-length fraction that `position_at` uses.
        With `normalize=False`, return the native OCCT curve parameter. The native
        parameter is not a linear rescaling of the normalized fraction.

        The method handles several OCCT quirks:

        1) Vertex snap (fast path)
        If `point` coincides (within tolerance) with one of the edge's vertices,
        that vertex's OCCT parameter is used. The normalized result is an arc-length
        fraction.
        Note: for a closed edge, a vertex may represent both start and end; the
        mapping is therefore ambiguous and either end may be chosen.

        2) Projection via GeomAPI_ProjectPointOnCurve
        The OCCT projector's `LowerDistanceParameter()` can legitimately return a
        value **outside** the edge's [param_min, param_max] (e.g., periodic curves
        or implementation behavior). The result is wrapped back into range using a
        modulo by the parameter span. The projected answer is accepted only if
        re-evaluating the 3D point at the normalized parameter is within tolerance
        of the input `point`.

        3) Fallback numeric search (robust path)
        If the projector fails the validation, a bounded 1D search is performed
        over [0, 1] using progressive subdivision and local minimization of the
        3D distance ‖edge(u) - point‖. The first minimum found under geometric
        resolution is returned.

        Args:
            point (VectorLike): A point expected to lie on this edge (within tolerance).
            normalize (bool): Return an arc-length fraction when True or the native
                OCCT curve parameter when False. Defaults to True.

        Raises:
            ValueError: If `point` is not on the edge within tolerance.
            ValueError: Can't find param on empty edge
            RuntimeError: If no parameter can be found (e.g., extremely pathological
                curves or numerical failure).
        Returns:
            float: Normalized arc-length fraction or native OCCT curve parameter for
            the point's closest location on the edge.
        """
        if self.is_empty:
            raise ValueError("Can't find param on empty edge")

        pnt = Vector(point)
        # Extract the edge's end parameters
        param_min, _ = BRep_Tool.Range_s(self.wrapped)

        # Method 1: the point is a Vertex

        # Check to see if the point is a Vertex of the Edge
        # Note: on a closed edge a single point is ambiguous so the result
        # is undefined with respect to matching the "start" or "end".
        nearest_vertex = min(self.vertices(), key=lambda v: (Vector(v) - pnt).length)
        if (
            Vector(nearest_vertex) - pnt
        ).length <= TOLERANCE and not nearest_vertex.is_empty:
            param = BRep_Tool.Parameter_s(nearest_vertex.wrapped, self.wrapped)
            curve_adaptor = BRepAdaptor_Curve(self.wrapped)
            u_value = GCPnts_AbscissaPoint.Length_s(curve_adaptor, param_min, param)
            u_value /= GCPnts_AbscissaPoint.Length_s(curve_adaptor)
            # The length is measured along the curve while position_at measures
            # a reversed edge from its other end
            normalized = u_value if self.is_forward else 1 - u_value
            return normalized if normalize else param

        separation = self.distance_to(pnt)
        if not isclose_b(separation, 0, abs_tol=TOLERANCE):
            raise ValueError(f"point ({pnt}) is {separation} from edge")

        # Method 2: project the point onto the edge
        # There are known issues with the OCP methods for some
        # curves which may return negative values or incorrect values at
        # end points.

        # Extract the normalized parameter using OCCT GeomAPI_ProjectPointOnCurve
        curve = BRep_Tool.Curve_s(self.wrapped, float(), float())
        projector = GeomAPI_ProjectPointOnCurve(pnt.to_pnt(), curve)
        param = projector.LowerDistanceParameter()
        # Note that for some periodic curves the LowerDistanceParameter might
        # be outside the given range
        curve_adaptor = BRepAdaptor_Curve(self.wrapped)
        if curve_adaptor.IsPeriodic():
            param = param_min + ((param - param_min) % curve_adaptor.Period())
        u_value = GCPnts_AbscissaPoint.Length_s(curve_adaptor, param_min, param)
        u_value /= GCPnts_AbscissaPoint.Length_s(curve_adaptor)
        if not self.is_forward:
            u_value = 1 - u_value

        # Validate that GeomAPI_ProjectPointOnCurve worked correctly
        if (self.position_at(u_value) - pnt).length < TOLERANCE:
            return u_value if normalize else param

        # Method 3: search the edge for the point
        # Note that this search takes about 1.3ms on a complex curve while the
        # OCP methods take about 0.4ms.

        # This algorithm finds the normalized [0, 1] parameter of a point on an edge
        # by minimizing the 3D distance between the edge and the given point.
        #
        # Because some edges (e.g., BSplines) can have multiple local minima in the
        # distance function, we subdivide the [0, 1] domain into 2^n intervals
        # (logarithmic refinement) and perform a bounded minimization in each subinterval.
        #
        # The first solution found with an error smaller than the geometric resolution
        # is returned. If no such minimum is found after all subdivisions, a runtime error
        # is raised.

        max_divisions = 10  # Logarithmic refinement depth

        for division in range(max_divisions):
            intervals = 2**division
            step = 1.0 / intervals

            for i in range(intervals):
                lo, hi = i * step, (i + 1) * step

                result = minimize_scalar(
                    lambda u: (self.position_at(u) - pnt).length,
                    bounds=(lo, hi),
                    method="bounded",
                    options={"xatol": TOLERANCE / 2},
                )

                # Early exit if we're below resolution limit
                if (
                    result.fun
                    < (
                        self @ (result.x + TOLERANCE) - self @ (result.x - TOLERANCE)
                    ).length
                ):
                    normalized = round(float(result.x), TOL_DIGITS)
                    return (
                        normalized if normalize else self._occt_param_at(normalized)[1]
                    )

        raise RuntimeError("Unable to find parameter, Edge is too complex")

    def project_to_shape(
        self,
        target_object: Shape,
        direction: VectorLike | None = None,
        center: VectorLike | None = None,
        hit: Hit | Callable[[ShapeList[Wire]], Iterable[Wire]] = Hit.ALL,
    ) -> ShapeList[Edge]:
        """Project Edge

        Project an Edge onto a Shape generating new edges on the surfaces of the object
        one and only one of `direction` or `center` must be provided. Note that one or
        more edges may be generated depending on the topology of the target object and
        location/direction of projection; they come back nearest first, and ``hit``
        keeps all of them, the nearest, the farthest, or the visible ones. For any
        other selection ``hit`` may be a callable given the projections as wires,
        nearest first, that returns those to keep.

        To avoid flipping the normal of a face built with the projected wire the orientation
        of the output wires are forced to be the same as self.

        Args:
          target_object: Object to project onto
          direction: Parallel projection direction. Defaults to None.
          center: Conical center of projection. Defaults to None.
          hit (Hit | Callable, optional): which of the projections to keep, or a
              selector called with the projected wires, nearest first, returning
              those to keep. Defaults to Hit.ALL.

        Returns:
          : Projected Edge(s)

        Raises:
          ValueError: Only one of direction or center must be provided

        """
        projected_wires = Wire(self).project_to_shape(
            target_object, direction, center, hit
        )
        return projected_wires.edges()

    def reversed(self, reconstruct: bool = False) -> Edge:
        """reversed

        Return a copy of self with the opposite orientation.

        Args:
            reconstruct (bool, optional): rebuild edge instead of setting OCCT flag.
                Defaults to False.

        Returns:
            Edge: reversed
        """
        if self.is_empty:
            raise ValueError("An empty edge can't be reversed")

        assert isinstance(self._wrapped, TopoDS_Edge)

        if reconstruct:
            first, last = BRep_Tool.Range_s(self._wrapped)
            curve = BRep_Tool.Curve_s(self._wrapped, first, last)
            first = curve.ReversedParameter(first)
            last = curve.ReversedParameter(last)
            topods_edge = BRepBuilderAPI_MakeEdge(curve.Reversed(), last, first).Edge()
        else:
            topods_edge = TopoDS.Edge(self.wrapped.Reversed())
        return self._copied(lambda _: topods_edge, keep_history=False)

    def to_analytic(self, tolerance: float = TOLERANCE) -> Edge:
        """to_analytic

        This edge as a line, a circular arc or an elliptical arc, if it is one.

        The kernel often describes a curve as a BSPLINE where a simpler one
        would do: a straight edge of a projected view, or an arc that has been
        through a conversion. Such an edge is replaced here by one of the same
        shape, ends and direction whose :attr:`geom_type` says what it is. A
        line is tried first, then a circle, then an ellipse.

        An edge that is not one of these within ``tolerance``, or is already a
        line or a conic, is returned as it is, so this can be applied to any
        edge.

        Args:
            tolerance (float, optional): how far the edge may be from the line,
                circle or ellipse that replaces it. Defaults to TOLERANCE.

        Raises:
            ValueError: the edge is empty

        Returns:
            Edge: the analytic edge, or this edge if it has no analytic form
        """
        if self.is_empty:
            raise ValueError("Can't find the analytic form of an empty edge")

        if self.geom_type in (
            GeomType.LINE,
            GeomType.CIRCLE,
            GeomType.ELLIPSE,
            GeomType.HYPERBOLA,
            GeomType.PARABOLA,
        ):
            return self

        start, middle, end = (self.position_at(u).to_pnt() for u in (0, 0.5, 1))

        line = gp_Lin()
        if ShapeAnalysis_CanonicalRecognition(self.wrapped).IsLine(tolerance, line):
            topods_edge = BRepBuilderAPI_MakeEdge(start, end).Edge()
            return self._copied(lambda _: topods_edge, keep_history=False)

        circle = gp_Circ()
        conic: gp_Circ | gp_Elips | None = circle
        if not ShapeAnalysis_CanonicalRecognition(self.wrapped).IsCircle(
            tolerance, circle
        ):
            conic = _ellipse_through(self, tolerance)
        if conic is None:
            return self

        # The conic's parameter runs counter clockwise about its axis. Where the
        # edge runs the other way, turn the axis over rather than the edge.
        u_start = ElCLib.Parameter_s(conic, start)
        if self.is_closed:
            span = 2 * pi
            u_check = ElCLib.Parameter_s(conic, self.position_at(0.25).to_pnt())
            clockwise = (u_check - u_start) % (2 * pi) > pi
        else:
            span = (ElCLib.Parameter_s(conic, end) - u_start) % (2 * pi)
            u_check = ElCLib.Parameter_s(conic, middle)
            clockwise = (u_check - u_start) % (2 * pi) > span
        if clockwise:
            frame = conic.Position()
            conic.SetPosition(
                gp_Ax2(
                    frame.Location(), frame.Direction().Reversed(), frame.XDirection()
                )
            )
            u_start = ElCLib.Parameter_s(conic, start)
            if not self.is_closed:
                span = 2 * pi - span

        topods_edge = BRepBuilderAPI_MakeEdge(conic, u_start, u_start + span).Edge()
        return self._copied(lambda _: topods_edge, keep_history=False)

    def trim(self, start: float | VectorLike, end: float | VectorLike) -> Edge:
        """trim

        Create a new edge by keeping only the section between start and end.

        Args:
            start (float | VectorLike): 0.0 <= start < 1.0 or point on edge
            end (float  | VectorLike): 0.0 < end <= 1.0 or point on edge

        Raises:
            TypeError: invalid input, must be float or VectorLike
            ValueError: can't trim empty edge

        Returns:
            Edge: trimmed edge
        """

        # Get the normalized edge parameters
        start_u = Mixin1D._to_param(self, start, "start")
        end_u = Mixin1D._to_param(self, end, "end")

        start_point = self.position_at(start_u)

        # Convert the normalized edge parameters into curve parameters
        comp_curve_start, parm_start, _ = self._occt_param_at(start_u)
        _comp_curve_end, parm_end, _ = self._occt_param_at(end_u)

        # Rebuild the edge
        trimmed_edge = Edge(
            BRepBuilderAPI_MakeEdge(
                BRep_Tool.Curve_s(
                    self.wrapped,
                    comp_curve_start.FirstParameter(),
                    comp_curve_start.LastParameter(),
                ),
                *sorted([parm_start, parm_end]),
            ).Edge()
        )

        # Reverse it if necessary
        same_start = (trimmed_edge.position_at(0) - start_point).length < TOLERANCE
        same_direction = (
            self.tangent_at(start_u).dot(trimmed_edge.tangent_at(0)) > 1 - TOLERANCE
        )
        if same_start and same_direction:
            return trimmed_edge
        return trimmed_edge.reversed(reconstruct=True)

    def trim_to_length(self, start: float | VectorLike, length: float) -> Edge:
        """trim_to_length

        Create a new edge starting at the given normalized parameter of a
        given length.

        Args:
            start (float | VectorLike): 0.0 <= start < 1.0 or point on edge
            length (float): target length

        Raise:
            ValueError: can't trim empty edge

        Returns:
            Edge: trimmed edge
        """
        if self.is_empty:
            raise ValueError("Can't trim empty edge")

        start_u = Mixin1D._to_param(self, start, "start")

        new_curve = BRep_Tool.Curve_s(self.wrapped, float(), float())

        # Create an adaptor for the curve
        adaptor_curve = GeomAdaptor_Curve(new_curve)

        # Find the parameter corresponding to the desired length, walking along
        # the curve the way the edge is oriented
        parm_start = self.param_at(start_u)
        abscissa_point = GCPnts_AbscissaPoint(
            adaptor_curve, length if self.is_forward else -length, parm_start
        )

        # Get the parameter at the desired length
        parm_end = abscissa_point.Parameter()

        # Trim the curve to the desired length
        first, last = sorted([parm_start, parm_end])
        trimmed_curve = Geom_TrimmedCurve(new_curve, first, last)

        new_edge = Edge(BRepBuilderAPI_MakeEdge(trimmed_curve).Edge())
        return new_edge if self.is_forward else new_edge.reversed(reconstruct=True)

    def trim_to_other(
        self: Edge,
        other: Shape | Axis | Location | Plane | VectorLike,
    ) -> Edge:
        """Return the shortest Edge of self trimmed by other, or the empty Edge if
        they don't intersect"""

        other_obj = Vector(other) if isinstance(other, Sequence) else other

        # Find all of the possible intersections: vertices and edges
        intersections = self.intersect(other_obj)

        if not intersections:
            return Edge()

        # Get the vertices from any edges and all of the other vertices
        intersection_pnts = intersections.vertices()

        # Trim to all of the intersection points
        self_trims = ShapeList([self.trim(0, pnt) for pnt in intersection_pnts])

        # Take the closest one
        shortest_trimmed_self = self_trims.sort_by(Edge.length)[0]

        return shortest_trimmed_self

    @property
    def is_infinite(self) -> bool:
        """Check if edge is infinite (LINE with length > 1e100)."""
        return self.geom_type == GeomType.LINE and self.length > 1e100

    def trim_infinite(self, half_length: float) -> Edge:
        """Trim an infinite line edge to a finite length.

        OCCT's boolean operations struggle with very long edges (length > 1e100).
        This method trims such edges to a reasonable size centered at edge.center().

        For non-infinite edges, returns self unchanged.

        Args:
            half_length: Half-length of the resulting edge

        Returns:
            Trimmed edge if infinite, otherwise self
        """
        if not self.is_infinite:
            return self

        origin = self.center()
        direction = (self.end_point() - self.start_point()).normalized()

        return Edge.make_line(
            origin - direction * half_length,
            origin + direction * half_length,
        )


class Wire(Mixin1D[TopoDS_Wire]):
    """A Wire in build123d is a topological entity representing a connected sequence
    of edges forming a continuous curve or path in 3D space. Wires are essential
    components in modeling complex objects, defining boundaries for surfaces or
    solids. They store information about the connectivity and order of edges,
    allowing precise definition of paths within a 3D model."""

    build123d_type: ClassVar[str] = "Wire"
    order = 1.5
    # ---- Constructor ----

    @overload
    def __init__(
        self,
        obj: TopoDS_Wire,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a wire from an OCCT TopoDS_Wire

        Args:
            obj (TopoDS_Wire, optional): OCCT Wire.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    @overload
    def __init__(
        self,
        edge: Edge,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a Wire from an Edge

        Args:
            edge (Edge): Edge to convert to Wire
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    @overload
    def __init__(
        self,
        wire: Wire,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a Wire from an Wire - used when the input could be an Edge or Wire.

        Args:
            wire (Wire): Wire to convert to another Wire
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    @overload
    def __init__(
        self,
        wire: Curve,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a Wire from a Curve.

        Args:
            wire (Curve): Curve to convert to a Wire
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    @overload
    def __init__(
        self,
        edges: Iterable[Edge],
        sequenced: bool = False,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a wire from Edges

        Build a Wire from the provided unsorted Edges. If sequenced is True the
        Edges are placed in such that the end of the nth Edge is coincident with
        the n+1th Edge forming an unbroken sequence. Note that sequencing a list
        is relatively slow.

        Args:
            edges (Iterable[Edge]): Edges to assemble
            sequenced (bool, optional): arrange in order. Defaults to False.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    def __init__(self, *args, **kwargs):
        curve, edge, edges, wire, sequenced, obj, label, color, parent = (None,) * 9

        if args:
            l_a = len(args)
            if isinstance(args[0], TopoDS_Wire):
                obj, label, color, parent = args[:4] + (None,) * (4 - l_a)
            elif isinstance(args[0], Edge):
                edge, label, color, parent = args[:4] + (None,) * (4 - l_a)
            elif isinstance(args[0], Wire):
                wire, label, color, parent = args[:4] + (None,) * (4 - l_a)
            elif (
                hasattr(args[0], "wrapped")
                and isinstance(args[0].wrapped, TopoDS_Compound)
                and topods_dim(args[0].wrapped) == 1
            ):  # Curve
                curve, label, color, parent = args[:4] + (None,) * (4 - l_a)
            elif isinstance(args[0], Iterable):
                edges, sequenced, label, color, parent = args[:5] + (None,) * (5 - l_a)

        unknown_args = ", ".join(
            set(kwargs.keys()).difference(
                [
                    "curve",
                    "wire",
                    "edge",
                    "edges",
                    "sequenced",
                    "obj",
                    "label",
                    "color",
                    "parent",
                ]
            )
        )
        if unknown_args:
            raise ValueError(f"Unexpected argument(s) {unknown_args}")

        obj = kwargs.get("obj", obj)
        edge = kwargs.get("edge", edge)
        edges = kwargs.get("edges", edges)
        sequenced = kwargs.get("sequenced", sequenced)
        label = kwargs.get("label", label)
        color = kwargs.get("color", color)
        parent = kwargs.get("parent", parent)
        wire = kwargs.get("wire", wire)
        curve = kwargs.get("curve", curve)

        if edge is not None:
            edges = [edge]
        elif curve is not None:
            edges = curve.edges()
        if wire is not None:
            obj = wire.wrapped
        elif edges:
            obj = Wire._make_wire(edges, False if sequenced is None else sequenced)

        super().__init__(
            obj=obj,
            label="" if label is None else label,
            color=color,
            parent=parent,
        )

    # ---- Class Methods ----

    @classmethod
    def _make_wire(cls, edges: Iterable[Edge], sequenced: bool = False) -> TopoDS_Wire:
        """_make_wire

        Build a Wire from the provided unsorted Edges. If sequenced is True the
        Edges are placed in such that the end of the nth Edge is coincident with
        the n+1th Edge forming an unbroken sequence. Note that sequencing a list
        is relatively slow.

        Args:
            edges (Iterable[Edge]): Edges to assemble
            sequenced (bool, optional): arrange in order. Defaults to False.

        Raises:
            ValueError: Edges are disconnected and can't be sequenced.
            RuntimeError: Wire is empty

        Returns:
            Wire: assembled edges
        """

        def closest_to_end(current: Wire, unplaced_edges: list[Edge]) -> Edge:
            """Return the Edge closest to the end of last_edge"""
            target_point = current.position_at(1)

            sorted_edges = sorted(
                unplaced_edges,
                key=lambda e: min(
                    (target_point - e.position_at(0)).length,
                    (target_point - e.position_at(1)).length,
                ),
            )
            return sorted_edges[0]

        edges = list(edges)
        if sequenced:
            placed_edges = [edges.pop(0)]
            unplaced_edges = edges

            while unplaced_edges:
                next_edge = closest_to_end(Wire(placed_edges), unplaced_edges)
                next_edge_index = unplaced_edges.index(next_edge)
                placed_edges.append(unplaced_edges.pop(next_edge_index))

            edges = placed_edges

        # The kernel merges end vertices that coincide within tolerance but are
        # not shared, and which vertex survives varies between runs and
        # platforms. Substitute the first in input order so the result repeats.
        #
        # A vertex is only substituted where the tolerance of the one kept
        # reaches it, so that the kept vertex still lies on the end of each
        # edge it now closes. The kernel also merges vertices further apart
        # than that, up to the sum of their two tolerances, by making a new
        # vertex of larger tolerance between them. Those joins, and an edge so
        # short that its own two ends would merge, are left as they are: there
        # the choice of vertex is back in the hands of the kernel and may still
        # vary between runs and platforms.
        vertices = [
            vertex
            for edge in edges
            if not edge.is_empty
            for vertex in (
                TopExp.FirstVertex_s(edge.wrapped),
                TopExp.LastVertex_s(edge.wrapped),
            )
        ]
        points = [BRep_Tool.Pnt_s(vertex) for vertex in vertices]
        tolerances = [BRep_Tool.Tolerance_s(vertex) for vertex in vertices]
        tree = cKDTree(
            np.reshape([(point.X(), point.Y(), point.Z()) for point in points], (-1, 3))
        )
        first = list(range(len(vertices)))
        # pairs come as (i, j) with i < j; give each j its earliest match
        for i, j in sorted(
            tree.query_pairs(max(tolerances, default=0.0)), key=lambda p: p[::-1]
        ):
            kept = first[i]
            other_end = j ^ 1  # the two ends of an edge are listed together
            if (
                first[j] == j
                and points[kept].Distance(points[j]) <= tolerances[kept]
                and (
                    first[other_end] != kept or vertices[j].IsSame(vertices[other_end])
                )
            ):
                first[j] = kept
        reshaper = BRepTools_ReShape()
        for vertex, index in zip(vertices, first):
            if not vertex.IsSame(vertices[index]):
                reshaper.Replace(
                    vertex.Oriented(ta.TopAbs_FORWARD),
                    vertices[index].Oriented(ta.TopAbs_FORWARD),
                )

        wire_builder = BRepBuilderAPI_MakeWire()
        combined_edges = List_TopoDS_Shape()
        for edge in edges:
            if not edge.is_empty:
                combined_edges.Append(reshaper.Apply(edge.wrapped))
        wire_builder.Add(combined_edges)

        wire_builder.Build()
        if not wire_builder.IsDone():
            if wire_builder.Error() == BRepBuilderAPI_NonManifoldWire:
                warnings.warn(
                    "Wire is non manifold (e.g. branching, self intersecting)",
                    stacklevel=2,
                )
            elif wire_builder.Error() == BRepBuilderAPI_EmptyWire:
                raise RuntimeError("Wire is empty")
            elif wire_builder.Error() == BRepBuilderAPI_DisconnectedWire:
                raise ValueError("Edges are disconnected")

        return wire_builder.Wire()

    @classmethod
    def combine(
        cls, wires: Iterable[Wire | Edge], tol: float = 1e-9
    ) -> ShapeList[Wire]:
        """combine

        Combine a list of wires and edges into a list of Wires.

        Args:
            wires (Iterable[Wire |  Edge]): unsorted
            tol (float, optional): tolerance. Defaults to 1e-9.

        Returns:
            ShapeList[Wire]: Wires
        """

        edges_in = HSequence_TopoDS_Shape()
        wires_out = HSequence_TopoDS_Shape()

        for edge in [e for w in wires for e in w.edges()]:
            if not edge.is_empty:
                edges_in.Append(edge.wrapped)

        ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges_in, tol, False, wires_out)

        wires = ShapeList()
        for i in range(wires_out.Length()):
            wires.append(Wire(tcast(TopoDS_Wire, downcast(wires_out.Value(i + 1)))))

        return wires

    @classmethod
    def extrude(cls, obj: Shape, direction: VectorLike) -> Wire:
        """extrude - invalid operation for Wire"""
        raise ValueError("Wires can't be created by extrusion")

    @classmethod
    def make_circle(cls, radius: float, plane: Plane = Plane.XY) -> Wire:
        """make_circle

        Makes a circle centered at the origin of plane

        Args:
            radius (float): circle radius
            plane (Plane): base plane. Defaults to Plane.XY

        Returns:
            Wire: a circle
        """
        circle_edge = Edge.make_circle(radius, plane=plane)
        return Wire([circle_edge])

    @classmethod
    def make_convex_hull(
        cls, limits: Iterable[Edge | Vertex | VectorLike], tolerance: float = 1e-3
    ) -> Wire:
        """make_convex_hull

        Create a wire of minimum length enclosing all of the provided edges and
        points. A point on the hull becomes a sharp corner.

        Note that edges can't overlap each other.

        Args:
            limits (Iterable[Edge | Vertex | VectorLike]): edges and points, given
                as vertices or as coordinates, defining the convex hull
            tolerance (float): allowable error as a fraction of each edge length.
                Defaults to 1e-3.

        Raises:
            ValueError: edges overlap

        Returns:
            Wire: convex hull perimeter
        """
        # Algorithm:
        # 1) create a cloud of points along all edges
        # 2) create a convex hull which returns facets/simplices as pairs of point indices
        # 3) find facets that are within an edge but not adjacent and store trim and
        #    new connecting edge data
        # 4) find facets between edges and store trim and new connecting edge data
        # 5) post process the trim data to remove duplicates and store in pairs
        # 6) create  connecting edges
        # 7) create trim edges from the original edges and the trim data
        # 8) return a wire version of all the edges

        # Possible enhancement: The accuracy of the result could be improved and the
        # execution time reduced by adaptively placing more points around where the
        # connecting edges contact the arc.

        # if any(
        #     [
        #         edge_pair[0].overlaps(edge_pair[1])
        #         for edge_pair in combinations(edges, 2)
        #     ]
        # ):
        #     raise ValueError("edges overlap")
        limits = list(limits)
        fragments_per_edge = int(2 / tolerance)
        points_lookup = {}  # lookup from point index to edge/position on edge
        points: list[Vector] = []  # convex hull point cloud

        # Create points along each edge and the lookup structure
        for edge_index, edge in enumerate(limits):
            if not isinstance(edge, Edge):
                # Never trimmed: both hull facets through a point share its index
                points_lookup[len(points)] = (edge_index, 0.0)
                points.append(Vector(edge))
                continue
            for i in range(fragments_per_edge):
                param = i / (fragments_per_edge - 1)
                points_lookup[len(points)] = (edge_index, param)
                points.append(edge.position_at(param))

        convex_hull = ConvexHull([tuple(point)[:2] for point in points])

        # Filter the fragments
        connecting_edge_data = []
        trim_points: dict[int, list[int]] = {}
        for simplice in convex_hull.simplices:
            edge0 = points_lookup[simplice[0]][0]
            edge1 = points_lookup[simplice[1]][0]
            # Look for connecting edges between edges
            if edge0 != edge1:
                if edge0 not in trim_points:
                    trim_points[edge0] = [simplice[0]]
                else:
                    trim_points[edge0].append(simplice[0])
                if edge1 not in trim_points:
                    trim_points[edge1] = [simplice[1]]
                else:
                    trim_points[edge1].append(simplice[1])
                connecting_edge_data.append(
                    (
                        (edge0, points_lookup[simplice[0]][1], simplice[0]),
                        (edge1, points_lookup[simplice[1]][1], simplice[1]),
                    )
                )
            # Look for connecting edges within an edge
            elif abs(simplice[0] - simplice[1]) != 1:
                start_pnt = min(simplice.tolist())
                end_pnt = max(simplice.tolist())
                if edge0 not in trim_points:
                    trim_points[edge0] = [start_pnt, end_pnt]
                else:
                    trim_points[edge0].extend([start_pnt, end_pnt])
                connecting_edge_data.append(
                    (
                        (edge0, points_lookup[start_pnt][1], start_pnt),
                        (edge0, points_lookup[end_pnt][1], end_pnt),
                    )
                )

        trim_data = {}
        for edge_index, start_end_pnts in trim_points.items():
            s_points = sorted(start_end_pnts)
            f_points = []
            for i in range(0, len(s_points) - 1, 2):
                if s_points[i] != s_points[i + 1]:
                    f_points.append(tuple(s_points[i : i + 2]))
            trim_data[edge_index] = f_points

        connecting_edges = [
            Edge.make_line(points[line[0][2]], points[line[1][2]])
            for line in connecting_edge_data
        ]
        trimmed_edges = [
            tcast(Edge, limits[edge_index]).trim(
                points_lookup[trim_pair[0]][1], points_lookup[trim_pair[1]][1]
            )
            for edge_index, trim_pairs in trim_data.items()
            for trim_pair in trim_pairs
        ]
        hull_wire = Wire(connecting_edges + trimmed_edges, sequenced=True)
        return hull_wire

    @classmethod
    def make_ellipse(
        cls,
        x_radius: float,
        y_radius: float,
        plane: Plane = Plane.XY,
        start_angle: float = 360.0,
        end_angle: float = 360.0,
        angular_direction: AngularDirection = AngularDirection.COUNTER_CLOCKWISE,
        closed: bool = True,
    ) -> Wire:
        """make ellipse

        Makes an ellipse centered at the origin of plane.

        Args:
            x_radius (float): x radius of the ellipse (along the x-axis of plane)
            y_radius (float): y radius of the ellipse (along the y-axis of plane)
            plane (Plane, optional): base plane. Defaults to Plane.XY.
            start_angle (float, optional): _description_. Defaults to 360.0.
            end_angle (float, optional): _description_. Defaults to 360.0.
            angular_direction (AngularDirection, optional): arc direction.
                Defaults to AngularDirection.COUNTER_CLOCKWISE.
            closed (bool, optional): close the arc. Defaults to True.

        Returns:
            Wire: an ellipse
        """
        ellipse_edge = Edge.make_ellipse(
            x_radius, y_radius, plane, start_angle, end_angle, angular_direction
        )

        if start_angle != end_angle and closed:
            line = Edge.make_line(ellipse_edge.end_point(), ellipse_edge.start_point())
            wire = Wire([ellipse_edge, line])
        else:
            wire = Wire([ellipse_edge])

        return wire

    @classmethod
    def make_polygon(cls, vertices: Iterable[VectorLike], close: bool = True) -> Wire:
        """make_polygon

        Create an irregular polygon by defining vertices

        Args:
            vertices (Iterable[VectorLike]):
            close (bool, optional): close the polygon. Defaults to True.

        Returns:
            Wire: an irregular polygon
        """
        vectors = [Vector(v) for v in vertices]
        if (vectors[0] - vectors[-1]).length > TOLERANCE and close:
            vectors.append(vectors[0])

        wire_builder = BRepBuilderAPI_MakePolygon()
        for vertex in vectors:
            wire_builder.Add(vertex.to_pnt())

        return cls(wire_builder.Wire())

    @classmethod
    def make_rect(
        cls,
        width: float,
        height: float,
        plane: Plane = Plane.XY,
    ) -> Wire:
        """Make Rectangle

        Make a Rectangle centered on center with the given normal

        Args:
            width (float): width (local x)
            height (float): height (local y)
            plane (Plane, optional): plane containing rectangle. Defaults to Plane.XY.

        Returns:
            Wire: The centered rectangle
        """
        corners_local = [
            (width / 2, height / 2),
            (width / 2, height / -2),
            (width / -2, height / -2),
            (width / -2, height / 2),
        ]
        corners_world = [plane.from_local_coords(c) for c in corners_local]
        return Wire.make_polygon(corners_world, close=True)

    # ---- Static Methods ----
    @staticmethod
    def order_chamfer_edges(
        reference_edge: Edge | None, edges: tuple[Edge, Edge]
    ) -> tuple[Edge, Edge]:
        """Order the edges of a chamfer relative to a reference Edge"""
        if reference_edge:
            edge1, edge2 = edges
            if edge1 == reference_edge:
                return edge1, edge2
            if edge2 == reference_edge:
                return edge2, edge1
            raise ValueError("reference edge not in edges")
        return edges

    # ---- Instance Methods ----

    def _split_parts(self, split_result: TopoDS_Shape) -> list[TopoDS_Shape]:
        """A split wire is one connected wire, its halves sharing the section
        vertices, so the pieces to classify by side are its edges"""
        return _topods_entities(split_result, "Edge")

    def _split_side(self, parts: list[TopoDS_Shape]) -> list[TopoDS_Shape]:
        """The edges on one side of a split joined into a wire per connected
        run"""
        if not parts:
            return parts
        return [
            wire.wrapped
            for wire in Wire.combine(Edge(TopoDS.Edge(part)) for part in parts)
        ]

    def chamfer_2d(
        self,
        distance: float,
        distance2: float,
        vertices: Iterable[Vertex],
        edge: Edge | None = None,
    ) -> Wire:
        """chamfer_2d

        Apply 2D chamfer to a wire

        Args:
            distance (float): chamfer length
            distance2 (float): chamfer length
            vertices (Iterable[Vertex]): vertices to chamfer
            edge (Edge): identifies the side where length is measured. The vertices must be
                part of the edge

        Returns:
            Wire: chamfered wire
        """
        if self.is_empty:
            raise ValueError("Can't chamfer empty wire")

        reference_edge = edge

        # Create a face to chamfer
        unchamfered_face = _make_topods_face_from_wires(self.wrapped)
        chamfer_builder = BRepFilletAPI_MakeFillet2d(unchamfered_face)

        vertex_edge_map = (
            IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher()
        )
        TopExp.MapShapesAndAncestors_s(
            unchamfered_face, ta.TopAbs_VERTEX, ta.TopAbs_EDGE, vertex_edge_map
        )

        for v in vertices:
            if not v:
                continue
            edge_list = vertex_edge_map.FindFromKey(v.wrapped)

            # Only the two ends are wanted; iterating the kernel list through
            # Python is slow (see kernel.list_shapes), so take them directly
            edges = (
                Edge(tcast(TopoDS_Edge, downcast(edge_list.First()))),
                Edge(tcast(TopoDS_Edge, downcast(edge_list.Last()))),
            )

            edge1, edge2 = Wire.order_chamfer_edges(reference_edge, edges)
            if not edge1.is_empty and not edge2.is_empty:
                chamfer_builder.AddChamfer(
                    TopoDS.Edge(edge1.wrapped),
                    TopoDS.Edge(edge2.wrapped),
                    distance,
                    distance2,
                )

        chamfer_builder.Build()
        chamfered_face = chamfer_builder.Shape()
        # Fix the shape
        shape_fix = ShapeFix_Shape(chamfered_face)
        shape_fix.Perform()
        chamfered_face = downcast(shape_fix.Shape())
        if not isinstance(chamfered_face, TopoDS_Face):
            raise RuntimeError("An internal error occurred creating the chamfer")
        # Return the outer wire
        result = Wire(BRepTools.OuterWire_s(chamfered_face))
        return result._made_by(
            ShapeHistory.from_algorithm(chamfer_builder, [self.wrapped], result.wrapped)
        )

    def close(self) -> Wire:
        """Close a Wire"""
        if not self.is_closed:
            edge = Edge.make_line(self.end_point(), self.start_point())
            return_value = Wire.combine((self, edge))[0]
        else:
            return_value = self

        return return_value

    def edges(self, select: Select = Select.ALL) -> ShapeList[Edge]:
        """edges - all the edges in this Shape, in connection order"""
        if self.is_empty:
            return ShapeList()
        # The WireExplorer is a tool to explore the edges of a wire in a connection order.
        explorer = BRepTools_WireExplorer(self.wrapped)

        edge_list: ShapeList[Edge] = ShapeList()
        explored = Map_TopoDS_Shape_TopTools_ShapeMapHasher()
        while explorer.More():
            explored_edge = explorer.Current()
            explored.Add(explored_edge)
            next_edge = Edge(explored_edge)
            # pylint: disable=attribute-defined-outside-init
            next_edge._extracted_from(self)
            edge_list.append(next_edge)
            explorer.Next()

        # The WireExplorer skips edges at the branch vertices of non-manifold
        # wires; those are appended after the edges it found, whose order is
        # left as the explorer gave it
        all_edges = TopExp_Explorer(self.wrapped, ta.TopAbs_EDGE)
        while all_edges.More():
            topods_edge = all_edges.Current()
            if explored.Add(topods_edge):
                missing_edge = Edge(TopoDS.Edge(topods_edge))
                missing_edge._extracted_from(self)
                edge_list.append(missing_edge)
            all_edges.Next()
        return self._select(edge_list, select)

    def fillet_2d(self, radius: float, vertices: Iterable[Vertex]) -> Wire:
        """fillet_2d

        Apply 2D fillet to a wire

        Args:
            radius (float):
            vertices (Iterable[Vertex]): vertices to fillet

        Raises:
            RuntimeError: Internal error
            ValueError: empty wire

        Returns:
            Wire: filleted wire
        """
        if self.is_empty:
            raise ValueError("Can't fillet an empty wire")

        wire_pln = self.common_plane()
        if wire_pln is None:
            raise ValueError(f"Wire is not planar {self}")

        # Force the wire to Plane.XY for the fillet operation
        filleted_wire: Wire = tcast(Wire, wire_pln.to_local_coords(self))
        record = ShapeHistory.from_relocation(self.wrapped, filleted_wire.wrapped)
        for vertex in vertices:
            vertex_local: Vertex = tcast(Vertex, wire_pln.to_local_coords(vertex))
            current_vertex = filleted_wire.vertices().sort_by_distance(vertex_local)[0]
            if (current_vertex.center() - vertex_local.center()).length > TOLERANCE:
                raise ValueError(f"Could not find fillet vertex on wire: {vertex}")
            before_corner = filleted_wire
            filleted_wire = _fillet_wire_corner(
                filleted_wire, current_vertex, radius, original_vertex=vertex
            )
            if filleted_wire is not before_corner:
                record.merge(filleted_wire._history)

        # Return the filleted wire to the wire plane
        globalized_filleted_wire: Wire = tcast(
            Wire, wire_pln.from_local_coords(filleted_wire)
        )
        record.merge(
            ShapeHistory.from_relocation(
                filleted_wire.wrapped, globalized_filleted_wire.wrapped
            )
        )

        # Transform the wire back to the original location not that of the wire_pln
        old_loc = globalized_filleted_wire.location
        # pylint: disable=attribute-defined-outside-init
        new_loc = Location(self._wrapped.Location())
        geometry_adjust = new_loc.inverse() * old_loc
        trsf = geometry_adjust.wrapped.Transformation()
        base_wire = globalized_filleted_wire.wrapped.Located(TopLoc_Location())
        record.merge(
            ShapeHistory.from_relocation(globalized_filleted_wire.wrapped, base_wire)
        )
        transformer = BRepBuilderAPI_Transform(base_wire, trsf, True)
        transformed = TopoDS.Wire(transformer.Shape())
        record.merge(ShapeHistory.from_algorithm(transformer, [base_wire], transformed))
        # Located() returns a new shape, so `transformed` keeps its own location
        # and the move can be recorded against it
        final_wire = Wire(TopoDS.Wire(transformed.Located(self._wrapped.Location())))
        record.merge(ShapeHistory.from_relocation(transformed, final_wire.wrapped))

        # Ensure the wire direction is the same
        if self.is_forward != final_wire.is_forward:
            final_wire.wrapped.Reverse()

        return final_wire._made_by(record)

    def fix_degenerate_edges(self, precision: float) -> Wire:
        """fix_degenerate_edges

        Fix a Wire that contains degenerate (very small) edges

        Args:
            precision (float): minimum value edge length

        Returns:
            Wire: fixed wire
        """
        if self.is_empty:
            raise ValueError("Can't fix an empty edge")

        sf_w = ShapeFix_Wireframe(self.wrapped)
        sf_w.SetPrecision(precision)
        sf_w.SetMaxTolerance(1e-6)
        sf_w.FixSmallEdges()
        sf_w.FixWireGaps()
        return Wire(tcast(TopoDS_Wire, downcast(sf_w.Shape())))

    def geom_adaptor(self) -> BRepAdaptor_CompCurve:
        """Return the Geom Comp Curve for this Wire"""
        if self.is_empty:
            raise ValueError("Can't get geom adaptor of empty wire")

        return BRepAdaptor_CompCurve(self.wrapped)

    def _continuous_location(
        self, distance: float, position_mode: PositionMode
    ) -> Location:
        """The corrected frame carried along the wire from its start

        The frame at the start of each edge has a roll of its own about the
        tangent, so the frames of two edges can't be compared directly. Along
        one edge the roll cancels: the motion from its start to a point on it
        is the same however its frame is rolled. The frame at the start of the
        wire is therefore carried by the motion along each edge in turn, which
        is how the kernel carries a section swept along the wire.
        """
        remaining = distance
        if position_mode == PositionMode.PARAMETER:
            remaining *= self.length
        remaining = min(max(remaining, 0.0), self.length)

        carried = self._continuous_frames()
        edge, frame = next(carried)
        for following in carried:
            if remaining <= edge.length:
                break
            remaining -= edge.length
            edge, frame = following
        start = edge.location_at(0, frame_method=FrameMethod.CORRECTED)
        here = edge.location_at(
            min(remaining, edge.length), PositionMode.LENGTH, FrameMethod.CORRECTED
        )
        return here * start.inverse() * frame

    def _continuous_frames(self) -> Iterator[tuple[Edge, Location]]:
        """Each edge of the wire in order, with the corrected frame carried to
        its start from the start of the wire, see :meth:`_continuous_location`"""
        frame = None
        for edge in self.order_edges():
            start = edge.location_at(0, frame_method=FrameMethod.CORRECTED)
            frame = start if frame is None else frame
            yield edge, frame
            end = edge.location_at(1, frame_method=FrameMethod.CORRECTED)
            frame = end * start.inverse() * frame

    def order_edges(self) -> ShapeList[Edge]:
        """Return the edges in self ordered by wire direction and orientation"""

        # Sorting by a reversed wire runs against the orientation of its edges
        sorted_edges = self.edges().sort_by(self, reverse=not self.is_forward)
        ordered_edges = ShapeList([sorted_edges[0]])

        for edge in sorted_edges[1:]:
            last_edge = ordered_edges[-1]
            if abs(last_edge @ 1 - edge @ 0) < TOLERANCE:
                ordered_edges.append(edge)
            else:
                ordered_edges.append(edge.reversed())

        return ordered_edges

    def geom_equal(
        self,
        other: Wire,
        tol: float = 1e-6,
        num_interpolation_points: int = 5,
    ) -> bool:
        """Compare two wires for geometric equality within tolerance.

        This compares the geometric properties of two wires by comparing their
        constituent edges pairwise. Two independently created wires with the
        same geometry will return True.

        Args:
            other: Wire to compare with
            tol: Tolerance for numeric comparisons. Defaults to 1e-6.
            num_interpolation_points: Number of points to sample for unknown
                curve types. Defaults to 5.

        Returns:
            bool: True if wires are geometrically equal within tolerance
        """
        if not isinstance(other, Wire):
            return False

        # Use order_edges to ensure consistent edge ordering and orientation
        edges1 = self.order_edges()
        edges2 = other.order_edges()
        if len(edges1) != len(edges2):
            return False
        return all(
            e1.geom_equal(e2, tol, num_interpolation_points)
            for e1, e2 in zip(edges1, edges2)
        )

    def param_at(self, position: float) -> float:
        """
        Return the OCCT comp-curve parameter corresponding to the given wire position.
        This is *not* the edge composite parameter; it is the parameter of the wire’s
        BRepAdaptor_CompCurve.
        """
        curve = self.geom_adaptor()

        # Compute the correct target point along the wire
        target_pnt = self.position_at(position)

        # Project to comp-curve parameter
        extrema = Extrema_ExtPC(target_pnt.to_pnt(), curve)
        if not extrema.IsDone() or extrema.NbExt() == 0:
            raise RuntimeError("Failed to find point on curve")

        min_dist = float("inf")
        closest_pnt = None
        closest_param = None
        for i in range(1, extrema.NbExt() + 1):
            dist = extrema.SquareDistance(i)
            if dist < min_dist:
                min_dist = dist
                closest_pnt = extrema.Point(i).Value()
                closest_param = extrema.Point(i).Parameter()

        if (
            closest_pnt is None
            or (Vector(tcast(gp_Pnt, closest_pnt)) - target_pnt).length > TOLERANCE
        ):
            raise RuntimeError("Failed to find point on curve")

        return tcast(float, closest_param)

    def param_at_point(self, point: VectorLike, normalize: bool = True) -> float:
        """
        Return the parameter for the point closest to this wire.

        This method projects the given point onto the wire, finds the nearest edge,
        and accumulates arc lengths to determine its position along the wire. With
        `normalize=True`, it returns an arc-length fraction in [0.0, 1.0], where:

        - 0.0 corresponds to the start of the wire
        - 1.0 corresponds to the end of the wire

        With `normalize=False`, it returns the native parameter of the wire's
        `BRepAdaptor_CompCurve`. This parameter is not a linear rescaling of the
        normalized fraction.

        Args:
            point (VectorLike): The point to project onto the wire.
            normalize (bool): Return an arc-length fraction when True or the native
                comp-curve parameter when False. Defaults to True.

        Raises:
            ValueError: Can't find point on empty wire

        Returns:
            float: Normalized arc-length fraction or native comp-curve parameter for
            the projected point.
        """
        if self.is_empty:
            raise ValueError("Can't find point on empty wire")

        point_on_curve = Vector(point)
        vertex_on_curve = Vertex(point_on_curve)
        assert not vertex_on_curve.is_empty

        separation = self.distance_to(point)
        if not isclose_b(separation, 0, abs_tol=TOLERANCE):
            raise ValueError(f"point ({point}) is {separation} from wire")

        extrema = BRepExtrema_DistShapeShape(vertex_on_curve.wrapped, self.wrapped)
        extrema.Perform()
        if not extrema.IsDone() or extrema.NbSolution() == 0:
            raise ValueError("point is not on Wire")

        supp_type = extrema.SupportTypeShape2(1)

        if supp_type == BRepExtrema_SupportType.BRepExtrema_IsOnEdge:
            closest_topods_edge = tcast(
                TopoDS_Edge, downcast(extrema.SupportOnShape2(1))
            )
            closest_topods_edge_param = extrema.ParOnEdgeS2(1)[0]
        elif supp_type == BRepExtrema_SupportType.BRepExtrema_IsVertex:
            v_hit = tcast(TopoDS_Vertex, downcast(extrema.SupportOnShape2(1)))
            vertex_edge_map = (
                IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher()
            )
            TopExp.MapShapesAndAncestors_s(
                self.wrapped, ta.TopAbs_VERTEX, ta.TopAbs_EDGE, vertex_edge_map
            )
            closest_topods_edge = tcast(
                TopoDS_Edge, downcast(vertex_edge_map.FindFromKey(v_hit).First())
            )
            closest_topods_edge_param = BRep_Tool.Parameter_s(
                v_hit, closest_topods_edge
            )

        curve_adaptor = BRepAdaptor_Curve(closest_topods_edge)
        param_min, param_max = BRep_Tool.Range_s(closest_topods_edge)
        if curve_adaptor.IsPeriodic():
            closest_topods_edge_param = (
                (closest_topods_edge_param - param_min) % curve_adaptor.Period()
            ) + param_min
        param_pair = (
            (param_min, closest_topods_edge_param)
            if closest_topods_edge.Orientation() == TopAbs_Orientation.TopAbs_FORWARD
            else (closest_topods_edge_param, param_max)
        )
        distance_along_wire = GCPnts_AbscissaPoint.Length_s(curve_adaptor, *param_pair)

        # Find all of the edges prior to the closest edge
        wire_explorer = BRepTools_WireExplorer(self.wrapped)
        while wire_explorer.More():
            topods_edge = wire_explorer.Current()
            # Skip degenerate edges
            if BRep_Tool.Degenerated_s(topods_edge):
                wire_explorer.Next()
                continue
            # Stop when we find the closest edge
            if topods_edge.IsEqual(closest_topods_edge):
                break
            # Add the length of the current edge to the running total
            distance_along_wire += GCPnts_AbscissaPoint.Length_s(
                BRepAdaptor_Curve(topods_edge)
            )
            wire_explorer.Next()

        # The explorer follows the wire's orientation while position_at and
        # the other methods taking a position measure a reversed wire from
        # its other end, so that is where the result has to be measured from
        u_value = distance_along_wire / self.length
        normalized = u_value if self.is_forward else 1 - u_value
        return normalized if normalize else self.param_at(normalized)

    def _occt_param_at(
        self, position: float, position_mode: PositionMode = PositionMode.PARAMETER
    ) -> tuple[BRepAdaptor_Curve, float, bool]:
        """
        Map a position along this wire to the underlying OCCT edge and curve parameter.

        Unlike the edge version, this method determines which constituent edge of the
        wire contains the requested position, then returns a curve adaptor for that
        edge together with the corresponding OCCT parameter.

        The interpretation of `position` depends on `position_mode`:

        - ``PositionMode.PARAMETER``: `position` is a normalized parameter in [0, 1]
        across the entire wire.
        - ``PositionMode.DISTANCE``: `position` is an arc length distance along the wire.

        Edge and wire orientation (`is_forward`) is respected so that positions are
        measured consistently along the wire.

        Args:
            position (float): Position along the wire, either a normalized parameter
                (0-1) or a distance, depending on `position_mode`.
            position_mode (PositionMode, optional): How to interpret `position`.
                Defaults to ``PositionMode.PARAMETER``.

        Returns:
            tuple[BRepAdaptor_Curve, float]: The curve adaptor for the specific edge
            at the given position, the corresponding OCCT parameter on that edge and
            if edge is_forward.
        """
        # Normalize to absolute distance along the wire
        if position_mode == PositionMode.PARAMETER:
            if not self.is_forward:
                position = 1.0 - position
            distance = position * self.length
        else:
            if not self.is_forward:
                position = self.length - position
            distance = position

        # Build ordered edges and cumulative lengths
        self_edges = self.edges()
        edge_lengths = [e.length for e in self_edges]
        cumulative_lengths = []
        total = 0.0
        for edge_length in edge_lengths:
            total += edge_length
            cumulative_lengths.append(total)

        # Clamp distance
        if distance <= 0.0:
            edge_idx = 0
            local_dist = 0.0
        elif distance >= total:
            edge_idx = len(self_edges) - 1
            local_dist = edge_lengths[edge_idx]
        else:
            edge_idx = bisect_right(cumulative_lengths, distance)
            prev_cum = cumulative_lengths[edge_idx - 1] if edge_idx > 0 else 0.0
            local_dist = distance - prev_cum

        target_edge = self_edges[edge_idx]

        # Convert local distance to edge fraction
        local_frac = (
            0.0 if target_edge.length == 0 else (local_dist / target_edge.length)
        )

        # The fraction is measured the way the edge is traversed, which param_at
        # honours for a reversed edge
        occt_edge_param = target_edge.param_at(local_frac)

        edge_curve_adaptor = target_edge.geom_adaptor()
        return edge_curve_adaptor, occt_edge_param, target_edge.is_forward

    def project_to_shape(
        self,
        target_object: Shape,
        direction: VectorLike | None = None,
        center: VectorLike | None = None,
        hit: Hit | Callable[[ShapeList[Wire]], Iterable[Wire]] = Hit.ALL,
    ) -> ShapeList[Wire]:
        """Project Wire

        Project a Wire onto a Shape generating new wires on the surfaces of the object
        one and only one of `direction` or `center` must be provided. Note that one or
        more wires may be generated depending on the topology of the target object and
        location/direction of projection; they come back nearest first, and ``hit``
        keeps all of them, the nearest, the farthest, or the visible ones, what a
        viewer behind the wire looking along the direction sees. For any other
        selection ``hit`` may be a callable given the wires, nearest first, that
        returns those to keep.

        To avoid flipping the normal of a face built with the projected wire the orientation
        of the output wires are forced to be the same as self.

        Args:
          target_object: Object to project onto
          direction: Parallel projection direction. Defaults to None.
          center: Conical center of projection. Defaults to None.
          hit (Hit | Callable, optional): which of the projections to keep, or a
              selector called with the wires, nearest first, returning those to
              keep. Defaults to Hit.ALL. Hit.VISIBLE needs a direction.

        Returns:
          : Projected wire(s)

        Raises:
          ValueError: Only one of direction or center must be provided
          ValueError: Hit.VISIBLE needs a direction

        """
        if self.is_empty or not target_object:
            raise ValueError("Can't project empty Wires or to empty Shapes")

        if direction is not None and center is None:
            direction_vector = Vector(direction).normalized()
            center_point = Vector()  # for typing, never used
        elif center is not None and direction is None:
            direction_vector = None
            center_point = Vector(center)
        else:
            raise ValueError("Provide exactly one of direction or center")

        if hit == Hit.VISIBLE:
            if direction_vector is None:
                raise ValueError("Hit.VISIBLE needs a direction, not a center")
            # The silhouette module builds its results from Edge and Wire, so
            # it sits above this one and cannot be imported at module level
            # pylint: disable=import-outside-toplevel
            from .silhouette import visible_curves

            return visible_curves(self, target_object, direction_vector)

        # Project the wire on the target object
        if direction_vector is not None:
            projection_object = BRepProj_Projection(
                self.wrapped,
                target_object.wrapped,
                gp_Dir(*direction_vector),
            )
        else:
            projection_object = BRepProj_Projection(
                self.wrapped,
                target_object.wrapped,
                gp_Pnt(*center_point),
            )

        # Generate a list of the projected wires with aligned orientation
        output_wires: ShapeList[Wire] = ShapeList()
        target_orientation = self.wrapped.Orientation()
        while projection_object.More():
            projected_wire = projection_object.Current()
            if target_orientation == projected_wire.Orientation():
                output_wires.append(Wire(projected_wire))
            else:
                output_wires.append(
                    Wire(tcast(TopoDS_Wire, downcast(projected_wire.Reversed())))
                )
            projection_object.Next()

        logger.debug("wire generated %d projected wires", len(output_wires))

        # BRepProj_Projection is inconsistent in the order that it returns projected
        # wires, sometimes front first and sometimes back - so sort this out by sorting
        # by distance from the original planar wire
        if len(output_wires) > 1:
            output_wires_distances = []
            planar_wire_center = self.center()
            for output_wire in output_wires:
                output_wire_center = output_wire.center()
                if direction_vector is not None:
                    output_wire_direction = (
                        output_wire_center - planar_wire_center
                    ).normalized()
                    if output_wire_direction.dot(direction_vector) >= 0:
                        output_wires_distances.append(
                            (
                                output_wire,
                                (output_wire_center - planar_wire_center).length,
                            )
                        )
                else:
                    output_wires_distances.append(
                        (
                            output_wire,
                            (output_wire_center - center_point).length,
                        )
                    )

            output_wires_distances.sort(key=lambda x: x[1])
            logger.debug(
                "projected, filtered and sorted wire list is of length %d",
                len(output_wires_distances),
            )
            output_wires = ShapeList([w[0] for w in output_wires_distances])

        if callable(hit):
            output_wires = ShapeList(hit(output_wires))
        elif hit == Hit.NEAREST:
            output_wires = output_wires[:1]
        elif hit == Hit.FARTHEST:
            output_wires = output_wires[-1:]

        # Clean the wires remove cases where projection artificially split edges
        cleaned_wires = ShapeList([w.clean() for w in output_wires])

        return cleaned_wires

    def stitch(self, other: Wire) -> Wire:
        """Attempt to stitch wires

        Args:
            other (Wire): wire to combine

        Raises:
            ValueError: Can't stitch empty wires

        Returns:
            Wire: stitched wires
        """
        if self.is_empty or not other:
            raise ValueError("Can't stitch empty wires")

        wire_builder = BRepBuilderAPI_MakeWire()
        wire_builder.Add(TopoDS.Wire(self.wrapped))
        wire_builder.Add(TopoDS.Wire(other.wrapped))
        wire_builder.Build()

        return self.__class__.cast(wire_builder.Wire())

    def _to_bspline(self) -> Edge:
        """
        Collapse this wire into a single BSpline edge (internal use).

        Concatenates the wire's constituent edges—**in topological order**—into one
        `Geom_BSplineCurve` using OCP/OCCT's `GeomConvert_CompCurveToBSplineCurve`.
        Degenerate edges are skipped. The resulting topology is a **single Edge**;
        former junctions between original edges become **internal spline knots**
        (C0 corners) but **not vertices**.

        ⚠️ Not intended for general user workflows. The loss of vertex boundaries
        can make downstream operations (e.g., splitting at vertices, continuity checks,
        feature recognition) surprising. This is primarily useful for internal tasks
        that benefit from a single-curve representation (e.g., length/abscissa queries
        or parameter mapping along the entire wire).

        Behavior & caveats:
        - Orientation and section order follow the wire's topological sequence.
        - Junctions with only C0 continuity are preserved as spline knots, not as
            topological vertices.
        - The returned edge's parameterization is that of the composite BSpline
            (not a normalized [0,1] wire parameter).
        - Failure to append any segment or to build the final edge raises an error.

        Raises:
            RuntimeError: If any segment cannot be appended to the composite spline
                or the final BSpline edge cannot be built.
            ValueError: Empty Wire

        Returns:
            Edge: A single edge whose geometry is `GeomType.BSPLINE`.
        """
        # Build a single Geom_BSplineCurve from the wire, in *topological order*
        builder = GeomConvert_CompCurveToBSplineCurve()
        if self.is_empty:
            raise ValueError("Can't convert an empty wire")
        wire_explorer = BRepTools_WireExplorer(self.wrapped)

        while wire_explorer.More():
            topods_edge = wire_explorer.Current()
            # Skip degenerate edges
            if BRep_Tool.Degenerated_s(topods_edge):
                wire_explorer.Next()
                continue
            param_min, param_max = BRep_Tool.Range_s(topods_edge)
            new_curve = BRep_Tool.Curve_s(topods_edge, float(), float())
            trimmed_curve = Geom_TrimmedCurve(new_curve, param_min, param_max)

            # Append this edge's trimmed curve into the composite spline.
            ok = builder.Add(trimmed_curve, TOLERANCE)
            if not ok:
                raise RuntimeError("Failed to build bspline.")
            wire_explorer.Next()

        edge_builder = BRepBuilderAPI_MakeEdge(builder.BSplineCurve())
        if not edge_builder.IsDone():
            raise RuntimeError("Failed to build bspline.")

        return Edge(edge_builder.Edge())

    def trim(self: Wire, start: float | VectorLike, end: float | VectorLike) -> Wire:
        """Trim a wire between [start, end] normalized over total length.

        Args:
            start (float | VectorLike): normalized start position (0.0 to <1.0) or point
            end (float | VectorLike): normalized end position (>0.0 to 1.0) or point

        Returns:
            Wire: trimmed Wire
        """
        start_u = Mixin1D._to_param(self, start, "start")
        end_u = Mixin1D._to_param(self, end, "end")

        start_u, end_u = sorted([start_u, end_u])

        # Extract the edges in order
        ordered_edges = self.edges().sort_by(self)
        if not self.is_forward:
            # The edges of a reversed wire run against its positions, so turn
            # each around for the position along it to start where it is met
            ordered_edges = ShapeList(edge.reversed() for edge in ordered_edges)

        # If this is really just an edge, skip the complexity of a Wire
        if len(ordered_edges) == 1:
            ordered_edge = ordered_edges[0]  # pylint: disable=no-member
            t_edge = ordered_edge.trim(start_u, end_u)  # pylint: disable=no-member
            return Wire([t_edge])

        total_length = self.length
        start_len = start_u * total_length
        end_len = end_u * total_length

        trimmed_edges = []
        cur_length = 0.0

        for edge in ordered_edges:
            edge_len = edge.length
            edge_start = cur_length
            edge_end = cur_length + edge_len
            cur_length = edge_end

            if edge_end <= start_len or edge_start >= end_len:
                continue  # skip

            if edge_start >= start_len and edge_end <= end_len:
                trimmed_edges.append(edge)  # keep whole Edge
            else:
                # Normalize trim points relative to this edge
                trim_start_len = max(start_len, edge_start)
                trim_end_len = min(end_len, edge_end)

                u0 = (trim_start_len - edge_start) / edge_len
                u1 = (trim_end_len - edge_start) / edge_len

                if abs(u1 - u0) > TOLERANCE:
                    trimmed_edges.append(edge.trim(u0, u1))

        return Wire(trimmed_edges)


def edges_to_wires(edges: Iterable[Edge], tol: float = 1e-6) -> ShapeList[Wire]:
    """Convert edges to a list of wires.

    Args:
      edges: Iterable[Edge]:
      tol: float:  (Default value = 1e-6)

    Returns:

    """

    edges_in = HSequence_TopoDS_Shape()
    wires_out = HSequence_TopoDS_Shape()

    for edge in edges:
        if not edge.is_empty:
            edges_in.Append(edge.wrapped)
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges_in, tol, False, wires_out)

    wires: ShapeList[Wire] = ShapeList()
    for i in range(wires_out.Length()):
        # wires.append(Wire(downcast(wires_out.Value(i + 1))))
        wires.append(Wire(TopoDS.Wire(wires_out.Value(i + 1))))

    return wires


def offset_topods_face(face: TopoDS_Face, amount: float) -> TopoDS_Shape:
    """Offset a topods_face"""
    offsetor = BRepOffset_MakeOffset()
    offsetor.Initialize(face, Offset=amount, Tol=TOLERANCE)
    offsetor.MakeOffsetShape()

    return offsetor.Shape()


def topo_explore_connected_edges(
    edge: Edge,
    parent: Shape | None = None,
    continuity: ContinuityLevel = ContinuityLevel.C0,
) -> ShapeList[Edge]:
    """
    Find edges connected to the given edge with at least the requested continuity.

    Args:
        edge: The reference edge to explore from.
        parent: Optional parent Shape. If None, uses edge.topo_parent.
        continuity: Minimum required continuity (C0/G0, C1/G1, C2/G2).

    The edge may be a moved copy of one of the parent's edges - it shares that
    edge's TShape at another Location - in which case the connected edges are
    returned in the moved edge's frame.

    Returns:
        ShapeList[Edge]: Connected edges meeting the continuity requirement.
    """
    continuity_map = {
        GeomAbs_C0: ContinuityLevel.C0,
        GeomAbs_G1: ContinuityLevel.C1,
        GeomAbs_C1: ContinuityLevel.C1,
        GeomAbs_G2: ContinuityLevel.C2,
        GeomAbs_C2: ContinuityLevel.C2,
    }
    parent = parent if parent is not None else edge.topo_parent
    if parent is None:
        raise ValueError("edge has no valid parent")
    if not edge:
        raise ValueError("edge is empty")
    connected_edges = set()

    # Find all the TopoDS_Edges for this Shape
    topods_edges = [e.wrapped for e in parent.edges() if not e.is_empty]

    # Work with the parent's own copy of the edge so vertices match
    parent_edge = find_same_topods(edge.wrapped, topods_edges)
    if parent_edge is None:
        return ShapeList()
    given_topods_edge = TopoDS.Edge(parent_edge)
    relocation = relocation_between(given_topods_edge, edge.wrapped)

    for topods_edge in topods_edges:
        # # Don't match with the given edge
        if given_topods_edge.IsSame(topods_edge):
            continue
        # If the edge shares a vertex with the given edge they are connected
        common_topods_vertex = topo_explore_common_vertex(
            given_topods_edge, topods_edge
        )
        if not common_topods_vertex.is_empty:
            # shared_vertex is the TopoDS_Vertex common to edge1 and edge2
            u1 = BRep_Tool.Parameter_s(common_topods_vertex.wrapped, given_topods_edge)
            u2 = BRep_Tool.Parameter_s(common_topods_vertex.wrapped, topods_edge)

            # Build adaptors so OCCT can work on the curves
            curve1 = BRepAdaptor_Curve(given_topods_edge)
            curve2 = BRepAdaptor_Curve(topods_edge)

            # Get the GeomAbs_Shape enum continuity at the vertex
            actual_continuity = BRepLProp.Continuity_s(
                curve1, curve2, u1, u2, TOLERANCE, TOLERANCE
            )
            actual_level = continuity_map.get(actual_continuity, ContinuityLevel.C2)

            if actual_level >= continuity:
                connected_edges.add(topods_edge)

    if relocation.IsIdentity():
        return ShapeList(Edge(e) for e in connected_edges)
    return ShapeList(Edge(TopoDS.Edge(e.Moved(relocation))) for e in connected_edges)


def _edge_is_seam_of(edge: TopoDS_Edge, face: TopoDS_Face) -> bool:
    """Does ``face`` meet itself along ``edge``, as a cylinder does at its seam?"""
    count = 0
    explorer = TopExp_Explorer(face, ta.TopAbs_EDGE)
    while explorer.More():
        if explorer.Current().IsSame(edge):
            count += 1
        explorer.Next()
    return count > 1


def _edge_as_bounded_by(face: TopoDS_Face, edge: TopoDS_Edge) -> TopoDS_Edge:
    """``edge`` with the orientation it has in ``face``'s boundary."""
    explorer = TopExp_Explorer(face, ta.TopAbs_EDGE)
    while explorer.More():
        if explorer.Current().IsSame(edge):
            return TopoDS.Edge(explorer.Current())
        explorer.Next()
    raise ValueError("edge is not on the face")


def _dihedral_convexity(
    edge: TopoDS_Edge,
    face1: TopoDS_Face,
    face2: TopoDS_Face,
    samples: int = 7,
    sin_tolerance: float = 1e-4,
) -> Convexity:
    """Classify the crease between two faces along their shared edge.

    At each sample the outward normals of the two faces and the edge tangent,
    taken in the direction the second face's boundary runs, give the direction
    leading from the edge into the second face. That direction dips behind the
    first face's tangent plane at a convex crease and rises above it at a
    concave one. Normals that agree within ``sin_tolerance`` are a smooth join.
    Samples where either surface is degenerate, as at a cone's apex, are
    skipped.
    """
    curve = BRepAdaptor_Curve(edge)
    first, last = curve.FirstParameter(), curve.LastParameter()
    pcurve1 = BRep_Tool.CurveOnSurface_s(edge, face1, first, last)
    pcurve2 = BRep_Tool.CurveOnSurface_s(edge, face2, first, last)
    reversed_in_face2 = (
        _edge_as_bounded_by(face2, edge).Orientation()
        == TopAbs_Orientation.TopAbs_REVERSED
    )
    props1, props2 = BRepGProp_Face(face1), BRepGProp_Face(face2)

    kinds: set[Convexity] = set()
    for i in range(samples):
        param = first + (last - first) * (i + 0.5) / samples
        point, tangent = gp_Pnt(), gp_Vec()
        curve.D1(param, point, tangent)
        uv1, uv2 = pcurve1.Value(param), pcurve2.Value(param)
        normal1, normal2 = gp_Vec(), gp_Vec()
        props1.Normal(uv1.X(), uv1.Y(), point, normal1)
        props2.Normal(uv2.X(), uv2.Y(), point, normal2)
        if min(tangent.Magnitude(), normal1.Magnitude(), normal2.Magnitude()) < 1e-12:
            continue
        tangent.Normalize()
        normal1.Normalize()
        normal2.Normalize()
        if normal1.Crossed(normal2).Magnitude() < sin_tolerance:
            kinds.add(Convexity.SMOOTH)
            continue
        if reversed_in_face2:
            tangent.Reverse()
        into_face2 = normal2.Crossed(tangent)
        kinds.add(
            Convexity.CONVEX if into_face2.Dot(normal1) < 0 else Convexity.CONCAVE
        )

    if not kinds:
        raise ValueError("the faces are degenerate along this edge")
    turning = kinds - {Convexity.SMOOTH}
    if not turning:
        return Convexity.SMOOTH
    if len(turning) == 1:
        return turning.pop()
    return Convexity.SADDLE


def topo_explore_connected_faces(
    edge: Edge, parent: Shape | None = None
) -> list[TopoDS_Face]:
    """Given an edge extracted from a Shape, return the topods_faces connected to it

    The edge may be a moved copy of one of the parent's edges - it shares that
    edge's TShape at another Location - in which case the faces are returned in
    the moved edge's frame. An edge the parent doesn't contain has no faces.
    """

    if not edge:
        raise ValueError("Can't explore from an empty edge")

    parent = parent if parent is not None else edge.topo_parent
    if not parent:
        raise ValueError("edge has no valid parent")

    # make a edge --> faces mapping
    edge_face_map = (
        IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher()
    )
    TopExp.MapShapesAndAncestors_s(
        parent.wrapped, ta.TopAbs_EDGE, ta.TopAbs_FACE, edge_face_map
    )

    # Find the parent's own copy of the edge - the map keys on TShape and
    # Location, so a moved edge isn't found by Contains
    parent_edge = find_same_topods(
        edge.wrapped,
        (edge_face_map.FindKey(i + 1) for i in range(edge_face_map.Extent())),
    )
    if parent_edge is None:
        return []
    relocation = relocation_between(parent_edge, edge.wrapped)

    # Query the map and select only unique faces
    unique_face_map = IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher()
    for face in list_shapes(edge_face_map.FindFromKey(parent_edge)):
        unique_face_map.Add(face)
    return [
        TopoDS.Face(unique_face_map(i + 1).Moved(relocation))
        for i in range(unique_face_map.Extent())
    ]


Shape.register_shape_constructor(ta.TopAbs_EDGE, Edge)
Shape.register_shape_constructor(ta.TopAbs_WIRE, Wire)
Shape.register_geometry_constructor(Axis, Edge)
