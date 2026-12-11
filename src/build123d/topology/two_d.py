"""
build123d topology

name: two_d.py
by:   Gumyr
date: January 07, 2025

desc:

This module provides classes and methods for two-dimensional geometric entities in the build123d CAD
library, focusing on the `Face` and `Shell` classes. These entities form the building blocks for
creating and manipulating complex 2D surfaces and 3D shells, enabling precise modeling for CAD
applications.

Key Features:
- **Mixin2D**:
  - Adds shared functionality to `Face` and `Shell` classes, such as splitting, extrusion, and
    projection operations.

- **Face Class**:
  - Represents a 3D bounded surface with advanced features like trimming, offsetting, and Boolean
    operations.
  - Provides utilities for creating faces from wires, arrays of points, Bézier surfaces, and ruled
    surfaces.
  - Enables geometry queries like normal vectors, surface centers, and planarity checks.

- **Shell Class**:
  - Represents a collection of connected faces forming a closed surface.
  - Supports operations like lofting and sweeping profiles along paths.

- **Utilities**:
  - Includes methods for sorting wires into buildable faces and creating holes within faces
    efficiently.

The module integrates deeply with OpenCascade to leverage its powerful CAD kernel, offering robust
and extensible tools for surface and shell creation, manipulation, and analysis.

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
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Sequence
from math import degrees
from typing import TYPE_CHECKING, Any, ClassVar, Literal
from typing import cast as tcast
from typing import overload

import nanocct.TopAbs as ta
from nanocct.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from nanocct.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section
from nanocct.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
from nanocct.BRepClass import BRepClass_FaceClassifier
from nanocct.BRepExtrema import BRepExtrema_DistShapeShape
from nanocct.BRepFeat import BRepFeat_SplitShape
from nanocct.BRepFill import BRepFill
from nanocct.BRepGProp import BRepGProp, BRepGProp_Face
from nanocct.BRepLProp import BRepLProp_SLProps
from nanocct.BRepIntCurveSurface import BRepIntCurveSurface_Inter
from nanocct.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin
from nanocct.BRepOffsetAPI import BRepOffsetAPI_MakeFilling, BRepOffsetAPI_MakePipeShell
from nanocct.BRepPrimAPI import BRepPrimAPI_MakeRevol
from nanocct.BRepTools import BRepTools, BRepTools_ReShape
from nanocct.gce import gce_MakeLin
from nanocct.Geom import (
    Geom_BezierSurface,
    Geom_BSplineCurve,
    Geom_OffsetSurface,
    Geom_RectangularTrimmedSurface,
    Geom_Surface,
    Geom_TrimmedCurve,
)
from nanocct.GeomAbs import (
    GeomAbs_C0,
    GeomAbs_CurveType,
    GeomAbs_G1,
    GeomAbs_G2,
    GeomAbs_Intersection,
)
from nanocct.GeomAdaptor import GeomAdaptor_Surface
from nanocct.GeomAPI import (
    GeomAPI_PointsToBSplineSurface,
    GeomAPI_ProjectPointOnSurf,
)
from nanocct.GeomLib import GeomLib_IsPlanarSurface
from nanocct.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Pln, gp_Pnt, gp_Pnt2d, gp_Vec
from nanocct.GProp import GProp_GProps
from nanocct.Precision import Precision
from nanocct.ShapeAnalysis import ShapeAnalysis_Edge, ShapeAnalysis_Surface
from nanocct.ShapeFix import ShapeFix_Solid
from nanocct.Standard import (
    Standard_ConstructionError,
    Standard_Failure,
    Standard_NoSuchObject,
)
from nanocct.StdFail import StdFail_NotDone
from nanocct.NCollection import (
    NCollection_Array1,
    NCollection_HArray2,
    NCollection_List,
    NCollection_Sequence,
)
from nanocct.TopAbs import TopAbs_Orientation, TopAbs_State
from nanocct.TopoDS import (
    TopoDS_Edge,
    TopoDS_Face,
    TopoDS_Shape,
    TopoDS_Shell,
    TopoDS_Solid,
)
from nanocct import TopoDS
from nanocct.TopLoc import TopLoc_Location
from nanocct.BRep import BRep_Tool
from ocp_gordon import interpolate_curve_network
from typing_extensions import Self, deprecated

from build123d.build_enums import (
    CenterOf,
    ContinuityLevel,
    Convexity,
    GeomType,
    Hit,
    Keep,
    Kind,
    SweepFrame,
    Transition,
    Unit,
)
from build123d.geometry import (
    DEG2RAD,
    TOLERANCE,
    Axis,
    Color,
    Location,
    OrientedBoundBox,
    Plane,
    Vector,
    VectorLike,
)
from build123d.sheet_utils import (
    FaceMap,
    SheetMetalParameters,
    UnfoldOutput,
    UnfoldedFace,
    _unfold_shell,
    _uv_topods_edge,
    _uv_topods_face_with_map,
)

from .history import ShapeHistory
from .one_d import (
    Edge,
    Mixin1D,
    DrawingViewOutput,
    Wire,
    _split_edge_at_vertex,
    topo_explore_connected_faces,
)
from .shape_core import (
    TOPODS,
    Shape,
    ShapeList,
    SkipClean,
    _sew_topods_faces,
    _topods_entities,
    _topods_face_normal_at,
    downcast,
    get_top_level_topods_shapes,
    shapetype,
)
from .silhouette import (
    Viewer,
    _project_profile_by_extrusion,
    silhouette_edges,
    visible_regions,
)
from .utils import (
    _extrude_topods_shape,
    _make_loft,
    _make_topods_face_from_wires,
    _make_topods_face_on_surface,
    _make_topods_shell,
    _topods_face_center,
    _topods_face_position,
    _topods_point_on_face,
)
from .uv_offset import offset_face_2d
from .uv_write import UVFrame
from .zero_d import Vertex

if TYPE_CHECKING:  # pragma: no cover
    from .composite import Compound, Curve  # pylint: disable=R0801
    from .three_d import Solid  # pylint: disable=R0801


class Mixin2D(ABC, Shape[TOPODS]):
    """Additional methods to add to Face and Shell class"""

    # ---- Properties ----

    @property
    def _dim(self) -> int:
        """Dimension of Faces and Shells"""
        return 2

    # ---- Class Methods ----

    @classmethod
    def extrude(
        cls, obj: Shape, direction: VectorLike
    ) -> Edge | Face | Shell | Solid | Compound:
        """Unused - only here because Mixin1D is a subclass of Shape"""
        return NotImplemented

    # ---- Instance Methods ----

    @overload
    def __add__(self, other: None) -> Self: ...
    @overload
    def __add__(self, other: Shape | Iterable[Shape]) -> Self | Shell | Compound: ...
    def __add__(self, other: None | Shape | Iterable[Shape]) -> Self | Shell | Compound:
        """fuse shape to face/shell operator +

        When a Shell is involved the faces are sewn into a single Shell, which
        is what joining sheet surfaces along shared edges requires; a boolean
        fuse would leave the faces unmerged in a Compound. Sewing is used for
        ``Shell + Face``, ``Face + Shell`` and ``Shell + Shell``, and any 2D
        operand contributes its faces, so sketch objects work too::

            shell += Pos(X=10) * Rectangle(20, 10)

        Faces that cannot sew into one connected shell - disjoint pieces, or
        three faces meeting on an edge - raise ValueError rather than falling
        back to a fuse. A fuse would return a Compound, so the result type
        would depend on the geometry and every later operation would have to
        cope with either; ``Shell(faces)`` rejects the same input.

        Adding faces without a Shell involved is unchanged: coplanar faces fuse
        into a Face or Sketch as they always have.

        Raises:
            ValueError: operands are not all 2D
            ValueError: faces don't sew into one connected shell
        """
        summands = Shape._operands(other)
        # If there is nothing to add return the original object
        if not summands:
            return self

        # Only sew when a Shell is being built up, otherwise fuse as before
        if not isinstance(self, Shell) and not any(
            isinstance(summand, Shell) for summand in summands
        ):
            return super().__add__(other)

        if not all(summand._dim == 2 for summand in summands):
            raise ValueError("Only shapes with the same dimension can be added")

        own_faces = [f.wrapped for f in self.faces()]
        brought_faces = [f.wrapped for s in summands for f in s.faces()]
        all_faces = own_faces + brought_faces
        try:
            if len(all_faces) == 1:
                sum_shape: Shape = Shell(Face(all_faces[0]))
                record = ShapeHistory()
            else:
                # sewn here rather than by Shell(faces) to keep the sewing's
                # own account of what became of each face
                sewing = BRepBuilderAPI_Sewing(TOLERANCE)
                for face in all_faces:
                    sewing.Add(face)
                sewing.Perform()
                sewn = downcast(sewing.SewedShape())
                if not isinstance(sewn, TopoDS_Shell):
                    raise ValueError("the faces do not sew into one connected shell")
                sum_shape = Shell(sewn)
                record = ShapeHistory.from_sewing(sewing, all_faces)
        except (
            TypeError,
            ValueError,
            RuntimeError,
            Standard_ConstructionError,
        ) as exc:
            raise ValueError(
                "Unable to sew faces into a single connected Shell - faces must "
                "meet along shared edges, with at most two faces on an edge"
            ) from exc
        # as for a fuse: what this shell had was there before, the rest brought in
        sum_shape._made_by(record.with_inputs(own_faces, brought_faces))

        if SkipClean.clean:
            sum_shape = sum_shape.clean()

        self.copy_attributes_to(sum_shape, ["wrapped", "_NodeMixin__children"])

        return sum_shape

    def __neg__(self) -> Self:
        """Reverse normal operator -"""
        if self.is_empty:
            raise ValueError("Invalid Shape")
        new_surface = self._copied(
            lambda node: node.wrapped.Complemented(), keep_history=False
        )

        # As the surface has been modified, the parent is no longer valid
        new_surface.topo_parent = None

        return new_surface

    @overload
    def split_by_perimeter(
        self, perimeter: Edge | Wire, keep: Literal[Keep.INSIDE, Keep.OUTSIDE]
    ) -> Face | Shell | ShapeList[Face]:
        """split_by_perimeter and keep inside or outside"""

    @overload
    def split_by_perimeter(
        self, perimeter: Edge | Wire, keep: Literal[Keep.BOTH]
    ) -> tuple[
        Face | Shell | ShapeList[Face],
        Face | Shell | ShapeList[Face],
    ]:
        """split_by_perimeter and keep inside and outside"""

    @overload
    def split_by_perimeter(
        self, perimeter: Edge | Wire, keep: Literal[Keep.INSIDE] = Keep.INSIDE
    ) -> Face | Shell | ShapeList[Face]:
        """split_by_perimeter and keep inside (default)"""

    def split_by_perimeter(self, perimeter: Edge | Wire, keep: Keep = Keep.INSIDE):
        """split_by_perimeter

        Divide the faces of this object into those within the perimeter
        and those outside the perimeter.

        Note: this method may fail if the perimeter intersects shape edges.

        Args:
            perimeter (Union[Edge,Wire]): closed perimeter
            keep (Keep, optional): which object(s) to return. Defaults to Keep.INSIDE.

        Raises:
            ValueError: perimeter must be closed
            ValueError: keep must be one of Keep.INSIDE|OUTSIDE|BOTH

        Returns:
            Union[Face | Shell | ShapeList[Face],
            tuple[Face | Shell | ShapeList[Face]]: The result of the split operation.

            - **Keep.INSIDE**: Returns the inside part as a `Shell` or `Face`, or the empty Face
              if no inside part is found.
            - **Keep.OUTSIDE**: Returns the outside part as a `Shell` or `Face`, or the empty Face
              if no outside part is found.
            - **Keep.BOTH**: Returns a tuple `(inside, outside)` where each element is
              either a `Shell`, `Face`, or the empty Face if no corresponding part is found.

        """

        def get(los: NCollection_List[TopoDS_Shape]) -> list:
            """Return objects from a kernel list as a Python list"""
            shapes = []
            for _ in range(los.Size()):
                first = los.First()
                if not first.IsNull():
                    shapes.append(self.__class__.cast(first))
                los.RemoveFirst()
            return shapes

        def process_sides(sides):
            """Process sides to determine if it should be the empty Face, a
            single element, a Shell, or a ShapeList."""
            if not sides:
                return Face()
            if len(sides) == 1:
                return sides[0]
            # Attempt to create a shell
            potential_shell = _sew_topods_faces([s.wrapped for s in sides])
            if isinstance(potential_shell, TopoDS_Shell):
                return self.__class__.cast(potential_shell)
            return ShapeList(sides)

        def split_edge_at_vertices(edge: Edge, vertices: list[Vertex]) -> list[Edge]:
            """Split an edge at all given interior vertices."""
            segments = [edge]
            for vertex in vertices:
                next_segments = []
                for segment in segments:
                    if segment.distance_to(vertex) > TOLERANCE or any(
                        vertex.distance_to(edge_vertex) <= TOLERANCE
                        for edge_vertex in segment.vertices()
                    ):
                        next_segments.append(segment)
                        continue
                    split_edges = _split_edge_at_vertex(segment, vertex)
                    next_segments.extend(Edge(split_edge) for split_edge in split_edges)
                segments = next_segments
            return segments

        def add_unique_vertex(vertices: list[Vertex], vertex: Vertex) -> None:
            """Add vertex if it isn't already represented in the list."""
            if all(vertex.distance_to(existing) > TOLERANCE for existing in vertices):
                vertices.append(vertex)

        if keep not in {Keep.INSIDE, Keep.OUTSIDE, Keep.BOTH}:
            raise ValueError(
                "keep must be one of Keep.INSIDE, Keep.OUTSIDE, or Keep.BOTH"
            )

        # Process the perimeter
        if not perimeter.is_closed:
            raise ValueError("perimeter must be a closed Wire or Edge")
        perimeter_edges = NCollection_Sequence[TopoDS_Shape]()
        seams = [seam for face in self.faces() for seam in face.seams]
        for perimeter_edge in perimeter.edges():
            if not perimeter_edge:
                continue
            seam_vertices: list[Vertex] = []
            for seam in seams:
                seam_intersection = perimeter_edge.intersect(seam)
                if not seam_intersection:
                    continue
                for vertex in seam_intersection.vertices():
                    if all(
                        vertex.distance_to(edge_vertex) > TOLERANCE
                        for edge_vertex in perimeter_edge.vertices()
                    ):
                        add_unique_vertex(seam_vertices, vertex)
            for split_edge in split_edge_at_vertices(perimeter_edge, seam_vertices):
                perimeter_edges.Append(split_edge.wrapped)

        # Split the Face or Shell by the perimeter edges
        constructor = BRepFeat_SplitShape(self.wrapped)
        constructor.Add(perimeter_edges)
        constructor.Build()
        lefts: list[Shell | Face] = get(constructor.Left())
        rights: list[Shell | Face] = get(constructor.Right())

        left = process_sides(lefts)
        right = process_sides(rights)

        # Is left or right the inside?
        perimeter_length = perimeter.length
        left_perimeter_length = sum(e.length for e in left.edges()) if left else 0
        right_perimeter_length = sum(e.length for e in right.edges()) if right else 0
        left_inside = abs(perimeter_length - left_perimeter_length) < abs(
            perimeter_length - right_perimeter_length
        )
        if keep == Keep.BOTH:
            return (left, right) if left_inside else (right, left)
        if keep == Keep.INSIDE:
            return left if left_inside else right
        # keep == Keep.OUTSIDE:
        return right if left_inside else left

    # def face(self) -> Face | None:
    #     """Return the Face"""
    #     return Shape.get_single_shape(self, "Face")

    # def faces(self) -> ShapeList[Face]:
    #     """faces - all the faces in this Shape"""
    #     return Shape.get_shape_list(self, "Face")

    def find_intersection_points(
        self, other: Axis, tolerance: float = TOLERANCE
    ) -> list[tuple[Vector, Vector]]:
        """Find point and normal at intersection

        Return both the point(s) and normal(s) of the intersection of the axis and the shape

        Args:
            other (Axis): axis defining the intersection line
            tolerance (float, optional): intersection tolerance. Defaults to TOLERANCE.

        Returns:
            list[tuple[Vector, Vector]]: Point and normal of intersection
        """
        if self.is_empty:
            return []

        intersection_line = gce_MakeLin(other.wrapped).Value()
        intersect_maker = BRepIntCurveSurface_Inter()
        intersect_maker.Init(self.wrapped, intersection_line, tolerance)

        intersections = []
        while intersect_maker.More():
            inter_pt = intersect_maker.Pnt()
            # Calculate distance along axis
            distance = Plane(other).to_local_coords(Vector(inter_pt)).Z
            intersections.append(
                (
                    intersect_maker.Face(),  # TopoDS_Face
                    Vector(inter_pt),
                    distance,
                )
            )
            intersect_maker.Next()

        intersections.sort(key=lambda x: x[2])
        intersecting_faces = [i[0] for i in intersections]
        intersecting_points = [i[1] for i in intersections]
        intersecting_normals = [
            _topods_face_normal_at(f, intersecting_points[i].to_pnt())
            for i, f in enumerate(intersecting_faces)
        ]
        result = []
        for pnt, normal in zip(intersecting_points, intersecting_normals):
            result.append((pnt, normal))

        return result

    def _intersect(
        self,
        other: Shape | Vector | Location | Axis | Plane,
        tolerance: float = 1e-6,
        include_touched: bool = False,
    ) -> ShapeList | None:
        """Single-object intersection for Face/Shell.

        Returns same-dimension overlap or crossing geometry:
        - 2D + 2D → Face (coplanar overlap) + Edge (crossing curves)
        - 2D + Edge → Edge (on surface) + Vertex (piercing)
        - 2D + Solid/Compound → delegates to other._intersect(self)

        Args:
            other: Shape or geometry object to intersect with
            tolerance: tolerance for intersection detection
            include_touched: if True, include boundary contacts
                (only relevant when Solids are involved)
        """
        # Convert geometry objects to shapes
        other = Shape.as_shape(other)

        def filter_edges(
            section_edges: ShapeList[Edge], common_edges: ShapeList[Edge]
        ) -> ShapeList[Edge]:
            """Filter section edges, keeping only edges not on common face boundaries."""
            # Pre-compute bounding boxes for both sets (optimal=False for speed, filtering only)
            section_bboxes = [(e, e.bounding_box(optimal=False)) for e in section_edges]
            common_bboxes = [
                (ce, ce.bounding_box(optimal=False)) for ce in common_edges
            ]

            # Filter: remove section edges that coincide with common face boundaries
            filtered: ShapeList = ShapeList()
            for edge, edge_bbox in section_bboxes:
                is_common = any(
                    edge_bbox.intersects(ce_bbox, tolerance)
                    and edge.distance_to(ce) <= tolerance
                    for ce, ce_bbox in common_bboxes
                )
                if not is_common:
                    filtered.append(edge)
            return filtered

        results: ShapeList = ShapeList()

        # Trim infinite edges before OCCT operations
        if isinstance(other, Edge) and other.is_infinite:
            bbox = self.bounding_box(optimal=False)
            other = other.trim_infinite(
                bbox.diagonal + (other.center() - bbox.center()).length
            )

        # 2D + 2D: Common (coplanar overlap) AND Section (crossing curves)
        if isinstance(other, (Face, Shell)):
            # Common for coplanar overlap
            common = self._bool_op_list((self,), (other,), BRepAlgoAPI_Common())
            common_faces = common.expand()
            results.extend(common_faces)

            # Section for crossing curves (only edges, not vertices)
            # Vertices from Section are boundary contacts (touch), not intersections
            section = self._bool_op_list((self,), (other,), BRepAlgoAPI_Section())
            section_edges = ShapeList(
                [s for s in section if isinstance(s, Edge)]
            ).expand()

            if not common_faces:
                # No coplanar overlap - all section edges are valid crossings
                results.extend(section_edges)
            else:
                # Filter out edges on common face boundaries
                # (Section returns boundary of overlap region which are not crossings)
                common_edges: ShapeList[Edge] = ShapeList()
                for face in common_faces:
                    common_edges.extend(face.edges())
                results.extend(filter_edges(section_edges, common_edges))

        # 2D + Edge: Section for intersection
        elif isinstance(other, (Edge, Wire)):
            section = self._bool_op_list((self,), (other,), BRepAlgoAPI_Section())
            results.extend(section)

        # 2D + Vertex: point containment on surface
        elif isinstance(other, Vertex):
            if other.distance_to(self) <= tolerance:
                results.append(other)

        # Delegate to higher-order shapes (Solid, etc.)
        else:
            result = other._intersect(self, tolerance, include_touched)
            if result:
                results.extend(result)

        # Add boundary contacts if requested
        if include_touched and isinstance(other, (Face, Shell)):
            found_faces = ShapeList(r for r in results if isinstance(r, Face))
            found_edges = ShapeList(r for r in results if isinstance(r, Edge))
            results.extend(self.touch(other, tolerance, found_faces, found_edges))

        return results if results else None

    def touch(
        self,
        other: Shape,
        tolerance: float = 1e-6,
        found_faces: ShapeList | None = None,
        found_edges: ShapeList | None = None,
    ) -> ShapeList:
        """Find boundary contacts between this 2D shape and another shape.

        Returns the highest-dimensional contact at each location, filtered to
        avoid returning lower-dimensional boundaries of higher-dimensional contacts.

        For Face/Shell:
        - Face + Face → Vertex (shared corner or crossing point without edge/face overlap)
        - Face + Edge/Vertex → no touch (intersect already returns dim 0)

        Args:
            other: Shape to find contacts with
            tolerance: tolerance for contact detection
            found_faces: pre-found faces to filter against (from Mixin3D.touch)
            found_edges: pre-found edges to filter against (from Mixin3D.touch)

        Returns:
            ShapeList of contact shapes (Vertex only for 2D+2D)
        """

        # Helper functions for common geometric checks
        def vertex_on_edges(v: Vertex, edges: Iterable[Edge]) -> bool:
            return any(v.distance_to(e) <= tolerance for e in edges)

        def vertex_on_faces(v: Vertex, faces: Iterable[Face]) -> bool:
            return any(v.distance_to(f) <= tolerance for f in faces)

        def is_duplicate(v: Vertex, vertices: Iterable[Vertex]) -> bool:
            vec = Vector(v)
            return any(vec == Vector(ov) for ov in vertices)

        results: ShapeList = ShapeList()

        if isinstance(other, (Face, Shell)):
            # Get intersect results to filter against if not provided (direct call)
            if found_faces is None:
                found_faces = ShapeList()
                found_edges = ShapeList()
                intersect_results = self._intersect(
                    other, tolerance, include_touched=False
                )
                if intersect_results:
                    for r in intersect_results:
                        if isinstance(r, Face):
                            found_faces.append(r)
                        elif isinstance(r, Edge):
                            found_edges.append(r)
            elif found_edges is None:  # for mypy
                found_edges = ShapeList()

            # Use BRepExtrema to find all contact points
            # (vertex-vertex, vertex-edge, vertex-face)
            found_vertices: ShapeList = ShapeList()
            extrema = BRepExtrema_DistShapeShape()
            extrema.SetDeflection(
                tolerance * 1e-3
            )  # Higher precision to avoid duplicate solutions
            extrema.LoadS1(self.wrapped)
            extrema.LoadS2(other.wrapped)
            extrema.Perform()
            if extrema.IsDone() and extrema.Value() <= tolerance:
                for i in range(1, extrema.NbSolution() + 1):
                    pnt1 = extrema.PointOnShape1(i)
                    pnt2 = extrema.PointOnShape2(i)
                    if pnt1.Distance(pnt2) > tolerance:
                        continue

                    new_vertex = Vertex(pnt1.X(), pnt1.Y(), pnt1.Z())

                    # Skip duplicates early (cheap check)
                    if is_duplicate(new_vertex, found_vertices):
                        continue

                    # Skip edge-edge intersections, but allow corner touches
                    if (
                        vertex_on_edges(new_vertex, self.edges())
                        and vertex_on_edges(new_vertex, other.edges())
                        and not is_duplicate(new_vertex, self.vertices())
                        and not is_duplicate(new_vertex, other.vertices())
                    ):
                        continue

                    # Filter: only keep vertices that are not boundaries of
                    # higher-dimensional contacts (faces or edges)
                    if not vertex_on_faces(
                        new_vertex, found_faces
                    ) and not vertex_on_edges(new_vertex, found_edges):
                        results.append(new_vertex)
                        found_vertices.append(new_vertex)

        # Face + Edge/Vertex: no touch (intersect already covers dim 0)
        # Delegate to other shapes (Compound iterates, others return empty)
        else:
            results.extend(other.touch(self, tolerance))

        return results

    @abstractmethod
    def location_at(self, *args: Any, **kwargs: Any) -> Location:
        """A location from a face or shell"""

    def offset(self, amount: float) -> Self:
        """Offset a Face or Shell along its own surface normals

        Every point of the surface moves ``amount`` along the normal there, so a
        cylinder changes radius and the faces of a Shell stay joined. Positive
        values follow the face normal: on a sphere or a closed box shell that
        grows the shape, while on a surface whose normal points at its own
        centre of curvature it shrinks.

        A curved surface offset by exactly its radius of curvature collapses to
        zero area and is rejected. Offsetting further turns the surface inside
        out, which OpenCascade reports as success and this method does not
        detect: offsetting a radius 5 cylinder by 6 yields a radius 1 cylinder.

        To grow or shrink a face within its own surface, moving its boundary
        and not the face, use
        :meth:`Face.offset_2d <topology.Face.offset_2d>`.

        Args:
            amount (float): distance to offset, positive along the normal

        Raises:
            ValueError: the offset collapsed or inverted the surface

        Returns:
            Self: offset Face or Shell
        """
        if amount == 0:
            return copy.deepcopy(self)

        offset_builder = BRepOffset_MakeOffset()
        offset_builder.Initialize(
            self.wrapped,
            Offset=amount,
            Tol=TOLERANCE,
            Mode=BRepOffset_Skin,
            Intersection=True,
            SelfInter=False,
            Join=GeomAbs_Intersection,
            Thickening=False,
            RemoveIntEdges=True,
        )
        offset_builder.MakeOffsetShape()
        offset_shape = offset_builder.Shape()
        if offset_shape is None or offset_shape.IsNull():
            raise ValueError(f"Unable to offset {type(self).__name__} by {amount}")

        result = Mixin2D.cast(offset_shape)
        # The builder always returns a Shell; a Face offsets to a single face
        if isinstance(self, Face) and len(result.faces()) == 1:
            result = result.faces()[0]
        if result.area <= TOLERANCE:
            raise ValueError(
                f"Offsetting by {amount} collapsed the "
                f"{type(self).__name__} onto itself"
            )
        self.copy_attributes_to(result, ["wrapped", "_NodeMixin__children"])
        return tcast(Self, result)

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
        return Mixin1D.drawing_view(self, viewpoint, up, look_at, focus)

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


class Face(Mixin2D[TopoDS_Face]):
    """A Face in build123d represents a 3D bounded surface within the topological data
    structure. It encapsulates geometric information, defining a face of a 3D shape.
    These faces are integral components of complex structures, such as solids and
    shells. Face enables precise modeling and manipulation of surfaces, supporting
    operations like trimming, filleting, and Boolean operations."""

    build123d_type: ClassVar[str] = "Face"
    order = 2.0

    # ---- Constructor ----

    @overload
    def __init__(
        self,
        obj: TopoDS_Face | Plane,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
    ):
        """Build a Face from an OCCT TopoDS_Shape/TopoDS_Face

        Args:
            obj (TopoDS_Shape | Plane, optional): OCCT Face or Plane.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
        """

    @overload
    def __init__(
        self,
        outer_wire: Wire,
        inner_wires: Iterable[Wire] | None = None,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
        surface: Face | None = None,
    ):
        """Build a Face from a boundary Wire with optional hole Wires.

        The face lies on ``surface``'s surface, or on the plane the wires lie
        in when no surface is given. The surface is used untrimmed and where
        ``surface`` places it, so any face on the right surface will do: the
        wall of a cylinder or cone made with the surface's axis and radius,
        for instance. The wires must lie on that surface; they are not
        projected onto it from elsewhere.

        Args:
            outer_wire (Wire): closed perimeter wire
            inner_wires (Iterable[Wire], optional): holes. Defaults to None.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
            surface (Face, optional): a face on the surface to build on.
                Defaults to None: the plane the wires lie in.

        Raises:
            ValueError: a wire is not closed, the wires are not planar when no
                surface is given, or an empty surface
            RuntimeError: the wires do not lie on the surface
        """

    def __init__(self, *args: Any, **kwargs: Any):
        obj: TopoDS_Face | Plane | None
        outer_wire, inner_wires, obj, label, color, parent, surface = (None,) * 7

        if args:
            l_a = len(args)
            if isinstance(args[0], Plane):
                obj = args[0]
            elif isinstance(args[0], TopoDS_Shape):
                obj, label, color, parent = args[:4] + (None,) * (4 - l_a)
            elif isinstance(args[0], Wire):
                outer_wire, inner_wires, label, color, parent, surface = args[:6] + (
                    None,
                ) * (6 - l_a)

        unknown_args = ", ".join(
            set(kwargs.keys()).difference(
                [
                    "outer_wire",
                    "inner_wires",
                    "obj",
                    "label",
                    "color",
                    "parent",
                    "surface",
                ]
            )
        )
        if unknown_args:
            raise ValueError(f"Unexpected argument(s) {unknown_args}")

        obj = kwargs.get("obj", obj)
        outer_wire = kwargs.get("outer_wire", outer_wire)
        inner_wires = kwargs.get("inner_wires", inner_wires)
        label = kwargs.get("label", label)
        color = kwargs.get("color", color)
        parent = kwargs.get("parent", parent)
        surface = kwargs.get("surface", surface)

        if isinstance(obj, Plane):
            obj = BRepBuilderAPI_MakeFace(obj.wrapped).Face()

        if outer_wire is not None:
            inner_topods_wires = (
                [w.wrapped for w in inner_wires] if inner_wires is not None else []
            )
            if any(
                not BRep_Tool.IsClosed_s(w)
                for w in [outer_wire.wrapped] + inner_topods_wires
            ):
                raise ValueError("Face can only be created with closed wires")
            if surface is None:
                obj = _make_topods_face_from_wires(
                    outer_wire.wrapped, inner_topods_wires
                )
            else:
                if surface.is_empty:
                    raise ValueError("Can't build a face on an empty surface")
                obj = _make_topods_face_on_surface(
                    surface.wrapped, outer_wire.wrapped, inner_topods_wires
                )

        super().__init__(
            obj=obj,
            label="" if label is None else label,
            color=color,
            parent=parent,
        )
        # Faces can optionally record the plane it was created on for later extrusion
        self.created_on: Plane | None = None

    # ---- Properties ----

    @property
    def area_without_holes(self) -> float:
        """
        Calculate the total surface area of the face, including the areas of any holes.

        This property returns the overall area of the face as if the inner boundaries (holes)
        were filled in.

        Returns:
            float: The total surface area, including the area of holes. Returns 0.0 if
            the face is empty.
        """
        if self.is_empty:
            return 0.0

        return self.without_holes().area

    @property
    def axis_of_rotation(self) -> None | Axis:
        """Get the rotational axis of a cylinder or torus"""
        if self.is_empty:
            geom_type = GeomType.OTHER  # nothing has no axis
        else:
            # Get the underlying geometric surface
            surf: Geom_Surface = self.geom_adaptor()

            # Unwrap trimmed and offset surfaces to get at the basis surface
            while isinstance(
                surf, (Geom_RectangularTrimmedSurface, Geom_OffsetSurface)
            ):
                surf = surf.BasisSurface()

            # Get the geometry type from the geometric surface
            geom_type = Shape.geom_LUT_FACE[GeomAdaptor_Surface(surf).GetType()]

        # Determine the axis of rotation if there is one
        match geom_type:
            case GeomType.CONE:
                return Axis(surf.Cone().Axis())  # type: ignore[attr-defined]
            case GeomType.CYLINDER:
                return Axis(surf.Cylinder().Axis())  # type: ignore[attr-defined]
            case GeomType.SPHERE:
                ax3 = surf.Position()  # type: ignore[attr-defined]
                return Axis(gp_Ax1(ax3.Location(), ax3.Direction()))

            case GeomType.TORUS:
                return Axis(surf.Torus().Axis())  # type: ignore[attr-defined]
            case GeomType.REVOLUTION:
                return Axis(surf.Axis())  # type: ignore[attr-defined]
            case _:
                return None

    @property
    def extrusion_direction(self) -> None | Vector:
        """The direction a surface of linear extrusion is swept along, as a unit
        vector, or None for any other surface

        The sense is that of the underlying surface, which need not match the
        vector the face was extruded with.
        """
        if self.is_empty:
            return None
        surf: Geom_Surface = self.geom_adaptor()
        while isinstance(surf, (Geom_RectangularTrimmedSurface, Geom_OffsetSurface)):
            surf = surf.BasisSurface()
        if (
            Shape.geom_LUT_FACE[GeomAdaptor_Surface(surf).GetType()]
            != GeomType.EXTRUSION
        ):
            return None
        return Vector(surf.Direction())  # type: ignore[attr-defined]

    @property
    def axes_of_symmetry(self) -> list[Axis]:
        """Computes and returns the axes of symmetry for a planar face.

        The method determines potential symmetry axes by analyzing the face’s
        geometry:

        - It first validates that the face is non-empty and planar.

        - For faces with inner wires (holes), it computes the centroid of the
          holes and the face's overall center (COG).

            - If the holes' centroid significantly deviates from the COG (beyond
              a specified tolerance), the symmetry axis is taken along the line
              connecting these points; otherwise, each hole’s center is used to
              generate a candidate axis.

        - For faces without holes, candidate directions are derived by sampling
          midpoints along the outer wire's edges.

            - If curved edges are present, additional candidate directions are
              obtained from an oriented bounding box (OBB) constructed around the
              face.

        For each candidate direction, the face is split by a plane (defined
        using the candidate direction and the face’s normal).  The top half of the face
        is then mirrored across this plane, and if the area of the intersection between
        the mirrored half and the bottom half matches the bottom half’s area within a
        small tolerance, the direction is accepted as an axis of symmetry.

        Returns:
            list[Axis]: A list of Axis objects, each defined by the face's
                center and a direction vector, representing the symmetry axes of
                the face.

        Raises:
            ValueError: If the face or its underlying representation is empty.
            ValueError: If the face is not planar.
        """
        if self.is_empty:
            raise ValueError("Can't determine axes_of_symmetry of empty face")

        if not self.is_planar:
            raise ValueError("axes_of_symmetry only supports for planar faces")

        cog = self.center()
        normal = self.normal_at()
        shape_inner_wires = self.inner_wires()
        if shape_inner_wires:
            hole_faces = [Face(w) for w in shape_inner_wires]
            holes_centroid = Face.combined_center(hole_faces)
            # If the holes aren't centered on the cog the axis of symmetry must be
            # through the cog and hole centroid
            if abs(holes_centroid - cog) > TOLERANCE:
                cross_dirs = [(holes_centroid - cog).normalized()]
            else:
                # There may be an axis of symmetry through the center of the holes
                cross_dirs = [(f.center() - cog).normalized() for f in hole_faces]
        else:
            curved_edges = (
                self.outer_wire().edges().filter_by(GeomType.LINE, reverse=True)
            )
            shape_edges = self.outer_wire().edges()
            if curved_edges:
                obb = OrientedBoundBox(self)
                corners = obb.corners
                obb_edges = ShapeList(
                    [Edge.make_line(corners[i], corners[(i + 1) % 4]) for i in range(4)]
                )
                mid_points = [
                    e @ p for e in shape_edges + obb_edges for p in [0.0, 0.5, 1.0]
                ]
            else:
                mid_points = [e @ p for e in shape_edges for p in [0.0, 0.5, 1.0]]
            cross_dirs = [(mid_point - cog).normalized() for mid_point in mid_points]

        symmetry_dirs: set[Vector] = set()
        for cross_dir in cross_dirs:
            # Split the face by the potential axis and flip the top
            split_plane = Plane(
                origin=cog,
                x_dir=cross_dir,
                z_dir=cross_dir.cross(normal),
            )
            # Split by plane
            top, bottom = self.split(split_plane, keep=Keep.BOTH)

            if type(top) != type(bottom):  # exit early if not same
                continue

            if not top or not bottom:  # nothing on one side of the plane
                continue

            top_list = ShapeList(top if isinstance(top, list) else [top])
            bottom_list = ShapeList(bottom if isinstance(bottom, list) else [bottom])

            if len(top_list) != len(bottom_list):  # exit early unequal length
                continue

            bottom_list = bottom_list.sort_by(Axis(cog, cross_dir))
            top_flipped_list = ShapeList(
                f.mirror(split_plane) for f in top_list
            ).sort_by(Axis(cog, cross_dir))

            bottom_area = sum(f.area for f in bottom_list)
            for flipped_face, bottom_face in zip(top_flipped_list, bottom_list):
                intersection = flipped_face.intersect(bottom_face)
                if not intersection:
                    intersect_area = -1.0
                    break
                intersect_area = sum(f.area for f in intersection.faces())

            if intersect_area == -1.0:
                continue

            # Are the top/bottom the same?
            if abs(intersect_area - bottom_area) < TOLERANCE:
                if not symmetry_dirs:
                    symmetry_dirs.add(cross_dir)
                else:
                    opposite = any(
                        d.dot(cross_dir) < -1 + TOLERANCE for d in symmetry_dirs
                    )
                    if not opposite:
                        symmetry_dirs.add(cross_dir)

        symmetry_axes = [Axis(cog, d) for d in symmetry_dirs]
        return symmetry_axes

    @property
    def center_location(self) -> Location:
        """Location at the middle of the face's surface parameters, z along
        the normal there.

        On a flat face that is not symmetrical this is not :meth:`center`,
        and it can lie off the face: in the notch of an L shape, for one."""
        self._needs_geometry("center")
        origin = self.position_at(0.5, 0.5)
        return Plane(origin, z_dir=self.normal_at(origin)).location

    @property
    def geometry(self) -> None | str:
        """geometry of planar face"""
        if self.is_empty:
            return None
        result = None
        if self.is_planar:
            flat_face: Face = Plane(self).to_local_coords(self)
            flat_face_edges = flat_face.edges()
            if all(e.geom_type == GeomType.LINE for e in flat_face_edges):
                flat_face_vertices = flat_face.vertices()
                result = "POLYGON"
                if len(flat_face_edges) == 4:
                    edge_pairs: list[list[Edge]] = []
                    for vertex in flat_face_vertices:
                        edge_pairs.append(
                            [e for e in flat_face_edges if vertex in e.vertices()]
                        )
                        edge_pair_directions = [
                            [edge.tangent_at(0) for edge in pair] for pair in edge_pairs
                        ]
                    if all(
                        edge_directions[0].get_angle(edge_directions[1]) == 90
                        for edge_directions in edge_pair_directions
                    ):
                        result = "RECTANGLE"
                        if len(flat_face_edges.group_by(Edge.length)) == 1:
                            result = "SQUARE"

        return result

    @property
    def convexity(self) -> Convexity:
        """How the material behind this face sits against it.

        Read from the surface's principal curvatures against the outward
        normal, sampled over the face: ``CONVEX`` where the surface curves
        away from the material, as on a boss or the outside of a sphere;
        ``CONCAVE`` where it curves into it, as in a hole or a cavity;
        ``SMOOTH`` where it does not curve, as on a plane; and ``SADDLE`` where
        the two principal curvatures disagree, as on the inner side of a torus,
        or where different parts of the face curve different ways.

        Which side is material comes from the face's orientation, so a face
        taken from a solid reports against that solid. See
        :class:`~build_enums.Convexity`.

        Raises:
            ValueError: the surface is degenerate everywhere it was sampled
        """
        if self.is_empty:
            raise ValueError("an empty face has no convexity")
        surface = BRepAdaptor_Surface(self.wrapped)
        outward = BRepGProp_Face(self.wrapped)
        u_min, u_max, v_min, v_max = BRepTools.UVBounds_s(self.wrapped)
        fractions = (0.15, 0.5, 0.85)
        kinds: set[Convexity] = set()
        for u_frac in fractions:
            for v_frac in fractions:
                u_val = u_min + (u_max - u_min) * u_frac
                v_val = v_min + (v_max - v_min) * v_frac
                props = BRepLProp_SLProps(surface, u_val, v_val, 2, TOLERANCE)
                if not props.IsCurvatureDefined():
                    continue
                point, normal = gp_Pnt(), gp_Vec()
                outward.Normal(u_val, v_val, point, normal)
                if normal.Magnitude() < 1e-12:
                    continue
                # curvatures signed toward the outward normal: negative bends away
                sign = 1.0 if props.Normal().Dot(gp_Dir(normal)) > 0 else -1.0
                low = sign * props.MinCurvature()
                high = sign * props.MaxCurvature()
                low, high = min(low, high), max(low, high)
                bends_away = low < -TOLERANCE
                bends_into = high > TOLERANCE
                if bends_away and bends_into:
                    return Convexity.SADDLE
                if bends_away:
                    kinds.add(Convexity.CONVEX)
                elif bends_into:
                    kinds.add(Convexity.CONCAVE)
                else:
                    kinds.add(Convexity.SMOOTH)
        if not kinds:
            raise ValueError("the surface is degenerate everywhere it was sampled")
        curving = kinds - {Convexity.SMOOTH}
        if not curving:
            return Convexity.SMOOTH
        if len(curving) == 1:
            return curving.pop()
        return Convexity.SADDLE

    @property
    def is_circular_convex(self) -> bool:
        """Does this face curve away from the material behind it?

        Equivalent to ``face.convexity == Convexity.CONVEX``, as on a boss or
        an outside fillet. See :attr:`convexity`.
        """
        return self.convexity == Convexity.CONVEX

    @property
    def is_circular_concave(self) -> bool:
        """Does this face curve into the material behind it?

        Equivalent to ``face.convexity == Convexity.CONCAVE``, as in a hole or
        an inside fillet. See :attr:`convexity`.
        """
        return self.convexity == Convexity.CONCAVE

    @property
    def is_planar(self) -> Plane | None:
        """Is the face planar even though its geom_type may not be PLANE - if so return Plane"""
        if self.is_empty:
            return None
        surface = BRep_Tool.Surface_s(self.wrapped)
        planar_searcher = GeomLib_IsPlanarSurface(surface, TOLERANCE)
        if not planar_searcher.IsPlanar():
            return None
        pln = planar_searcher.Plan()
        if not pln.Position().Direct():  # A left-handed plane was returned
            pln = gp_Pln(gp_Ax3(pln.Position().Ax2()))
        return Plane(pln)

    @property
    def length(self) -> None | float:
        """length of a planar or cylindrical face

        Measured on the surface itself: across a planar face, and along the
        axis of a cylindrical one, which is the length of a sheet metal bend.
        Taken from the face's own parameters rather than from a bounding box,
        so it does not depend on how the face is oriented in space.
        """
        if self.is_empty:
            return None
        if self.is_planar:
            # Reposition on Plane.XY
            flat_face = Plane(self).to_local_coords(self)
            face_vertices = flat_face.vertices().sort_by(Axis.X)
            return face_vertices[-1].X - face_vertices[0].X
        if self.geom_type == GeomType.CYLINDER:
            # the parametric domain's own bounds are padded where the trim is
            # curved, so the boundary is measured rather than the surface
            return self.uv_face.bounding_box().size.Y
        return None

    @property
    def radii(self) -> None | tuple[float, float]:
        """Return the major and minor radii of a torus otherwise None"""
        if self.geom_type == GeomType.TORUS:
            return (
                self.geom_adaptor().MajorRadius(),  # type: ignore[attr-defined]
                self.geom_adaptor().MinorRadius(),  # type: ignore[attr-defined]
            )

        return None

    @property
    def radius(self) -> None | float:
        """Return the radius of a cylinder or sphere, otherwise None

        Read through the same adaptor as ``geom_type``, so a cylinder or
        sphere that arrived as a trimmed surface has its radius all the same.
        """
        if self.is_empty:
            return None
        adaptor = BRepAdaptor_Surface(self.wrapped)
        if self.geom_type == GeomType.CYLINDER:
            return adaptor.Cylinder().Radius()
        if self.geom_type == GeomType.SPHERE:
            return adaptor.Sphere().Radius()
        return None

    @property
    def seams(self: Face) -> ShapeList[Edge]:
        """Return the seams contained within this Face"""
        sae = ShapeAnalysis_Edge()
        return self.edges().filter_by(lambda e: sae.IsSeam(e.wrapped, self.wrapped))

    @property
    def semi_angle(self) -> None | float:
        """Return the semi angle of a cone, otherwise None

        Read through the same adaptor as ``geom_type``, so a cone that
        arrived as a trimmed surface has its semi angle all the same.
        """
        if self.geom_type == GeomType.CONE:
            return degrees(BRepAdaptor_Surface(self.wrapped).Cone().SemiAngle())
        return None

    def _uv_edge(self, native_edge: TopoDS_Edge) -> Edge:
        """Create a planar edge from a non-planar native edge"""
        return Edge(_uv_topods_edge(self.wrapped, native_edge))

    @property
    def uv_face_with_map(self) -> tuple[Face, dict[int, tuple[Edge, Edge]]]:
        """Create a UV face and retain its source-edge correspondence.

        A face constructed from UV boundary edges does not necessarily contain
        the same topological edges passed to its wire and face builders. Those
        builders may replace edges while connecting and fixing the resulting
        topology. Consumers such as surface-development algorithms therefore
        cannot reliably associate the completed UV face with ``self`` by
        retaining only the initially generated UV edges.

        The returned mapping records that provenance after construction. Its
        keys are hashes of the source ``TopoDS_Edge`` objects. Each value is a
        ``(source_edge, uv_edge)`` tuple, where ``source_edge`` is the oriented
        occurrence in this face and ``uv_edge`` is the corresponding oriented
        edge actually contained in the returned UV face. Outer and inner wire
        edges are both included.

        The UV face is a representation of the surface parameter domain, not
        necessarily an isometric development. For example, a cylinder's U
        coordinate is angular and must be scaled by the appropriate radius to
        produce physical arc length.

        Returns:
            A tuple containing the planar UV ``Face`` and its source-to-UV edge
            mapping.

        Raises:
            ValueError: If an initially generated UV edge cannot be associated
                uniquely with an edge in the completed UV face.
        """
        self._needs_geometry("surface")

        uv_face, edge_map = _uv_topods_face_with_map(self.wrapped)
        return Face(uv_face), {
            source_key: (Edge(source_edge), Edge(uv_edge))
            for source_key, (source_edge, uv_edge) in edge_map.items()
        }

    @property
    def uv_face(self) -> Face:
        """Create a planar face from a face's parametric-space boundary.

        Each boundary edge's pcurve on ``self`` is converted to a normal
        build123d ``Edge`` on the XY plane, where X is the surface U parameter and Y
        is the surface V parameter. The original outer/inner wire structure is kept
        so the result can be displayed with normal build123d/ocp-vscode tooling.

        Returns:
            A planar ``Face`` in UV parameter space.
        """
        self._needs_geometry("surface")
        return self.uv_face_with_map[0]

    @property
    def volume(self) -> float:
        """volume - the volume of this Face, which is always zero"""
        return 0.0

    def mass(self, mass_unit: Unit = Unit.G, length_unit: Unit = Unit.MM) -> float:
        """mass - the mass of this Face, which is always zero"""
        del mass_unit, length_unit  # a 2D shape has no mass to express in them
        return 0.0

    @property
    def width(self) -> None | float:
        """width of a planar or cylindrical face

        The companion of :meth:`length`, measured the same way: across a
        planar face, and around a cylindrical one, where it is the arc the
        face wraps through - the width of the strip it would flatten into.
        Length times width is the area for both.
        """
        if self.is_empty:
            return None
        if self.is_planar:
            # Reposition on Plane.XY
            flat_face = Plane(self).to_local_coords(self)
            face_vertices = flat_face.vertices().sort_by(Axis.Y)
            return face_vertices[-1].Y - face_vertices[0].Y
        if self.geom_type == GeomType.CYLINDER and self.radius is not None:
            return self.uv_face.bounding_box().size.X * self.radius
        return None

    # ---- Class Methods ----

    @classmethod
    def extrude(cls, obj: Edge, direction: VectorLike) -> Face:
        """extrude

        Extrude an Edge into a Face.

        Args:
            direction (VectorLike): direction and magnitude of extrusion

        Raises:
            ValueError: Unsupported class
            RuntimeError: Generated invalid result

        Returns:
            Face: extruded shape
        """
        if not obj:
            raise ValueError("Can't extrude empty object")
        return Face(TopoDS.Face(_extrude_topods_shape(obj.wrapped, direction)))

    @classmethod
    def make_bezier_surface(
        cls,
        points: list[list[VectorLike]],
        weights: list[list[float]] | None = None,
    ) -> Face:
        """make_bezier_surface

        Construct a Bézier surface from the provided 2d array of points.

        Args:
            points (list[list[VectorLike]]): a 2D list of control points
            weights (list[list[float]], optional): control point weights. Defaults to None.

        Raises:
            ValueError: Too few control points
            ValueError: Too many control points
            ValueError: A weight is required for each control point

        Returns:
            Face: a potentially non-planar face
        """
        if len(points) < 2 or len(points[0]) < 2:
            raise ValueError(
                "At least two control points must be provided (start, end)"
            )
        if len(points) > 25 or len(points[0]) > 25:
            raise ValueError("The maximum number of control points is 25")
        if weights and (
            len(points) != len(weights) or len(points[0]) != len(weights[0])
        ):
            raise ValueError("A weight must be provided for each control point")

        points_ = NCollection_HArray2[gp_Pnt](1, len(points), 1, len(points[0]))
        for i, row_points in enumerate(points):
            for j, point in enumerate(row_points):
                points_.SetValue(i + 1, j + 1, Vector(point).to_pnt())

        if weights:
            weights_ = NCollection_HArray2[float](1, len(weights), 1, len(weights[0]))
            for i, row_weights in enumerate(weights):
                for j, weight in enumerate(row_weights):
                    weights_.SetValue(i + 1, j + 1, float(weight))
            bezier = Geom_BezierSurface(points_, weights_)
        else:
            bezier = Geom_BezierSurface(points_)

        return cls(BRepBuilderAPI_MakeFace(bezier, Precision.Confusion_s()).Face())

    @classmethod
    def make_gordon_surface(
        cls,
        profiles: Iterable[VectorLike | Edge],
        guides: Iterable[VectorLike | Edge],
        tolerance: float = 3e-4,
    ) -> Face:
        """
        Constructs a Gordon surface from a network of profile and guide curves.

        Requirements:
        1. Profiles and guides may be defined as points or curves.
        2. Only the first or last profile or guide may be a point.
        3. At least one profile and one guide must be a non-point curve.
        4. Each profile must intersect with every guide.
        5. Both ends of every profile must lie on a guide.
        6. Both ends of every guide must lie on a profile.

        Args:
            profiles (Iterable[VectorLike | Edge]): Profiles defined as points or edges.
            guides (Iterable[VectorLike | Edge]): Guides defined as points or edges.
            tolerance (float, optional): Tolerance used for surface construction and
                intersection calculations.

        Raises:
            ValueError: input Edge cannot be empty.

        Returns:
            Face: the interpolated Gordon surface
        """

        def create_zero_length_bspline_curve(
            point: gp_Pnt, degree: int = 1
        ) -> Geom_BSplineCurve:
            control_points = NCollection_Array1[gp_Pnt](1, 2)
            control_points.SetValue(1, point)
            control_points.SetValue(2, point)

            knots = NCollection_Array1[float](1, 2)
            knots.SetValue(1, 0.0)
            knots.SetValue(2, 1.0)

            multiplicities = NCollection_Array1[int](1, 2)
            multiplicities.SetValue(1, degree + 1)
            multiplicities.SetValue(2, degree + 1)

            curve = Geom_BSplineCurve(control_points, knots, multiplicities, degree)
            return curve

        def to_geom_curve(shape: VectorLike | Edge):
            if isinstance(shape, (Vector, tuple, Sequence)):
                _shape = Vector(shape)
                single_point_curve = create_zero_length_bspline_curve(
                    gp_Pnt(_shape.wrapped.XYZ())
                )
                return single_point_curve

            if not shape:
                raise ValueError("input Edge cannot be empty")

            adaptor = BRepAdaptor_Curve(shape.wrapped)
            curve = BRep_Tool.Curve_s(shape.wrapped)[0]
            if not (
                (adaptor.IsPeriodic() and adaptor.IsClosed())
                or adaptor.GetType() == GeomAbs_CurveType.GeomAbs_BSplineCurve
                or adaptor.GetType() == GeomAbs_CurveType.GeomAbs_BezierCurve
            ):
                curve = Geom_TrimmedCurve(
                    curve, adaptor.FirstParameter(), adaptor.LastParameter()
                )
            return curve

        ocp_profiles = [to_geom_curve(shape) for shape in profiles]
        ocp_guides = [to_geom_curve(shape) for shape in guides]

        gordon_bspline_surface = interpolate_curve_network(
            ocp_profiles, ocp_guides, tolerance=tolerance
        )

        return cls(
            BRepBuilderAPI_MakeFace(
                gordon_bspline_surface, Precision.Confusion_s()
            ).Face()
        )

    @classmethod
    def make_rect(cls, width: float, height: float, plane: Plane = Plane.XY) -> Face:
        """make_rect

        Make a Rectangle centered on center with the given normal

        Args:
            width (float, optional): width (local x).
            height (float, optional): height (local y).
            plane (Plane, optional): base plane. Defaults to Plane.XY.

        Returns:
            Face: The centered rectangle
        """
        pln_shape = BRepBuilderAPI_MakeFace(
            plane.wrapped, -width * 0.5, width * 0.5, -height * 0.5, height * 0.5
        ).Face()

        return cls(pln_shape)

    @staticmethod
    def _surface_exterior_edges(exterior: Wire | Iterable[Edge]) -> ShapeList[Edge]:
        """Normalize and validate the exterior boundary for make_surface."""
        normalized_exterior = (
            exterior
            if isinstance(exterior, Wire)
            else list(exterior) if isinstance(exterior, Iterable) else exterior
        )
        if isinstance(normalized_exterior, Wire):
            outside_edges = normalized_exterior.edges()
        elif isinstance(normalized_exterior, Iterable) and all(
            isinstance(o, Edge) for o in normalized_exterior
        ):
            outside_edges = ShapeList(normalized_exterior)
        else:
            raise ValueError("exterior must be a Wire or list of Edges")

        if any(not edge for edge in outside_edges):
            raise ValueError("exterior contains empty edges")

        return outside_edges

    @classmethod
    def _build_surface_face(
        cls,
        surface: BRepOffsetAPI_MakeFilling,
        error_message: str,
        failure_exceptions,
    ) -> Face:
        """Build a filling surface and convert it into a Face."""
        try:
            surface.Build()
            return cls(surface.Shape())  # type: ignore[call-overload]
        except failure_exceptions as err:
            raise RuntimeError(error_message) from err

    @classmethod
    def _add_surface_holes(
        cls, surface_face: Face, interior_wires: Iterable[Wire]
    ) -> Face:
        """Add interior wires as holes to a surface face."""
        makeface_object = BRepBuilderAPI_MakeFace(surface_face.wrapped)
        for wire in interior_wires:
            if not wire:
                raise ValueError("interior_wires contain an empty wire")
            makeface_object.Add(wire.wrapped)
        try:
            return cls(makeface_object.Face())
        except StdFail_NotDone as err:
            raise RuntimeError(
                "Error adding interior hole in non-planar face with provided interior_wires"
            ) from err

    @classmethod
    def make_surface(
        cls,
        exterior: Wire | Iterable[Edge],
        surface_points: Iterable[VectorLike] | None = None,
        interior_wires: Iterable[Wire] | None = None,
    ) -> Face:
        """Create Non-Planar Face

        Create a potentially non-planar face bounded by exterior (wire or edges),
        optionally refined by surface_points with optional holes defined by
        interior_wires.

        Args:
            exterior (Union[Wire, list[Edge]]): Perimeter of face
            surface_points (list[VectorLike], optional): Points on the surface that
                refine the shape. Defaults to None.
            interior_wires (list[Wire], optional): Hole(s) in the face. Defaults to None.

        Raises:
            RuntimeError: Internal error building face
            RuntimeError: Error building non-planar face with provided surface_points
            RuntimeError: Error adding interior hole
            RuntimeError: Generated face is invalid

        Returns:
            Face: Potentially non-planar face
        """
        if surface_points:
            surface_point_vectors = [Vector(p) for p in surface_points]
        else:
            surface_point_vectors = None

        # First, create the non-planar surface
        surface = BRepOffsetAPI_MakeFilling(
            # order of energy criterion to minimize for computing the deformation of the surface
            Degree=3,
            # average number of points for discretisation of the edges
            NbPtsOnCur=15,
            NbIter=2,
            Anisotropie=False,
            # the maximum distance allowed between the support surface and the constraints
            Tol2d=0.00001,
            # the maximum distance allowed between the support surface and the constraints
            Tol3d=0.0001,
            # the maximum angle allowed between the normal of the surface and the constraints
            TolAng=0.01,
            # the maximum difference of curvature allowed between the surface and the constraint
            TolCurv=0.1,
            # the highest degree which the polynomial defining the filling surface can have
            MaxDeg=8,
            # the greatest number of segments which the filling surface can have
            MaxSegments=9,
        )

        for edge in cls._surface_exterior_edges(exterior):
            surface.Add(edge.wrapped, GeomAbs_C0)

        surface_face = cls._build_surface_face(
            surface,
            "Error building non-planar face with provided exterior",
            (
                Standard_Failure,
                StdFail_NotDone,
                Standard_NoSuchObject,
                Standard_ConstructionError,
            ),
        )
        if surface_point_vectors:
            for point in surface_point_vectors:
                surface.Add(gp_Pnt(*point))
            surface_face = cls._build_surface_face(
                surface,
                "Error building non-planar face with provided surface_points",
                (
                    Standard_Failure,
                    StdFail_NotDone,
                    Standard_NoSuchObject,
                    Standard_ConstructionError,
                ),
            )

        # Next, add wires that define interior holes - note these wires must be entirely interior
        if interior_wires:
            surface_face = cls._add_surface_holes(surface_face, interior_wires)

        surface_face = surface_face.fix()
        if not surface_face.is_valid:
            raise RuntimeError("non planar face is invalid")

        return surface_face

    @classmethod
    def make_surface_from_array_of_points(
        cls,
        points: list[list[VectorLike]],
        tol: float = 1e-2,
        smoothing: tuple[float, float, float] | None = None,
        min_deg: int = 1,
        max_deg: int = 3,
    ) -> Face:
        """make_surface_from_array_of_points

        Approximate a spline surface through the provided 2d array of points.
        The first dimension correspond to points on the vertical direction in the parameter
        space of the face. The second dimension correspond to points on the horizontal
        direction in the parameter space of the face. The 2 dimensions are U,V dimensions
        of the parameter space of the face.

        Args:
            points (list[list[VectorLike]]): a 2D list of points, first dimension is V
                parameters second is U parameters.
            tol (float, optional): tolerance of the algorithm. Defaults to 1e-2.
            smoothing (Tuple[float, float, float], optional): optional tuple of
                3 weights use for variational smoothing. Defaults to None.
            min_deg (int, optional): minimum spline degree. Enforced only when
                smoothing is None. Defaults to 1.
            max_deg (int, optional): maximum spline degree. Defaults to 3. Raised
                to 6 when smoothing is used, the lowest degree that can meet the
                C2 continuity the smoothing algorithm requires.

        Raises:
            ValueError: B-spline approximation failed

        Returns:
            Face: a potentially non-planar face defined by points
        """
        points_ = NCollection_HArray2[gp_Pnt](1, len(points), 1, len(points[0]))

        for i, point_row in enumerate(points):
            for j, point in enumerate(point_row):
                points_.SetValue(i + 1, j + 1, Vector(point).to_pnt())

        if smoothing:
            # The smoothing overload asks OCCT for C2 continuity; its Jacobi
            # basis needs a work degree of at least 2 * (2 + 1) = 6 for that
            # (PLib_JacobiPolynomial rejects anything smaller since OCCT 8)
            spline_builder = GeomAPI_PointsToBSplineSurface(
                points_, *smoothing, DegMax=max(max_deg, 6), Tol3D=tol
            )
        else:
            spline_builder = GeomAPI_PointsToBSplineSurface(
                points_, DegMin=min_deg, DegMax=max_deg, Tol3D=tol
            )

        if not spline_builder.IsDone():
            raise ValueError("B-spline approximation failed")

        spline_geom = spline_builder.Surface()

        return cls(BRepBuilderAPI_MakeFace(spline_geom, Precision.Confusion_s()).Face())

    @overload
    @classmethod
    def make_surface_from_curves(
        cls, edge1: Edge, edge2: Edge
    ) -> Face:  # pragma: no cover
        ...

    @overload
    @classmethod
    def make_surface_from_curves(
        cls, wire1: Wire, wire2: Wire
    ) -> Face:  # pragma: no cover
        ...

    @classmethod
    def make_surface_from_curves(cls, *args, **kwargs) -> Face:
        """make_surface_from_curves

        Create a ruled surface out of two edges or two wires. If wires are used then
        these must have the same number of edges.

        Args:
            curve1 (Union[Edge,Wire]): side of surface
            curve2 (Union[Edge,Wire]): opposite side of surface

        Returns:
            Face: potentially non planar surface
        """
        curve1, curve2 = None, None
        if args:
            if len(args) != 2 or type(args[0]) is not type(args[1]):
                raise TypeError(
                    "Both curves must be of the same type (both Edge or both Wire)."
                )
            curve1, curve2 = args

        curve1 = kwargs.pop("edge1", curve1)
        curve2 = kwargs.pop("edge2", curve2)
        curve1 = kwargs.pop("wire1", curve1)
        curve2 = kwargs.pop("wire2", curve2)

        # Handle unexpected kwargs
        if kwargs:
            raise ValueError(f"Unexpected argument(s): {', '.join(kwargs.keys())}")

        if not isinstance(curve1, (Edge, Wire)) or not isinstance(curve2, (Edge, Wire)):
            raise TypeError(
                "Both curves must be of the same type (both Edge or both Wire)."
            )

        if isinstance(curve1, Wire):
            return_value = cls.cast(BRepFill.Shell_s(curve1.wrapped, curve2.wrapped))
        else:
            return_value = cls.cast(BRepFill.Face_s(curve1.wrapped, curve2.wrapped))
        return return_value

    @classmethod
    def make_surface_patch(
        cls,
        edge_face_constraints: (
            Iterable[tuple[Edge, Face, ContinuityLevel]] | None
        ) = None,
        edge_constraints: Iterable[Edge] | None = None,
        point_constraints: Iterable[VectorLike] | None = None,
        interior_edges: Iterable[Edge] | None = None,
    ) -> Face:
        """make_surface_patch

        Create a potentially non-planar face patch bounded by exterior edges which can
        be optionally refined using support faces to ensure e.g. tangent surface
        continuity. Also can optionally refine the surface using interior edges or
        surface points.

        Edges in edge_face_constraints and edge_constraints are added as perimeter
        edges; edges inside the face go in interior_edges.

        Args:
            edge_face_constraints (list[tuple[Edge, Face, ContinuityLevel]], optional):
                Edges defining perimeter of face with adjacent support faces subject to
                ContinuityLevel. Defaults to None.
            edge_constraints (list[Edge], optional): Edges defining perimeter of face
                without adjacent support faces. Defaults to None.
            point_constraints (list[VectorLike], optional): Points on the surface that
                refine the shape. Defaults to None.
            interior_edges (list[Edge], optional): Edges inside the face that the
                surface passes through. Defaults to None.

        Raises:
            RuntimeError: Error building non-planar face with provided constraints
            RuntimeError: Generated face is invalid

        Returns:
            Face: Potentially non-planar face
        """
        continuity_dict = {
            ContinuityLevel.C0: GeomAbs_C0,
            ContinuityLevel.C1: GeomAbs_G1,
            ContinuityLevel.C2: GeomAbs_G2,
        }
        patch = BRepOffsetAPI_MakeFilling()

        if edge_face_constraints:
            for constraint in edge_face_constraints:
                patch.Add(
                    constraint[0].wrapped,
                    constraint[1].wrapped,
                    continuity_dict[constraint[2]],
                )
        if edge_constraints:
            for edge in edge_constraints:
                patch.Add(edge.wrapped, continuity_dict[ContinuityLevel.C0])

        if interior_edges:
            for edge in interior_edges:
                # IsBound=False: shapes the surface without joining the boundary
                patch.Add(edge.wrapped, continuity_dict[ContinuityLevel.C0], False)

        if point_constraints:
            for point in point_constraints:
                patch.Add(gp_Pnt(*point))

        try:
            patch.Build()
            result = cls(TopoDS.Face(patch.Shape()))
        except (
            Standard_Failure,
            StdFail_NotDone,
            Standard_NoSuchObject,
            Standard_ConstructionError,
        ) as err:
            raise RuntimeError(
                "Error building non-planar face with provided constraints"
            ) from err

        result = result.fix()
        if not result.is_valid or not result:
            raise RuntimeError("Non planar face is invalid")

        return result

    @classmethod
    def revolve(
        cls,
        profile: Edge,
        angle: float,
        axis: Axis,
    ) -> Face:
        """sweep

        Revolve an Edge around an axis.

        Args:
            profile (Edge): the object to sweep
            angle (float): the angle to revolve through
            axis (Axis): rotation Axis

        Returns:
            Face: resulting face
        """
        revol_builder = BRepPrimAPI_MakeRevol(
            profile.wrapped,
            axis.wrapped,
            angle * DEG2RAD,
            True,
        )

        return cls(revol_builder.Shape())  # type: ignore[call-overload]

    @classmethod
    def sew_faces(cls, faces: Iterable[Face]) -> list[ShapeList[Face]]:
        """sew faces

        Group contiguous faces and return them in a list of ShapeList

        Args:
            faces (Iterable[Face]): Faces to sew together

        Raises:
            RuntimeError: OCCT SewedShape generated unexpected output

        Returns:
            list[ShapeList[Face]]: grouped contiguous faces
        """
        # Sew the faces
        sewed_shape = _sew_topods_faces([f.wrapped for f in faces])
        top_level_shapes = get_top_level_topods_shapes(sewed_shape)
        sewn_faces: list[ShapeList] = []

        # For each of the top level shapes create a ShapeList of Face
        for top_level_shape in top_level_shapes:
            if isinstance(top_level_shape, TopoDS_Face):
                sewn_faces.append(ShapeList([Face(top_level_shape)]))
            elif isinstance(top_level_shape, TopoDS_Shell):
                sewn_faces.append(Shell(top_level_shape).faces())
            elif isinstance(top_level_shape, TopoDS_Solid):
                sewn_faces.append(
                    ShapeList(
                        Face(f)  # type: ignore[call-overload]
                        for f in _topods_entities(top_level_shape, "Face")
                    )
                )
            else:
                raise RuntimeError(
                    f"SewedShape returned a {type(top_level_shape)} which was unexpected"
                )

        return sewn_faces

    @classmethod
    def sweep(
        cls,
        profile: Curve | Edge | Wire,
        path: Curve | Edge | Wire,
        *,
        transition: Transition = Transition.TRANSFORMED,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
    ) -> Face:
        """sweep

        Sweep a 1D profile along a 1D path. Both the profile and path must be composed
        of only 1 Edge.

        Args:
            profile (Union[Curve,Edge,Wire]): the object to sweep
            path (Union[Curve,Edge,Wire]): the path to follow when sweeping
            transition (Transition, optional): handling of profile orientation at C1 path
                discontinuities. Defaults to Transition.TRANSFORMED.
            frame (SweepFrame, optional): how the profile is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): carry the profile without turning
                it, as SweepFrame.FIXED does. Defaults to None.
            binormal (VectorLike, optional): a direction the profile stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the profile keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the profile turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.

        Raises:
            ValueError: Only 1 Edge allowed in profile & path

        Returns:
            Face: resulting face, may be non-planar
        """
        # Note: BRepOffsetAPI_MakePipe is an option here
        # pipe_sweep = BRepOffsetAPI_MakePipe(path.wrapped, profile.wrapped)
        # pipe_sweep.Build()
        # return Face(pipe_sweep.Shape())

        if len(profile.edges()) != 1 or len(path.edges()) != 1:
            raise ValueError("Use Shell.sweep for multi Edge objects")
        profile_edge = profile.edge()
        path_edge = path.edge()
        assert profile_edge is not None
        assert path_edge is not None
        profile = Wire([profile_edge])
        path = Wire([path_edge])
        builder = BRepOffsetAPI_MakePipeShell(path.wrapped)
        # The profile is swept as placed: the kernel can only turn a profile
        # onto the path when it lies in one plane, which a line does not
        _set_sweep_mode(builder, path, frame, normal, binormal, support, guide)
        builder.Add(profile.wrapped, False, False)
        builder.SetTransitionMode(Shape._transModeDict[transition])
        builder.SetTolerance(tolerance, tolerance, 1e-2)
        builder.Build()
        result = Face(builder.Shape())  # type: ignore[call-overload]
        if SkipClean.clean:
            result = result.clean()

        return result

    @classmethod
    def sweep_multi(
        cls,
        profiles: Iterable[Curve | Edge | Wire],
        path: Curve | Edge | Wire,
        *,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
    ) -> Face:
        """Multi section sweep

        Sweep through a sequence of 1D profiles following a path. The profiles
        and the path must each be composed of only 1 Edge.

        Args:
            profiles (Iterable[Union[Curve, Edge, Wire]]): the objects to sweep through
            path (Union[Curve, Edge, Wire]): the path to follow when sweeping
            frame (SweepFrame, optional): how the profile is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): carry the profile without turning
                it, as SweepFrame.FIXED does. Defaults to None.
            binormal (VectorLike, optional): a direction the profile stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the profile keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the profile turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.

        Raises:
            ValueError: Only 1 Edge allowed in profiles & path

        Returns:
            Face: resulting face, may be non-planar
        """
        profiles = list(profiles)
        if any(len(curve.edges()) != 1 for curve in [*profiles, path]):
            raise ValueError("Use Shell.sweep_multi for multi Edge objects")
        return Shell.sweep_multi(
            profiles,
            path,
            frame=frame,
            normal=normal,
            binormal=binormal,
            support=support,
            guide=guide,
            tolerance=tolerance,
        ).face()

    # ---- Instance Methods ----

    def center(self, center_of: CenterOf = CenterOf.GEOMETRY) -> Vector:
        """Center of Face

        Return the center based on center_of

        Args:
            center_of (CenterOf, optional): centering option. Defaults to CenterOf.GEOMETRY.

        Returns:
            Vector: center
        """
        self._needs_geometry("center")
        center_point: Vector | gp_Pnt
        if (center_of == CenterOf.MASS) or (
            center_of == CenterOf.GEOMETRY and self.is_planar
        ):
            center_point = _topods_face_center(self.wrapped)

        elif center_of == CenterOf.BOUNDING_BOX:
            center_point = self.bounding_box().center()

        elif center_of == CenterOf.GEOMETRY:
            center_point = _topods_face_position(self.wrapped, 0.5, 0.5)

        return Vector(center_point)

    def chamfer_2d(
        self,
        distance: float,
        distance2: float,
        vertices: Iterable[Vertex],
        edge: Edge | None = None,
    ) -> Face:
        """Apply 2D chamfer to a face

        Args:
            distance (float): chamfer length
            distance2 (float): chamfer length
            vertices (Iterable[Vertex]): vertices to chamfer
            edge (Edge): identifies the side where length is measured. The vertices must be
                part of the edge

        Raises:
            ValueError: Cannot chamfer at this location
            ValueError: One or more vertices are not part of edge

        Returns:
            Face: face with a chamfered corner(s)

        """
        # MakeFillet2d merges the wires of a face with holes, so chamfer each
        # wire separately and rebuild the face, as fillet_2d does
        vertices = [vertex for vertex in vertices if not vertex.is_empty]
        if not vertices:
            return self

        chamfered_wires: list[Wire] = []
        record = ShapeHistory()
        for wire in [self.outer_wire(), *self.inner_wires()]:
            vertices_in_wire = [
                vertex
                for vertex in vertices
                if any(
                    wire_vertex.wrapped.IsSame(vertex.wrapped)
                    for wire_vertex in wire.vertices()
                )
            ]
            if vertices_in_wire:
                chamfered = wire.chamfer_2d(distance, distance2, vertices_in_wire, edge)
                record.merge(chamfered._history)
                chamfered_wires.append(chamfered)
            else:
                chamfered_wires.append(wire)

        chamfered_face = self.__class__(chamfered_wires[0], chamfered_wires[1:])
        if self.normal_at() != chamfered_face.normal_at():
            # pylint: disable-next=invalid-unary-operand-type
            chamfered_face = -chamfered_face
        chamfered_face._made_by(
            record.add_modified(self.wrapped, chamfered_face.wrapped)
        )
        return chamfered_face

    def derivative_at(
        self, u: float, v: float, u_order: int, v_order: int, normalize: bool = True
    ) -> Vector:
        """derivative_at

        A partial derivative of this face's surface: ``u_order`` times in u and
        ``v_order`` times in v, so (1, 0) is S_u, (0, 1) is S_v and (1, 1) the
        mixed second derivative S_uv.

        ``normalize`` chooses the parameterization for both the position and
        the result. Normalized, u and v are fractions of the face's parameter
        range and the derivative is with respect to those fractions, so that
        ``position_at(u + du, v)`` is ``position_at(u, v) + du * S_u`` to first
        order. Otherwise both are in the kernel's own parameters, as returned
        by ``param_at_point(point, normalize=False)``.

        These are derivatives of the surface and ignore the face's
        orientation: on a reversed face S_u x S_v is opposite to
        :meth:`normal_at`.

        Args:
            u (float): the horizontal coordinate in the parameter space of the Face
            v (float): the vertical coordinate in the parameter space of the Face
            u_order (int): number of derivatives taken in u
            v_order (int): number of derivatives taken in v
            normalize (bool, optional): work in fractions of the face's
                parameter range instead of the kernel's own parameters.
                Defaults to True.

        Raises:
            ValueError: Can't find derivative on empty face
            ValueError: orders must not be negative and must not both be zero

        Returns:
            Vector: the derivative
        """
        if self.is_empty:
            raise ValueError("Can't find derivative on empty face")
        if u_order < 0 or v_order < 0 or u_order + v_order == 0:
            raise ValueError("orders must not be negative and must not both be zero")

        scale = 1.0
        if normalize:
            u_min, u_max, v_min, v_max = self._uv_bounds()
            u = u_min + u * (u_max - u_min)
            v = v_min + v * (v_max - v_min)
            scale = (u_max - u_min) ** u_order * (v_max - v_min) ** v_order
        return (
            Vector(BRepAdaptor_Surface(self.wrapped).DN(u, v, u_order, v_order)) * scale
        )

    def fillet_2d(self, radius: float, vertices: Iterable[Vertex]) -> Face:
        """Apply 2D fillet to a face

        Args:
          radius: float:
          vertices: Iterable[Vertex]:

        Returns:

        """
        vertices = [vertex for vertex in vertices if not vertex.is_empty]
        if not vertices:
            return self

        outer_wire = self.outer_wire()
        inner_wires = self.inner_wires()
        filleted_wires: list[Wire] = []
        record = ShapeHistory()

        for wire in [outer_wire, *inner_wires]:
            vertices_in_wire = [
                vertex
                for vertex in vertices
                if any(
                    wire_vertex.wrapped.IsSame(vertex.wrapped)
                    for wire_vertex in wire.vertices()
                )
            ]
            if vertices_in_wire:
                filleted = wire.fillet_2d(radius, vertices_in_wire)
                record.merge(filleted._history)
                filleted_wires.append(filleted)
            else:
                filleted_wires.append(wire)

        filleted_face = self.__class__(filleted_wires[0], filleted_wires[1:])
        if self.normal_at() != filleted_face.normal_at():
            filleted_face = -filleted_face  # pylint: disable=invalid-unary-operand-type
        filleted_face._made_by(record.add_modified(self.wrapped, filleted_face.wrapped))

        return filleted_face

    def geom_adaptor(self) -> Geom_Surface:
        """Return the Geom Surface for this Face"""
        self._needs_geometry("surface")
        return BRep_Tool.Surface_s(self.wrapped)

    def fold_lines(self) -> ShapeList[Edge]:
        """The straight edges this flat shares with a coplanar flat of its sheet.

        A fold line is where a sheet can be folded: an edge between two flats
        that still lie in one plane. Selected through this face, the lines carry
        it on their route, so ``bend(flat.fold_lines()[0], 90)`` folds the far
        side and leaves this flat where it is. The face has to have been taken
        from its sheet, as ``sheet.flats()`` does, so the neighbours are known.

        Raises:
            ValueError: the face was not selected from a shell

        Returns:
            ShapeList[Edge]: the fold lines of this flat
        """
        sheet = self._sheet_selected_from()
        return ShapeList(
            edge for edge in self.edges() if _fold_partner_of(edge, self, sheet)
        )

    def rims(self) -> ShapeList[Edge]:
        """The free edges of this flat: what ``flange`` and ``hem`` consume.

        The face has to have been taken from its sheet, as ``sheet.flats()``
        does, so that free means free of the whole sheet and not of the face.

        Raises:
            ValueError: the face was not selected from a shell

        Returns:
            ShapeList[Edge]: the rims of this flat
        """
        sheet = self._sheet_selected_from()
        return ShapeList(
            edge
            for edge in self.edges()
            if len(topo_explore_connected_faces(edge, sheet)) == 1
        )

    def _sheet_selected_from(self) -> Shape:
        """The shell this face was taken from, for questions about its neighbours.

        A sheet of one flat is still a sheet, so a Shell parent is accepted
        whatever its face count; any other parent has to hold more than this
        face, or it is only a wrapper around it and knows no neighbours.
        """
        parent = self.topo_parent
        if (
            parent is None
            or parent.is_empty
            or (len(parent.faces()) < 2 and not isinstance(parent, Shell))
        ):
            raise ValueError(
                "this face was not selected from a sheet, so its neighbours are "
                "unknown - take it from the sheet, as in sheet.flats()[0]"
            )
        return parent

    def inner_wires(self) -> ShapeList[Wire]:
        """Extract the inner or hole wires from this Face"""
        if self.is_empty:
            return ShapeList()
        outer = self.outer_wire()
        inners = [w for w in self.wires() if not w.is_same(outer)]
        for w in inners:
            w._extracted_from(self)  # pylint: disable=protected-access
        return ShapeList(inners)

    def is_coplanar(self, plane: Plane) -> bool:
        """Is this planar face coplanar with the provided plane"""
        u_val0, _u_val1, v_val0, _v_val1 = self._uv_bounds()
        gp_pnt = gp_Pnt()
        normal = gp_Vec()
        BRepGProp_Face(self.wrapped).Normal(u_val0, v_val0, gp_pnt, normal)

        return (
            plane.contains(Vector(gp_pnt))
            and 1 - abs(plane.z_dir.dot(Vector(normal))) < TOLERANCE
        )

    def interior_point(self) -> Vector:
        """interior_point

        A point on the face's material. The parametric centre when that lies
        on the face, which it does for most faces; otherwise a point found
        from the boundary, since the centre of a ring is in its hole and the
        centre of a crescent is off to its concave side. Unlike
        :meth:`center`, the result always lies on the face.

        Raises:
            RuntimeError: the face has no interior

        Returns:
            Vector: a point on the face
        """
        self._needs_geometry("interior point")
        if self.is_inside(0.5, 0.5):
            return self.position_at(0.5, 0.5)
        # In parameter space the face is a planar region. The point of it
        # nearest the centre is on its boundary, with the material beyond, so
        # the line from the centre through that point enters the face there
        # and leaves it again at the next crossing. Halfway between is inside.
        u_min, u_max, v_min, v_max = self._uv_bounds()
        region = self.uv_face
        centre = Vector((u_min + u_max) / 2, (v_min + v_max) / 2, 0)
        _, _, nearest = Vertex(centre).distance_to_with_closest_points(region)
        reach = Vector(u_max - u_min, v_max - v_min, 0).length
        probe = Edge.make_line(centre, centre + (nearest - centre).normalized() * reach)
        pieces = (probe & region).edges()
        if not pieces:
            raise RuntimeError("the face has no interior")
        first = min(pieces, key=lambda piece: piece.distance_to(nearest))
        inside = first.position_at(0.5)
        return self.position_at(
            (inside.X - u_min) / (u_max - u_min), (inside.Y - v_min) / (v_max - v_min)
        )

    @overload
    def is_inside(self, point: VectorLike, tolerance: float = 1.0e-6) -> bool:
        """Point inside Face

        Returns whether or not the point is inside a Face within the specified tolerance.
        Points on the edge of the Face are considered inside.

        Args:
            point (VectorLike): tuple or Vector representing 3D point to be tested
            tolerance (float): tolerance for inside determination. Defaults to 1.0e-6.

        Returns:
            bool: indicating whether or not point is within Face
        """

    @overload
    def is_inside(self, u: float, v: float, tolerance: float = 1.0e-6) -> bool:
        """(u, v) inside Face

        Returns whether or not the point at the normalized surface parameters
        is on the face's material. Points on the edge of the Face are considered
        inside.

        Args:
            u (float): the horizontal coordinate in the parameter space of the Face,
                between 0.0 and 1.0
            v (float): the vertical coordinate in the parameter space of the Face,
                between 0.0 and 1.0
            tolerance (float): tolerance for inside determination. Defaults to 1.0e-6.

        Returns:
            bool: indicating whether or not the parameters are within Face
        """

    def is_inside(self, *args, **kwargs) -> bool:
        """Point or (u, v) inside Face"""
        point: VectorLike | None = kwargs.get("point")
        u: float | None = kwargs.get("u")
        v: float | None = kwargs.get("v")
        tolerance: float = kwargs.get("tolerance", 1.0e-6)
        positional = list(args)
        if positional and isinstance(positional[0], (int, float)):
            u, v = positional[0], positional[1]
            positional = positional[2:]
        elif positional:
            point = positional.pop(0)
        if positional:
            tolerance = positional[0]
        if point is not None:
            return _topods_point_on_face(self.wrapped, point, tolerance)
        if u is None or v is None:
            raise ValueError("Either a point or both u and v must be provided")
        u_min, u_max, v_min, v_max = self._uv_bounds()
        classifier = BRepClass_FaceClassifier(
            self.wrapped,
            gp_Pnt2d(u_min + u * (u_max - u_min), v_min + v * (v_max - v_min)),
            tolerance,
        )
        return classifier.State() in (TopAbs_State.TopAbs_IN, TopAbs_State.TopAbs_ON)

    @overload
    def location_at(
        self,
        surface_point: VectorLike | None = None,
        *,
        x_dir: VectorLike | None = None,
    ) -> Location: ...

    @overload
    def location_at(
        self, u: float, v: float, *, x_dir: VectorLike | None = None
    ) -> Location: ...

    def location_at(self, *args, **kwargs) -> Location:
        """location_at

        Get the location (origin and orientation) on the surface of the face.

        This method supports two overloads:

        1. `location_at(u: float, v: float, *, x_dir: VectorLike | None = None) -> Location`
        - Specifies the point in normalized UV parameter space of the face.
        - `u` and `v` are floats between 0.0 and 1.0.
        - Optionally override the local X direction using `x_dir`.

        2. `location_at(surface_point: VectorLike, *, x_dir: VectorLike | None = None) -> Location`
        - Projects the given 3D point onto the face surface.
        - The point must be reasonably close to the face.
        - Optionally override the local X direction using `x_dir`.

        If no arguments are provided, the location at the center of the face
        (u=0.5, v=0.5) is returned.

        Args:
            u (float): Normalized horizontal surface parameter (optional).
            v (float): Normalized vertical surface parameter (optional).
            surface_point (VectorLike): A 3D point near the surface (optional).
            x_dir (VectorLike, optional): Direction for the local X axis. If not given,
                the tangent in the U direction is used.

        Returns:
            Location: A full 3D placement at the specified point on the face surface.

        Raises:
            ValueError: If only one of `u` or `v` is provided or invalid keyword args are passed.
        """
        self._needs_geometry("location")
        surface_point, u, v = None, -1.0, -1.0

        if args:
            if isinstance(args[0], (Vector, Sequence)):
                surface_point = args[0]
            elif isinstance(args[0], (int, float)):
                u = args[0]
            if len(args) == 2 and isinstance(args[1], (int, float)):
                v = args[1]

        unknown_args = set(kwargs.keys()).difference(
            {"surface_point", "u", "v", "x_dir"}
        )
        if unknown_args:
            raise ValueError(f"Unexpected argument(s) {', '.join(unknown_args)}")

        surface_point = kwargs.get("surface_point", surface_point)
        u = kwargs.get("u", u)
        v = kwargs.get("v", v)
        user_x_dir = kwargs.get("x_dir", None)

        if surface_point is None and u < 0 and v < 0:
            u, v = 0.5, 0.5
        elif surface_point is None and (u < 0 or v < 0):
            raise ValueError("Both u & v values must be specified")

        geom_surface: Geom_Surface = self.geom_adaptor()
        u_min, u_max, v_min, v_max = self._uv_bounds()

        if surface_point is None:
            u_val = u_min + u * (u_max - u_min)
            v_val = v_min + v * (v_max - v_min)
        else:
            projector = GeomAPI_ProjectPointOnSurf(
                Vector(surface_point).to_pnt(), geom_surface
            )
            u_val, v_val = projector.LowerDistanceParameters()

        # Evaluate point and partials
        pnt = gp_Pnt()
        du = gp_Vec()
        dv = gp_Vec()
        geom_surface.D1(u_val, v_val, pnt, du, dv)

        origin = Vector(pnt)
        z_dir = Vector(du).cross(Vector(dv)).normalized()
        # The surface normal ignores the face orientation flag, so flip it to
        # match the face's actual normal direction (see normal_at).
        if self.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
            z_dir = -z_dir
        x_dir = (
            Vector(user_x_dir).normalized()
            if user_x_dir is not None
            else Vector(du).normalized()
        )

        return Location(Plane(origin=origin, x_dir=x_dir, z_dir=z_dir))

    def make_holes(self, interior_wires: list[Wire]) -> Face:
        """Make Holes in Face

        Create holes in the Face 'self' from interior_wires which must be entirely interior.
        Note that making holes in faces is more efficient than using boolean operations
        with solid object. Also note that OCCT core may fail unless the orientation of the wire
        is correct - use `Wire(forward_wire.wrapped.Reversed())` to reverse a wire.

        Example:

            For example, make a series of slots on the curved walls of a cylinder.

        .. image:: /reference/assets/api/slotted_cylinder.png

        Args:
          interior_wires: a list of hole outline wires
          interior_wires: list[Wire]:

        Returns:
          Face: 'self' with holes

        Raises:
          RuntimeError: adding interior hole in non-planar face with provided interior_wires
          RuntimeError: resulting face is not valid

        """
        # Add wires that define interior holes - note these wires must be entirely interior
        makeface_object = BRepBuilderAPI_MakeFace(self.wrapped)
        for interior_wire in interior_wires:
            makeface_object.Add(interior_wire.wrapped)
        try:
            surface_face = Face(makeface_object.Face())
        except StdFail_NotDone as err:
            raise RuntimeError(
                "Error adding interior hole in non-planar face with provided interior_wires"
            ) from err

        surface_face = surface_face.fix()
        # if not surface_face.is_valid:
        #     raise RuntimeError("non planar face is invalid")

        return surface_face

    @overload
    def normal_at(self, surface_point: VectorLike | None = None) -> Vector:
        """normal_at point on surface

        Args:
            surface_point (VectorLike, optional): a point that lies on the surface where
                the normal. Defaults to the center (None).

        Returns:
            Vector: surface normal direction
        """

    @overload
    def normal_at(self, u: float, v: float) -> Vector:
        """normal_at u, v values on Face

        Args:
            u (float): the horizontal coordinate in the parameter space of the Face,
                between 0.0 and 1.0
            v (float): the vertical coordinate in the parameter space of the Face,
                between 0.0 and 1.0
                Defaults to the center (None/None)

        Raises:
            ValueError: Either neither or both u v values must be provided

        Returns:
            Vector: surface normal direction
        """

    def normal_at(self, *args, **kwargs) -> Vector:
        """normal_at

        Computes the normal vector at the desired location on the face.

        Args:
            surface_point (VectorLike, optional): a point that lies on the surface where the normal.
                Defaults to None.

        Returns:
            Vector: surface normal direction
        """
        self._needs_geometry("normal")
        surface_point, u, v = None, -1.0, -1.0

        if args:
            if isinstance(args[0], (Vector, Sequence)):
                surface_point = args[0]
            elif isinstance(args[0], (int, float)):
                u = args[0]
            if len(args) == 2 and isinstance(args[1], (int, float)):
                v = args[1]

        unknown_args = ", ".join(
            set(kwargs.keys()).difference(["surface_point", "u", "v"])
        )
        if unknown_args:
            raise ValueError(f"Unexpected argument(s) {unknown_args}")

        surface_point = kwargs.get("surface_point", surface_point)
        u = kwargs.get("u", u)
        v = kwargs.get("v", v)
        if surface_point is None and u < 0 and v < 0:
            u, v = 0.5, 0.5
        elif surface_point is None and sum(i == -1.0 for i in [u, v]) == 1:
            raise ValueError("Both u & v values must be specified")

        # get the geometry
        surface = self.geom_adaptor()

        if surface_point is None:
            u_val0, u_val1, v_val0, v_val1 = self._uv_bounds()
            u_val = u_val0 + u * (u_val1 - u_val0)
            v_val = v_val0 + v * (v_val1 - v_val0)
        else:
            # project point on surface
            projector = GeomAPI_ProjectPointOnSurf(
                Vector(surface_point).to_pnt(), surface
            )

            u_val, v_val = projector.LowerDistanceParameters()

        gp_pnt = gp_Pnt()
        normal = gp_Vec()
        BRepGProp_Face(self.wrapped).Normal(u_val, v_val, gp_pnt, normal)

        return Vector(normal).normalized()

    def offset_2d(
        self, amount: float, kind: Kind = Kind.ARC, tolerance: float = 1e-4
    ) -> ShapeList[Face]:
        """offset_2d

        Grow or shrink this face within its own surface.

        The boundary moves ``amount`` along the surface, square to itself:
        outwards for a positive amount, which grows the face and shrinks its
        holes, and inwards for a negative one. The result lies on the same
        surface, with the face's normal. This is the companion of
        :meth:`Wire.offset_2d <topology.Wire.offset_2d>` for a face, and is
        not :meth:`Face.offset <topology.Face.offset>`, which moves the whole
        face along its normals onto another surface.

        A planar, cylindrical or conical face is laid out flat, offset there
        and written back, so the offset is exact and ``kind`` shapes its
        corners as it does those of a planar offset. A face grown until it
        meets itself round a cylinder or a cone comes back as one face all
        the way round, and one that goes all the way round stays so.

        A face on any other surface is offset by following geodesics: the
        boundary moves the distance along the geodesics that leave it square
        to itself, and its corners are rounded by geodesic circles, so only
        ``Kind.ARC`` is available there. A face grown past the end of its
        surface, the edge of a spline patch, ends there.

        The apex of a cone and the pole of a sphere or of any surface of
        revolution that closes at its axis are points no face written this
        way can include: a face that reaches one, or an offset that would,
        is refused. A face that goes round a cone too nearly flat, or too
        near its apex, to be laid out is followed along geodesics instead,
        and so with ``Kind.ARC`` only.

        Shrinking can part a face, so a list is returned: every face of the
        result.

        Args:
            amount (float): how far the boundary moves along the surface;
                positive grows the face, negative shrinks it
            kind (Kind, optional): offset corner transition. Defaults to
                Kind.ARC.
            tolerance (float, optional): largest 3D error allowed where a
                curve has to be interpolated. Defaults to 1e-4.

        Raises:
            ValueError: empty face
            ValueError: nothing is left of the face
            ValueError: ``kind`` is not ``Kind.ARC`` where only that is
                available
            ValueError: the face or its offset reaches the apex of a cone or
                a pole of its surface
            RuntimeError: the planar offset failed with corners that are
                not arcs, or the offset could not be built along geodesics

        Returns:
            ShapeList[Face]: the faces of the result
        """
        if self.is_empty:
            raise ValueError("Can't offset an empty face")
        return offset_face_2d(self, amount, kind, tolerance)

    def outer_wire(self) -> Wire:
        """Extract the perimeter wire from this Face"""
        self._needs_geometry("outer wire")
        outer = Wire(BRepTools.OuterWire_s(self.wrapped))
        outer._extracted_from(self)  # pylint: disable=protected-access
        return outer

    def param_at_point(
        self, point: VectorLike, normalize: bool = True
    ) -> tuple[float, float]:
        """param_at_point

        The surface parameters of a point on this face's surface - the inverse
        of :meth:`position_at`.

        The point must lie on the surface but need not be within the face's
        boundary; outside of it a normalized parameter falls outside of 0.0 to
        1.0. On a periodic surface the parameters are those nearest the middle
        of the face's own range, so on a closed face a point on the seam is
        ambiguous and either side may be chosen.

        Args:
            point (VectorLike): a point on the surface of this face
            normalize (bool, optional): return u and v as fractions of the
                face's parameter range, as used by :meth:`position_at`,
                :meth:`location_at` and :meth:`normal_at`, instead of the
                kernel's own parameters. Defaults to True.

        Raises:
            ValueError: Can't find param on empty face
            ValueError: the point is not on the surface

        Returns:
            tuple[float, float]: u, v
        """
        if self.is_empty:
            raise ValueError("Can't find param on empty face")

        pnt = Vector(point)
        location = TopLoc_Location()
        surface = BRep_Tool.Surface_s(self.wrapped, location)
        local = pnt.to_pnt().Transformed(location.Transformation().Inverted())
        analysis = ShapeAnalysis_Surface(surface)
        uv = analysis.ValueOfUV(local, TOLERANCE)
        separation = analysis.Gap()
        if separation > TOLERANCE:
            raise ValueError(f"point ({pnt}) is {separation} from the face's surface")

        u, v = uv.X(), uv.Y()
        u_min, u_max, v_min, v_max = self._uv_bounds()
        if surface.IsUPeriodic():
            period = surface.UPeriod()
            u += period * round(((u_min + u_max) / 2 - u) / period)
        if surface.IsVPeriodic():
            period = surface.VPeriod()
            v += period * round(((v_min + v_max) / 2 - v) / period)
        if normalize:
            u = (u - u_min) / (u_max - u_min)
            v = (v - v_min) / (v_max - v_min)
        return u, v

    def position_at(self, u: float, v: float) -> Vector:
        """position_at

        Computes a point on the Face given u, v coordinates.

        Args:
            u (float): the horizontal coordinate in the parameter space of the Face,
                between 0.0 and 1.0
            v (float): the vertical coordinate in the parameter space of the Face,
                between 0.0 and 1.0

        Returns:
            Vector: point on Face
        """
        return _topods_face_position(self.wrapped, u, v)

    def project_to_shape(
        self,
        target_object: Shape,
        direction: VectorLike,
        hit: Hit | Callable[[ShapeList[Face]], Iterable[Face]] = Hit.ALL,
    ) -> ShapeList[Face | Shell]:
        """Project Face to target Object

        Project a Face onto a Shape generating new Face(s) on the surfaces of the object.

        A projection with no taper is illustrated below:

        .. image:: /reference/assets/api/flatProjection.png
            :alt: flatProjection

        The projection meets every surface in its path, so a face cast onto a
        plate lands on its near face and on its far face; surfaces behind the
        face, against the direction, are not met. ``hit`` says which to keep:
        all of them nearest first, the nearest, the farthest, or the visible
        ones, what a viewer behind the face looking along the direction sees.
        The surfaces met are sewn into connected regions, so ``Hit.NEAREST``
        is the nearest region with every face joined to it; for any other
        selection, ``hit`` may be a callable given every face met, nearest
        first, that returns the faces to keep, say
        ``lambda faces: faces.filter_by(Axis.Z).sort_by(Axis.Z)[:1]``.

        Args:
            target_object (Shape): Object to project onto
            direction (VectorLike): projection direction
            hit (Hit | Callable, optional): which surfaces to keep, or a
                selector called with every face met, nearest first, returning
                the faces to keep. Defaults to Hit.ALL.

        Returns:
            ShapeList[Face]: Face(s) projected on target object ordered by distance
        """
        if hit == Hit.VISIBLE:
            return ShapeList(visible_regions(self, target_object, direction))
        regions = _project_profile_by_extrusion(self, target_object, direction)
        if callable(hit):
            faces = ShapeList(face for region in regions for face in region.faces())
            return ShapeList(hit(faces.sort_by(Axis(self.center(), direction))))
        if hit == Hit.NEAREST:
            regions = regions[:1]
        elif hit == Hit.FARTHEST:
            regions = regions[-1:]
        projected_shapes: ShapeList[Face | Shell] = ShapeList()
        for region in regions:
            if len(region.faces()) == 1:
                region_face = region.face()
                if region_face is not None:
                    projected_shapes.append(region_face)
            else:
                projected_shapes.append(region)
        return projected_shapes

    def without_holes(self) -> Face:
        """without_holes

        Remove all of the holes from this face.

        Returns:
            Face: A new Face instance identical to the original but without any holes.
        """
        if self.is_empty:
            raise ValueError("Cannot remove holes from an empty face")

        if not (inner_wires := self.inner_wires()):
            return self

        reshaper = BRepTools_ReShape()
        for hole_wire in inner_wires:
            reshaper.Remove(hole_wire.wrapped)
        return self._copied(
            lambda node: reshaper.Apply(node.wrapped), keep_history=False
        )

    def silhouette_edges(
        self, direction: VectorLike | None = None, *, eye: VectorLike | None = None
    ) -> ShapeList[Edge]:
        """silhouette_edges

        The silhouette of the face as seen along a direction or from an eye
        point: the curves on its surface where the normal is perpendicular to
        the line of sight, dividing the side that faces the viewer from the
        side that does not. A sphere seen from any direction has a great
        circle, a cylinder seen across its axis two lines, and a face that
        never turns away from the viewer, a planar face among them, has none.

        The edges lie on the surface exactly. Those along the face's own
        boundary are left out, since the boundary already marks that turn.

        Args:
            direction (VectorLike, optional): viewing direction, toward the
                face, for a parallel view. Defaults to None.
            eye (VectorLike, optional): eye point for a perspective view.
                Defaults to None.

        Raises:
            ValueError: one of direction or eye must be given
            RuntimeError: the face turns through the line of sight but the
                kernel found no silhouette on it

        Returns:
            ShapeList[Edge]: the silhouette edges, empty if the face has none
        """
        if direction is not None and eye is None:
            viewer = Viewer.along(direction)
        elif eye is not None and direction is None:
            viewer = Viewer.at(eye)
        else:
            raise ValueError("one of direction or eye must be given")
        return silhouette_edges(self, viewer)

    def uv_frame(self, location: Location, tolerance: float = 1e-4) -> UVFrame:
        """uv_frame

        A flat coordinate system laid onto this face, for writing planar
        shapes drawn on ``Plane.XY`` into its parameter space so that they lie
        on the surface exactly. The flat origin lands on ``location`` and the
        flat x axis runs along its x direction; ``location_at`` is the usual
        way to make one.

        The map behind the frame is chosen from the face's geometry: exact for
        planes and cylinders, the exact unrolling for cones, an azimuthal
        equidistant projection for spheres, and for any other surface the
        exponential map, which places a flat point along the geodesic leaving
        the origin in its direction. See :class:`~topology.UVFrame`.

        Args:
            location (Location): where the flat origin lands and which way
                flat x runs
            tolerance (float, optional): largest 3D error allowed when a
                curve's image has to be interpolated. Defaults to 1e-4.

        Returns:
            UVFrame: the frame
        """
        return UVFrame.at(self, location, tolerance)

    @overload
    def wrap(
        self, planar_shape: Edge, surface_loc: Location, tolerance: float = 1e-4
    ) -> Edge: ...
    @overload
    def wrap(
        self, planar_shape: Wire, surface_loc: Location, tolerance: float = 1e-4
    ) -> Wire: ...
    @overload
    def wrap(
        self, planar_shape: Face, surface_loc: Location, tolerance: float = 1e-4
    ) -> Face | Shell: ...

    def wrap(
        self,
        planar_shape: Edge | Wire | Face,
        surface_loc: Location,
        tolerance: float = 1e-4,
    ) -> Edge | Wire | Face | Shell:
        """wrap

        Wrap a planar shape drawn on ``Plane.XY`` onto this face.

        The flat origin lands on ``surface_loc`` and the flat x axis runs along
        its x direction. The shape is written into the face's parameter space,
        so the result lies on the surface exactly and combines with the face's
        owner in booleans; nothing is fitted in 3D. Straight lines from the
        origin keep their length on every surface, and a plane, cylinder or
        cone is unrolled without any distortion. A doubly curved surface such
        as a sphere cannot be flattened without distortion, and there the
        shape is distorted increasingly with distance from the origin, so
        place the origin near the middle of the shape.

        A face may lie across the seam of a periodic surface and comes back
        as one face, as the kernel's own faces there are; a wire gets a
        vertex at the seam. A band that goes exactly once round the surface,
        its two sides meeting, comes back as one face too, closed along a
        seam edge. A shape may span more than a whole turn when it is sheared
        along the surface, as a helical band is, and a face that does comes
        back as a Shell of one face per period it reaches into, which
        thickens and fuses as one. A shape that would overlap itself once
        wrapped, or one surrounding a pole of the surface, is refused, as is
        a band going once round whose sides meet along only part of their
        length.

        :meth:`uv_frame` gives the frame behind this, which can also punch an
        outline into the face.

        Args:
            planar_shape (Edge | Wire | Face): flat shape on ``Plane.XY``
            surface_loc (Location): where the flat origin lands and which way
                flat x runs; ``location_at`` is the usual way to make one
            tolerance (float, optional): largest 3D error allowed when a
                curve's image has to be interpolated. Defaults to 1e-4.

        Raises:
            ValueError: empty face, or the shape would overlap itself wrapped
                around the surface or surrounds a pole
            ValueError: the shape goes once round the surface but its two
                sides do not meet along their whole length, or it also lies
                across the surface's other seam
            TypeError: planar_shape is not an Edge, Wire or Face

        Returns:
            Edge | Wire | Face | Shell: the shape on the surface
        """
        if self.is_empty:
            raise ValueError("Can't wrap around an empty face")
        frame = self.uv_frame(surface_loc, tolerance)
        if isinstance(planar_shape, Edge):
            return frame.write_edge(planar_shape)
        if isinstance(planar_shape, Wire):
            return frame.write_wire(planar_shape)
        if isinstance(planar_shape, Face):
            pieces = frame.write_face(planar_shape)
            return pieces[0] if len(pieces) == 1 else Shell(pieces)
        raise TypeError(
            f"planar_shape must be of type Edge, Wire, Face not "
            f"{type(planar_shape)}"
        )

    def wrap_faces(
        self,
        faces: Iterable[Face],
        path: Wire | Edge,
        start: float = 0.0,
        tolerance: float = 1e-4,
    ) -> ShapeList[Face]:
        """wrap_faces

        Wrap a row of planar faces onto this face along a path.

        The faces, drawn on ``Plane.XY``, are laid out along ``path``, a curve
        on this face, by their x positions: the leftmost point of the set
        lands ``start`` of the way along the path, and each face's centre
        lands as far beyond that as the centre is to the right of the
        leftmost point. Each face is wrapped about its own point on the path
        with flat x running along the path's tangent there, so a line of
        text follows the path. The faces themselves are left as they are.

        A closed path is followed round: a face that would land past its end
        lands that far on from its start, so a row of faces can begin anywhere
        on the path.

        A face that spans more than a whole turn of a periodic surface comes
        back as one face per period it reaches into, as :meth:`wrap`
        describes, so the result can hold more faces than were given. One
        that lies across a seam, or goes exactly once round, stays one face.

        The path must lie on this one face. For a path that runs over several
        faces of a shape, a label round a filleted corner, use
        :meth:`~topology.Shape.project_faces`, which projects each face onto the
        whole shape and carries a face across the boundary between two target
        faces. Wrapping is exact on a developable surface; projection is the
        approximate alternative there and the only one for a multi-face target.

        Args:
            faces (Iterable[Face]): planar faces on ``Plane.XY``
            path (Wire | Edge): a curve on this face to lay the faces along
            start (float, optional): how far along the path, from 0.0 to 1.0,
                the leftmost point of the faces lands. Defaults to 0.0.
            tolerance (float, optional): largest 3D error allowed when a
                curve's image has to be interpolated. Defaults to 1e-4.

        Returns:
            ShapeList[Face]: the faces on the surface
        """
        face_list = list(faces)
        if not face_list:
            return ShapeList()
        path_length = path.length
        leftmost = min(face.bounding_box().min.X for face in face_list)
        wrapped: ShapeList[Face] = ShapeList()
        for face in face_list:
            bbox = face.bounding_box()
            centre_x = (bbox.min.X + bbox.max.X) / 2
            along = start + (centre_x - leftmost) / path_length
            if path.is_closed:
                along %= 1.0  # past the end of a closed path is on round from its start
            path_position = path.position_at(along)
            surface_location = Location(
                Plane(
                    path_position,
                    x_dir=path.tangent_at(along),
                    z_dir=self.normal_at(path_position),
                )
            )
            frame = self.uv_frame(surface_location, tolerance)
            wrapped.extend(frame.write_face(face.moved(Location((-centre_x, 0, 0)))))
        return wrapped

    def _uv_bounds(self) -> tuple[float, float, float, float]:
        """Return the u min, u max, v min, v max values"""
        self._needs_geometry("surface")
        return BRepTools.UVBounds_s(self.wrapped)


class Shell(Mixin2D[TopoDS_Shell]):
    """A Shell is a fundamental component in build123d's topological data structure
    representing a connected set of faces forming a closed surface in 3D space. As
    part of a geometric model, it defines a watertight enclosure, commonly encountered
    in solid modeling. Shells group faces in a coherent manner, playing a crucial role
    in representing complex shapes with voids and surfaces. This hierarchical structure
    allows for efficient handling of surfaces within a model, supporting various
    operations and analyses."""

    build123d_type: ClassVar[str] = "Shell"
    order = 2.5

    # ---- Constructor ----

    def __init__(
        self,
        obj: TopoDS_Shell | Face | Iterable[Face] | None = None,
        label: str = "",
        color: Color | None = None,
        parent: Compound | None = None,
        tolerance: float = TOLERANCE,
    ):
        """Build a shell from an OCCT TopoDS_Shape/TopoDS_Shell

        Faces are sewn together where their edges coincide. Edges further apart
        than ``tolerance`` stay separate, so faces whose shared edges were
        built independently, as approximated copies of one curve, may need a
        tolerance above the approximation error to close into one shell.

        Args:
            obj (TopoDS_Shape | Face | Iterable[Face], optional): OCCT Shell, Face or Faces.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.
            tolerance (float, optional): largest gap between edges that are
                sewn as one. Defaults to TOLERANCE.

        Raises:
            ValueError: tolerance is not positive
        """
        if tolerance <= 0:
            raise ValueError("tolerance must be positive")
        obj = list(obj) if isinstance(obj, Iterable) else obj
        if isinstance(obj, Iterable) and len(obj_list := list(obj)) == 1:
            obj = obj_list[0]

        if isinstance(obj, Face):
            if not obj:
                raise ValueError("Can't create a Shell from empty Face")
            obj = _make_topods_shell([obj.wrapped])
        elif isinstance(obj, Iterable):
            obj = _make_topods_shell([f.wrapped for f in obj], tolerance)

        super().__init__(
            obj=obj,
            label=label,
            color=color,
            parent=parent,
        )

    # ---- Properties ----

    @property
    def volume(self) -> float:
        """volume - the volume of this Shell if manifold, otherwise zero"""
        if self.is_manifold:
            solid_shell = ShapeFix_Solid().SolidFromShell(self.wrapped)
            properties = GProp_GProps()
            calc_function = Shape.shape_properties_LUT[shapetype(solid_shell)]
            assert calc_function is not None
            calc_function(solid_shell, properties)
            return properties.Mass()
        return 0.0

    def mass(self, mass_unit: Unit = Unit.G, length_unit: Unit = Unit.MM) -> float:
        """mass - the mass of this Shell if manifold in g, otherwise zero"""
        return self.compute_mass(mass_unit, length_unit)

    # ---- Instance Methods ----

    def _split_parts(self, split_result: TopoDS_Shape) -> list[TopoDS_Shape]:
        """A split shell is one connected shell, its halves sharing the section
        edges, so the pieces to classify by side are its faces"""
        return _topods_entities(split_result, "Face")

    def _split_side(self, parts: list[TopoDS_Shape]) -> list[TopoDS_Shape]:
        """The faces on one side of a split sewn into a shell per connected
        group, a lone face held in a shell of its own"""
        if not parts:
            return parts
        sewn = _sew_topods_faces([TopoDS.Face(part) for part in parts])
        return [
            _make_topods_shell([group]) if isinstance(group, TopoDS_Face) else group
            for group in get_top_level_topods_shapes(sewn)
        ]

    def bends(self) -> ShapeList[Face]:
        """The cylindrical faces of this Shell.

        Named for the sheet metal shell it is most useful on, where every
        cylindrical face is a bend, whether it came from a flange, a hem or a
        fold. On any other shell it is simply the cylindrical faces.

        Returns:
            ShapeList[Face]: the cylindrical faces
        """
        return self.faces().filter_by(GeomType.CYLINDER)

    def fold_lines(self) -> ShapeList[Edge]:
        """The lines this sheet can be folded on.

        A fold line is a straight edge shared by two flats that still lie in
        one plane - a ``split`` leaves one, and so does a blank imported with
        its fold lines drawn. Every edge here belongs to two flats, so to fold
        take the line through the flat that stays put: ``flat.fold_lines()``.

        Returns:
            ShapeList[Edge]: the fold lines
        """
        return ShapeList(
            edge
            for edge in self.edges()
            if edge.geom_type == GeomType.LINE
            and _coplanar_pair(edge, self) is not None
        )

    def rims(self) -> ShapeList[Edge]:
        """The free edges of this sheet's flats: what ``flange`` and ``hem`` consume.

        The free edges of bends are not rims; a flange folds off a flat.

        Returns:
            ShapeList[Edge]: the rims
        """
        rims: ShapeList[Edge] = ShapeList()
        for edge in self.edges():
            beside = topo_explore_connected_faces(edge, self)
            if len(beside) == 1 and Face(beside[0]).geom_type == GeomType.PLANE:
                rims.append(edge)
        return rims

    @classmethod
    def _make_sheet(
        cls, faces: Iterable[Face], merge_coplanar: bool | Iterable[Face] = False
    ) -> Shell:
        """Sew faces into a sheet metal reference shell.

        A sheet is a shell of flats and bends - planar and cylindrical faces -
        sewn into one connected, manifold, valid shell. That is the invariant
        every sheet operation keeps, and this is where it is enforced, in
        Builder and Algebra mode alike.

        With ``merge_coplanar`` touching coplanar faces are joined first, for
        material that arrives in pieces and is meant to read as one face - two
        sketch regions that happen to touch, or a mirror taken across an edge.
        ``True`` joins every such pair; a collection of faces joins only pairs
        one of them is in, so what has just arrived merges into what it touches
        while the seams already in the sheet stay where they are. By default a
        seam between coplanar faces is kept, because on a sheet it may be a
        fold line rather than an accident.

        The shell carries the record of what became of each face - the sewing,
        and whatever boolean made a face from a previous one, read from the
        record the face carries - so ``Select.LAST`` and ``Select.NEW`` can
        follow a face through an operation.

        Args:
            faces (Iterable[Face]): the faces of the sheet
            merge_coplanar (bool | Iterable[Face], optional): join touching
                coplanar faces - all of them, or only pairs including one of the
                given faces. Defaults to False.

        Raises:
            ValueError: a face is neither planar nor cylindrical, a cylindrical
                face has no positive radius, or the faces do not sew into one
                valid manifold shell

        Returns:
            Shell: the sheet
        """
        face_list = list(faces)
        if merge_coplanar is True:
            face_list, _ = _merge_coplanar_faces(face_list)
        elif merge_coplanar:
            face_list, _ = _merge_coplanar_faces(face_list, merge_coplanar)
        # a fused face carries the record of its fuse, a trimmed one of its cut
        records = [
            record
            for face in face_list
            if (record := ShapeHistory.of(face)) is not None
        ]
        return cls._sewn_sheet(face_list, records)

    def _cut_sheet(self, *cutters: Shape) -> Shell:
        """Trim this sheet with cutters, keeping its flats and bends.

        A ``Solid`` is a normal cut, the cut across a bend of sheet metal
        packages: it cuts every face it passes through, planar and cylindrical
        alike, so the cutout may cross a bend. Trimming changes a face's boundary without
        changing its surface, so the sheet stays a sheet. The cutter
        has to reach the reference surface, which for ``SheetSurface.INSIDE``
        or ``OUTSIDE`` is one side of the material rather than the middle. A
        ``Face`` removes area only where it is coplanar with a planar sheet
        face, and one that matches no face is rejected rather than ignored.

        Args:
            cutters (Shape): solids, or faces coplanar with sheet faces

        Raises:
            ValueError: a face cutter is coplanar with no planar sheet face

        Returns:
            Shell: the trimmed sheet
        """
        remaining = list(self.faces())
        records: list[ShapeHistory] = []
        solids = [cutter for cutter in cutters if cutter._dim == 3]
        planes = [cutter for cutter in cutters if isinstance(cutter, Face)]
        if solids:
            trimmed: list[Face] = []
            for face in remaining:
                result = face.cut(*solids)
                trimmed.extend(_faces_of(result))
                if (record := ShapeHistory.of(result)) is not None:
                    records.append(record)
            remaining = trimmed
        if planes:
            trimmed = []
            used: set[int] = set()
            for face in remaining:
                matching = [
                    cutter
                    for cutter in planes
                    if face.geom_type == GeomType.PLANE
                    and cutter.geom_type == GeomType.PLANE
                    and face.is_coplanar(Plane(cutter))
                ]
                used.update(id(cutter) for cutter in matching)
                if not matching:
                    trimmed.append(face)
                    continue
                result = face.cut(*matching)
                trimmed.extend(_faces_of(result))
                if (record := ShapeHistory.of(result)) is not None:
                    records.append(record)
            if len(used) != len({id(cutter) for cutter in planes}):
                raise ValueError(
                    "A Face cutter must be coplanar with a planar sheet face - use "
                    "a Solid to cut across bends or curved faces"
                )
            remaining = trimmed
        return Shell._sewn_sheet(remaining, records)

    @classmethod
    def _sewn_sheet(cls, faces: list[Face], records: list[ShapeHistory]) -> Shell:
        """Sew faces into a sheet, check the invariant, and record the sewing.

        ``records`` are the histories of whatever booleans made ``faces`` from
        the sheet's previous faces; the sewing's own record is chained after
        them.
        """
        if not faces:
            return cls()
        for face in faces:
            if face.geom_type not in (GeomType.PLANE, GeomType.CYLINDER):
                raise ValueError("a sheet has only planar and cylindrical faces")
            if face.geom_type == GeomType.CYLINDER and (
                face.radius is None or face.radius <= 0
            ):
                raise ValueError("a sheet's cylindrical faces need a positive radius")

        sewing = BRepBuilderAPI_Sewing()
        for face in faces:
            sewing.Add(face.wrapped)
        sewing.Perform()
        sewn = downcast(sewing.SewedShape())
        if isinstance(sewn, TopoDS_Face):
            shell = cls(Face(sewn))  # one face is a sheet of one face
        elif isinstance(sewn, TopoDS_Shell):
            shell = cls(sewn)
        else:
            raise ValueError("Sheet faces must sew into one connected shell")
        if not shell.is_valid:
            raise ValueError("Sheet faces produced an invalid shell")
        if any(
            len(topo_explore_connected_faces(edge, shell)) > 2 for edge in shell.edges()
        ):
            raise ValueError("Sheet faces produced non-manifold topology")

        record = ShapeHistory()
        for earlier in records:
            record.merge(earlier)
        record.merge(ShapeHistory.from_sewing(sewing, [f.wrapped for f in faces]))
        return shell._made_by(record)

    def flats(self) -> ShapeList[Face]:
        """The planar faces of this Shell.

        The counterpart of :meth:`bends`: on a sheet metal shell these are the
        base, the walls, and whatever else the bends join up.

        Returns:
            ShapeList[Face]: the planar faces
        """
        return self.faces().filter_by(GeomType.PLANE)

    # ---- Class Methods ----

    @classmethod
    def extrude(cls, obj: Wire, direction: VectorLike) -> Shell:
        """extrude

        Extrude a Wire into a Shell.

        Args:
            direction (VectorLike): direction and magnitude of extrusion

        Raises:
            ValueError: Unsupported class
            RuntimeError: Generated invalid result

        Returns:
            Edge: extruded shape
        """
        return Shell(TopoDS.Shell(_extrude_topods_shape(obj.wrapped, direction)))

    @classmethod
    def loft(cls, objs: Iterable[Vertex | Wire], ruled: bool = False) -> Shell:
        """loft

        Makes a loft from a list of wires and vertices. Vertices can appear only at the
        beginning or end of the list, but cannot appear consecutively within the list nor
        between wires. Wires may be closed or opened.

        Args:
            objs (list[Vertex, Wire]): wire perimeters or vertices
            ruled (bool, optional): stepped or smooth. Defaults to False (smooth).

        Raises:
            ValueError: Too few wires

        Returns:
            Shell: Lofted object
        """
        return cls(TopoDS.Shell(_make_loft(objs, False, ruled)))

    @classmethod
    @deprecated("Shell.make_loft is deprecated; use Shell.loft instead.")
    def make_loft(cls, objs: Iterable[Vertex | Wire], ruled: bool = False) -> Shell:
        """make loft

        .. deprecated::
            Use :meth:`loft` instead.
        """
        return cls.loft(objs, ruled)

    @classmethod
    def revolve(
        cls,
        profile: Curve | Wire,
        angle: float,
        axis: Axis,
    ) -> Face:
        """sweep

        Revolve a 1D profile around an axis.

        Args:
            profile (Curve | Wire): the object to revolve
            angle (float): the angle to revolve through
            axis (Axis): rotation Axis

        Returns:
            Shell: resulting shell
        """
        profile = Wire(profile.edges())
        revol_builder = BRepPrimAPI_MakeRevol(
            profile.wrapped, axis.wrapped, angle * DEG2RAD, True
        )

        return cls(TopoDS.Shell(revol_builder.Shape()))

    @classmethod
    def sweep(
        cls,
        profile: Curve | Edge | Wire,
        path: Curve | Edge | Wire,
        *,
        transition: Transition = Transition.TRANSFORMED,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
    ) -> Shell:
        """sweep

        Sweep a 1D profile along a 1D path

        Args:
            profile (Union[Curve, Edge, Wire]): the object to sweep
            path (Union[Curve, Edge, Wire]): the path to follow when sweeping
            transition (Transition, optional): handling of profile orientation at C1 path
                discontinuities. Defaults to Transition.TRANSFORMED.
            frame (SweepFrame, optional): how the profile is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): carry the profile without turning
                it, as SweepFrame.FIXED does. Defaults to None.
            binormal (VectorLike, optional): a direction the profile stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the profile keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the profile turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.

        Returns:
            Shell: resulting Shell, may be non-planar
        """
        profile = Wire(profile.edges())
        path = Wire(Wire(path.edges()).order_edges())
        builder = BRepOffsetAPI_MakePipeShell(path.wrapped)
        # The profile is swept as placed: the kernel can only turn a profile
        # onto the path when it lies in one plane, which a line does not
        _set_sweep_mode(builder, path, frame, normal, binormal, support, guide)
        builder.Add(profile.wrapped, False, False)
        builder.SetTransitionMode(Shape._transModeDict[transition])
        builder.SetTolerance(tolerance, tolerance, 1e-2)
        builder.Build()
        result = Shell(TopoDS.Shell(builder.Shape()))
        if SkipClean.clean:
            result = result.clean()

        return result

    @classmethod
    def sweep_multi(
        cls,
        profiles: Iterable[Curve | Edge | Wire],
        path: Curve | Edge | Wire,
        *,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
    ) -> Shell:
        """Multi section sweep

        Sweep through a sequence of 1D profiles following a path

        Args:
            profiles (Iterable[Union[Curve, Edge, Wire]]): the objects to sweep through
            path (Union[Curve, Edge, Wire]): the path to follow when sweeping
            frame (SweepFrame, optional): how the profile is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): carry the profile without turning
                it, as SweepFrame.FIXED does. Defaults to None.
            binormal (VectorLike, optional): a direction the profile stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the profile keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the profile turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.

        Returns:
            Shell: resulting Shell, may be non-planar
        """
        path = Wire(Wire(path.edges()).order_edges())
        builder = BRepOffsetAPI_MakePipeShell(path.wrapped)
        # The profiles are swept as placed: the kernel can only turn a profile
        # onto the path when it lies in one plane, which a line does not
        _set_sweep_mode(builder, path, frame, normal, binormal, support, guide)
        builder.SetTolerance(tolerance, tolerance, 1e-2)
        for profile in profiles:
            builder.Add(Wire(profile.edges()).wrapped, False, False)
        builder.Build()
        result = Shell(TopoDS.Shell(builder.Shape()))
        if SkipClean.clean:
            result = result.clean()

        return result

    # ---- Instance Methods ----

    @overload
    def __add__(self, other: None) -> Self: ...
    @overload
    def __add__(self, other: Shape | Iterable[Shape]) -> Shell: ...
    def __add__(self, other):
        """sew shape into this shell operator +

        Adding to a Shell always sews (see :meth:`Mixin2D.__add__`), so the
        result is always a Shell; operands that can't sew raise ValueError.
        Declared here so callers get Shell rather than the wider union
        Mixin2D needs for Face.
        """
        return tcast(Shell, super().__add__(other))

    def unfold(self, sheet_parameters: SheetMetalParameters) -> UnfoldOutput:
        """Develop this planar/cylindrical shell onto ``Plane.XY``.

        Adjacent faces are placed by matching the developed representations of
        their shared edges. Planar faces retain their metric UV dimensions;
        cylindrical faces have their angular UV direction scaled by the
        appropriate development radius.

        The sheet parameters compensate each bend to its neutral radius, using
        the face orientation to distinguish positive and negative bends. They
        are required: a pattern developed without them, at the radius of the
        shell's own surface, looks right and does not fold back to the part.

        The result unpacks as ``flat, face_map = shell.unfold(parameters)``:
        the flat pattern, and a :class:`~sheet_utils.FaceMap` that answers
        ``face_map[face]`` for any face of the pattern with an
        :class:`~sheet_utils.UnfoldedFace` saying which face of this shell it
        developed from and, for a bend, its angle, radii, bend line and
        direction.

        Args:
            sheet_parameters: material and reference-surface parameters
                used to produce a neutral-axis flat pattern.

        Raises:
            TypeError: If ``sheet_parameters`` is not a
                :class:`~sheet_utils.SheetMetalParameters`.
            ValueError: If the shell is empty, disconnected, non-manifold,
                contains unsupported surface types, or cannot be developed
                consistently without a cut.

        Returns:
            UnfoldOutput: the developed shell on ``Plane.XY`` and the record
            of its faces
        """
        if not isinstance(sheet_parameters, SheetMetalParameters):
            raise TypeError("sheet_parameters must be a SheetMetalParameters")
        if not self:
            raise ValueError("unfold requires a non-empty Shell")
        flat, developments = _unfold_shell(self.wrapped, sheet_parameters)
        face_map: FaceMap[UnfoldedFace] = FaceMap()
        for flat_face, development in developments:
            face_map[Face(flat_face)] = development.unfolded(Face(development.source))
        return UnfoldOutput(Shell(flat), face_map)

    def center(self) -> Vector:
        """Center of mass of the shell"""
        self._needs_geometry("center")
        properties = GProp_GProps()
        BRepGProp.LinearProperties_s(self.wrapped, properties)
        return Vector(properties.CentreOfMass())

    def location_at(
        self,
        surface_point: VectorLike,
        *,
        x_dir: VectorLike | None = None,
    ) -> Location:
        """location_at

        Get the location (origin and orientation) on the surface of the shell.

        Args:
            surface_point (VectorLike): A 3D point near the surface.
            x_dir (VectorLike, optional): Direction for the local X axis. If not given,
                the tangent in the U direction is used.

        Returns:
            Location: A full 3D placement at the specified point on the shell surface.
        """
        # Find the closest Face and get the location from it
        face = self.faces().sort_by(lambda f: f.distance_to(surface_point))[0]
        return face.location_at(surface_point, x_dir=x_dir)


def sort_wires_by_build_order(wire_list: list[Wire]) -> list[list[Wire]]:
    """Tries to determine how wires should be combined into faces.

    Assume:
        The wires make up one or more faces, which could have 'holes'
        Outer wires are listed ahead of inner wires
        there are no wires inside wires inside wires
        ( IE, islands -- we can deal with that later on )
        none of the wires are construction wires

    Compute:
        one or more sets of wires, with the outer wire listed first, and inner
        ones

    Returns, list of lists.

    Args:
      wire_list: list[Wire]:

    Returns:

    """

    # check if we have something to sort at all
    if len(wire_list) < 2:
        return [
            wire_list,
        ]

    # make a Face, NB: this might return a compound of faces
    faces = Face(wire_list[0], wire_list[1:])

    return_value = []
    for face in faces.faces():
        return_value.append(
            [
                face.outer_wire(),
            ]
            + face.inner_wires()
        )

    return return_value


def _frame_for_is_frenet(
    is_frenet: bool, frame: SweepFrame, *orientation: object
) -> SweepFrame:
    """The frame the deprecated ``is_frenet`` of a sweep asks for, with the
    warning that it is deprecated. To be removed with it in v1.0.0."""
    warnings.warn(
        "is_frenet is deprecated and will be removed in v1.0.0; "
        "use frame=SweepFrame.FRENET instead",
        DeprecationWarning,
        stacklevel=3,
    )
    # as it always was, is_frenet gives way to normal, binormal and the others
    if is_frenet and all(option is None for option in orientation):
        return SweepFrame.FRENET
    return frame


def _set_sweep_mode(
    builder: BRepOffsetAPI_MakePipeShell,
    path: Wire | Edge,
    frame: SweepFrame,
    normal: VectorLike | None,
    binormal: VectorLike | None,
    support: Face | Shell | None,
    guide: Edge | Wire | None,
) -> bool:
    """Tell a sweep how to carry its section along the path.

    Returns whether a planar section is to be turned to face ``normal``.
    """
    if isinstance(binormal, Shape):
        raise TypeError(
            "binormal is a direction; pass the Edge or Wire the section is to "
            "follow as guide"
        )
    given = [
        name
        for name, value in (
            ("normal", normal),
            ("binormal", binormal),
            ("support", support),
            ("guide", guide),
        )
        if value is not None
    ]
    if len(given) > 1:
        raise ValueError(
            f"Only one of normal, binormal, support and guide can be given, "
            f"not {' and '.join(given)}"
        )
    if given and frame not in (
        (SweepFrame.CORRECTED, SweepFrame.FIXED)
        if normal is not None
        else (SweepFrame.CORRECTED,)
    ):
        raise ValueError(f"{given[0]} can't be combined with frame={frame!r}")

    if normal is not None:
        coordinate_system = gp_Ax2()
        coordinate_system.SetLocation(path.start_point().to_pnt())
        coordinate_system.SetDirection(Vector(normal).to_dir())
        builder.SetMode(coordinate_system)
        return True
    if binormal is not None:
        builder.SetMode(Vector(binormal).to_dir())
    elif support is not None:
        if not builder.SetMode(support.wrapped):
            raise ValueError(
                "The path doesn't lie on support: every Edge of the path must "
                "be an Edge of the support, as one selected from it is"
            )
    elif guide is not None:
        builder.SetMode(Wire(guide.edges()).wrapped, True)
    elif frame == SweepFrame.FIXED:
        builder.SetMode(gp_Ax2())
    else:
        builder.SetMode(frame == SweepFrame.FRENET)
    return False


def _coplanar_pair(edge: Edge, sheet: Shape) -> tuple[Face, Face] | None:
    """The two coplanar flats an edge lies between, if that is what it does."""
    beside = [Face(raw) for raw in topo_explore_connected_faces(edge, sheet)]
    if len(beside) != 2 or any(f.geom_type != GeomType.PLANE for f in beside):
        return None
    normals = [f.normal_at(f.center()) for f in beside]
    if normals[0].cross(normals[1]).length > TOLERANCE:
        return None
    return beside[0], beside[1]


def _fold_partner_of(edge: Edge, face: Face, sheet: Shape) -> Face | None:
    """The coplanar flat across a straight edge of ``face``, if there is one."""
    if edge.geom_type != GeomType.LINE:
        return None
    pair = _coplanar_pair(edge, sheet)
    if pair is None:
        return None
    return next((other for other in pair if not other.is_same(face)), None)


def _faces_of(result: Shape | None) -> list[Face]:
    """The faces a surface boolean left, if any."""
    if result is None or not result:
        return []
    return list(result.faces())


def _merge_coplanar_faces(
    faces: list[Face], fresh: Iterable[Face] | None = None
) -> tuple[list[Face], list[ShapeHistory]]:
    """Union touching coplanar faces, and the records of the fuses that did it.

    With ``fresh`` given, only pairs with one of those faces in them are joined:
    material that has just arrived merges into what it touches, while a seam
    already in the sheet - a fold line - is left alone.
    """
    merged = list(faces)
    fresh_list = None if fresh is None else list(fresh)
    movable = [
        fresh_list is None or any(face.is_same(other) for other in fresh_list)
        for face in merged
    ]
    records: list[ShapeHistory] = []
    changed = True
    while changed:
        changed = False
        for i, first in enumerate(merged):
            if first.geom_type != GeomType.PLANE:
                continue
            for j in range(i + 1, len(merged)):
                second = merged[j]
                if (
                    second.geom_type != GeomType.PLANE
                    or not (movable[i] or movable[j])
                    or not first.is_coplanar(Plane(second))
                    or first.distance_to(second) > TOLERANCE
                ):
                    continue
                fused = first.fuse(second)
                if isinstance(fused, Face):
                    merged[i] = fused
                    movable[i] = True
                    merged.pop(j)
                    movable.pop(j)
                    if fused._history is not None:
                        records.append(fused._history)
                    changed = True
                    break
            if changed:
                break
    return merged, records


Shape.register_shape_constructor(ta.TopAbs_FACE, Face)
Shape.register_shape_constructor(ta.TopAbs_SHELL, Shell)
Shape.register_geometry_constructor(Plane, Face)
