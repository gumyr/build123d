"""
build123d topology

name: three_d.py
by:   Gumyr
date: January 07, 2025

desc:

This module defines the `Solid` class and associated methods for creating, manipulating, and
querying three-dimensional solid geometries in the build123d CAD system. It provides powerful tools
for constructing complex 3D models, including operations such as extrusion, sweeping, filleting,
chamfering, and Boolean operations. The module integrates with OpenCascade to leverage its robust
geometric kernel for precise 3D modeling.

Key Features:
- **Solid Class**:
  - Represents closed, bounded 3D shapes with methods for volume calculation, bounding box
    computation, and validity checks.
  - Includes constructors for primitive solids (e.g., box, cylinder, cone, torus) and advanced
    operations like lofting, revolving, and sweeping profiles along paths.

- **Mixin3D**:
  - Adds shared methods for operations like filleting, chamfering, splitting, and hollowing solids.
  - Supports advanced workflows such as finding maximum fillet radii and extruding with rotation or
    taper.

- **Boolean Operations**:
  - Provides utilities for union, subtraction, and intersection of solids.

- **Thickening and Offsetting**:
  - Allows transformation of faces or shells into solids through thickening.

This module is essential for generating and manipulating complex 3D geometries in the build123d
library, offering a comprehensive API for CAD modeling.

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
from collections.abc import Iterable
from math import radians, tan
from typing import TYPE_CHECKING, ClassVar, cast, overload

from typing_extensions import Self, deprecated

from bd_materials import FinishedMaterial

import nanocct.TopAbs as ta
from nanocct.BRep import BRep_Builder, BRep_Tool
from nanocct.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from nanocct.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
from nanocct.BRepClass3d import BRepClass3d_SolidClassifier
from nanocct.BRepExtrema import BRepExtrema_DistShapeShape
from nanocct.BRepFeat import BRepFeat_MakeDPrism
from nanocct.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from nanocct.BRepGProp import BRepGProp_Face
from nanocct.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin
from nanocct.BRepOffsetAPI import (
    BRepOffsetAPI_DraftAngle,
    BRepOffsetAPI_MakePipeShell,
    BRepOffsetAPI_MakeThickSolid,
)
from nanocct.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCone,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
    BRepPrimAPI_MakeRevol,
    BRepPrimAPI_MakeSphere,
    BRepPrimAPI_MakeTorus,
    BRepPrimAPI_MakeWedge,
)
from nanocct.ChFiDS import ChFiDS_ErrorStatus
from nanocct.GeomAbs import GeomAbs_Intersection, GeomAbs_JoinType
from nanocct.gp import gp_Pln, gp_Pnt, gp_Vec
from nanocct.GProp import GProp_GProps
from nanocct.ShapeFix import ShapeFix_Solid
from nanocct.Standard import Standard_Failure, Standard_TypeMismatch
from nanocct.StdFail import StdFail_NotDone
from nanocct.TopExp import TopExp, TopExp_Explorer
from nanocct.TopoDS import (
    TopoDS_Compound,
    TopoDS_Edge,
    TopoDS_Face,
    TopoDS_Iterator,
    TopoDS_Shape,
    TopoDS_Shell,
    TopoDS_Solid,
    TopoDS_Wire,
)
from nanocct import TopoDS
from nanocct.NCollection import (
    NCollection_IndexedDataMap,
    NCollection_List,
)
from nanocct.TopTools import TopTools_ShapeMapHasher

from build123d.build_enums import (
    CenterOf,
    GeomType,
    Keep,
    Kind,
    SweepFrame,
    Transition,
    Until,
    Unit,
)
from build123d.geometry import (
    DEG2RAD,
    TOLERANCE,
    Axis,
    BoundBox,
    Color,
    Location,
    OrientedBoundBox,
    Plane,
    Vector,
    VectorLike,
)

from .one_d import Edge, Mixin1D, DrawingViewOutput, Wire
from .silhouette import Viewer, front_facing, split_by_silhouette
from .shape_core import (
    TOPODS,
    Joint,
    JointDict,
    Shape,
    ShapeList,
    downcast,
    get_top_level_topods_shapes,
    shapetype,
    unwrap_topods_compound,
    _make_topods_compound_from_shapes,
)
from .history import ShapeHistory
from .two_d import (
    Face,
    Mixin2D,
    Shell,
    _frame_for_is_frenet,
    _set_sweep_mode,
    sort_wires_by_build_order,
)
from .utils import (
    _extrude_topods_shape,
    _make_loft,
    find_max_dimension,
)
from .zero_d import Vertex

if TYPE_CHECKING:  # pragma: no cover
    from .composite import Compound, Part  # pylint: disable=R0801


class Mixin3D(Shape[TOPODS]):
    """Additional methods to add to 3D Shape classes"""

    joints: JointDict

    # ---- Operators ----

    # Only 3D shapes hold joints, so only their + accepts them. mypy refuses a
    # wider operand type on an overloaded operator override, hence the ignore.
    @overload  # type: ignore[override]
    def __add__(self, other: None) -> Self: ...
    @overload
    def __add__(
        self, other: Shape | Joint | Iterable[Shape | Joint]
    ) -> Self | Compound: ...
    def __add__(self, other):
        """fuse shape to self operator +; joints among other are bound to the result"""
        joints, shapes = Mixin3D._joint_operands(other)
        result = super().__add__(shapes)
        return result._with_joints(joints) if joints else result

    @staticmethod
    def _joint_operands(
        other: None | Shape | Joint | Iterable[Shape | Joint],
    ) -> tuple[list[Joint], None | Shape | list[Shape]]:
        """Separate the joints from the shapes in a ``+`` operand"""
        if isinstance(other, Joint):
            return [other], None
        if other is None or isinstance(other, Shape):
            return [], other
        items = list(other)
        return (
            [o for o in items if isinstance(o, Joint)],
            [o for o in items if not isinstance(o, Joint)],
        )

    def _with_joints(self, joints: Iterable[Joint]) -> Self:
        """A copy of self, sharing its geometry, with copies of ``joints`` bound to
        it. A joint under a label self already has replaces that joint in the copy.

        Raises:
            ValueError: a joint has no label, or two of the joints share a label
        """
        joints = list(joints)
        labels = [joint.label for joint in joints]
        if len(set(labels)) != len(labels):
            raise ValueError(f"Joint labels must be unique, got {labels}")
        result = copy.copy(self)
        for joint in joints:
            if not joint.label:
                raise ValueError("A joint added to a part needs a label")
            result.joints[joint.label] = copy.deepcopy(joint)
        return result

    find_intersection_points = Mixin2D.find_intersection_points

    # ---- Properties ----

    @property
    def _dim(self) -> int | None:
        """Dimension of Solids"""
        return 3

    # ---- Class Methods ----

    @classmethod
    def extrude(
        cls, obj: Shape, direction: VectorLike
    ) -> Edge | Face | Shell | Solid | Compound:
        """Unused - only here because Mixin1D is a subclass of Shape"""
        return NotImplemented

    @staticmethod
    def _make_3d_result(shape: TopoDS_Shape) -> Solid | Part:
        """Wrap a 3D operation result as topology, not as the source subclass."""
        result = downcast(shape)

        if isinstance(result, TopoDS_Compound):
            result = downcast(unwrap_topods_compound(result, True))

        if isinstance(result, TopoDS_Compound):
            solids = ShapeList(
                Solid(TopoDS.Solid(s)) for s in get_top_level_topods_shapes(result)
            )
            return cast("Part", Shape.make_composite(solids, 3))

        return Solid(TopoDS.Solid(result))

    # ---- Instance Methods ----

    def center(self, center_of: CenterOf = CenterOf.MASS) -> Vector:
        """Return center of object

        Find center of object

        Args:
            center_of (CenterOf, optional): center option. Defaults to CenterOf.MASS.

        Raises:
            ValueError: Center of GEOMETRY is not supported for this object
            NotImplementedError: Unable to calculate center of mass of this object

        Returns:
            Vector: center
        """
        self._needs_geometry("center")
        if center_of == CenterOf.GEOMETRY:
            raise ValueError("Center of GEOMETRY is not supported for this object")
        if center_of == CenterOf.MASS:
            properties = GProp_GProps()
            calc_function = Shape.shape_properties_LUT[shapetype(self.wrapped)]
            assert calc_function is not None
            calc_function(self.wrapped, properties)
            middle = Vector(properties.CentreOfMass())
        else:  # center_of == CenterOf.BOUNDING_BOX:
            middle = self.bounding_box().center()
        return middle

    def chamfer(
        self,
        length: float,
        length2: float | None,
        edge_list: Iterable[Edge],
        face: Face | None = None,
    ) -> Solid | Part:
        """Chamfer

        Chamfers the specified edges of this solid.

        Args:
            length (float): length > 0, the length (length) of the chamfer
            length2 (Optional[float]): length2 > 0, optional parameter for asymmetrical
                chamfer. Should be `None` if not required.
            edge_list (Iterable[Edge]): a list of Edge objects, which must belong to
                this solid
            face (Face, optional): identifies the side where length is measured. The edge(s)
                must be part of the face

        Returns:
            Solid | Part:  Chamfered solid or 3D composite
        """
        edge_list = list(edge_list)
        if face:
            if any(edge for edge in edge_list if edge not in face.edges()):
                raise ValueError("Some edges are not part of the face")

        native_edges = [e.wrapped for e in edge_list]

        # make a edge --> faces mapping
        edge_face_map = NCollection_IndexedDataMap[
            TopoDS_Shape, NCollection_List[TopoDS_Shape], TopTools_ShapeMapHasher
        ]()
        TopExp.MapShapesAndAncestors_s(
            self.wrapped, ta.TopAbs_EDGE, ta.TopAbs_FACE, edge_face_map
        )

        # note: we prefer 'length' word to 'radius' as opposed to FreeCAD's API
        chamfer_builder = BRepFilletAPI_MakeChamfer(self.wrapped)

        if length2:
            distance1 = length
            distance2 = length2
        else:
            distance1 = length
            distance2 = length

        for native_edge in native_edges:
            if face:
                topo_face = face.wrapped
            else:
                topo_face = edge_face_map.FindFromKey(native_edge).First()

            chamfer_builder.Add(
                distance1, distance2, native_edge, TopoDS.Face(topo_face)
            )  # NB: edge_face_map return a generic TopoDS_Shape

        try:
            new_shape = self._make_3d_result(chamfer_builder.Shape())
            if not new_shape.is_valid:
                raise Standard_Failure
        except (StdFail_NotDone, Standard_Failure) as err:
            raise ValueError(
                "Failed creating a chamfer, try a smaller length value(s)"
            ) from err

        self.copy_attributes_to(new_shape, ["wrapped", "_NodeMixin__children"])
        return new_shape._made_by(
            ShapeHistory.from_algorithm(
                chamfer_builder, [self.wrapped], new_shape.wrapped
            )
        )

    def dprism(
        self,
        basis: Face | None,
        bounds: list[Face | Wire],
        depth: float | None = None,
        taper: float = 0,
        up_to_face: Face | None = None,
        thru_all: bool = True,
        additive: bool = True,
    ) -> Solid:
        """dprism

        Make a prismatic feature (additive or subtractive)

        Args:
            basis (Optional[Face]): face to perform the operation on
            bounds (list[Union[Face,Wire]]): list of profiles
            depth (float, optional): depth of the cut or extrusion. Defaults to None.
            taper (float, optional): in degrees. Defaults to 0.
            up_to_face (Face, optional): a face to extrude until. Defaults to None.
            thru_all (bool, optional): cut thru_all. Defaults to True.
            additive (bool, optional): Defaults to True.

        Returns:
            Solid: prismatic feature
        """
        if isinstance(bounds[0], Wire):
            sorted_profiles = sort_wires_by_build_order(bounds)
            faces = [Face(p[0], p[1:]) for p in sorted_profiles]
        else:
            faces = bounds

        shape: TopoDS_Shape | TopoDS_Solid = self.wrapped
        for face in faces:
            feat = BRepFeat_MakeDPrism(
                shape,
                face.wrapped,
                basis.wrapped if basis else TopoDS_Face(),
                taper * DEG2RAD,
                additive,
                False,
            )

            if up_to_face is not None:
                feat.Perform(up_to_face.wrapped)
            elif thru_all or depth is None:
                feat.PerformThruAll()
            else:
                feat.Perform(depth)

            shape = feat.Shape()

        result = self.__class__(shape)
        self.copy_attributes_to(result, ["wrapped", "_NodeMixin__children"])
        return result

    def fillet(self, radius: float, edge_list: Iterable[Edge]) -> Solid | Part:
        """Fillet

        Fillets the specified edges of this solid.

        Args:
            radius (float): float > 0, the radius of the fillet
            edge_list (Iterable[Edge]): a list of Edge objects, which must belong to this solid

        Raises:
            ValueError: The fillet could not be created.

        Returns:
            Solid | Part: Filleted solid or 3D composite
        """
        native_edges = [e.wrapped for e in edge_list]

        fillet_builder = BRepFilletAPI_MakeFillet(self.wrapped)

        for native_edge in native_edges:
            fillet_builder.Add(radius, native_edge)

        try:
            new_shape = self._make_3d_result(fillet_builder.Shape())
            if not new_shape.is_valid:
                raise Standard_Failure
        except Standard_Failure as err:
            details = ""
            try:
                details = _fillet_failure_details(fillet_builder, native_edges)
            except Standard_Failure:
                pass  # Diagnostics must not mask the original kernel failure.
            raise ValueError(
                f"Failed creating a fillet with radius of {radius}{details}, try a"
                f" smaller value or use max_fillet() to find the largest valid fillet"
                f" radius"
            ) from err

        self.copy_attributes_to(new_shape, ["wrapped", "_NodeMixin__children"])
        return new_shape._made_by(
            ShapeHistory.from_algorithm(
                fillet_builder, [self.wrapped], new_shape.wrapped
            )
        )

    def hollow(
        self,
        faces: Iterable[Face] | None,
        thickness: float,
        tolerance: float = 0.0001,
        kind: Kind = Kind.ARC,
    ) -> Solid:
        """Hollow

        Return the outer shelled solid of self.

        Args:
            faces (Optional[Iterable[Face]]): faces to be removed,
            which must be part of the solid. Can be an empty list.
            thickness (float): shell thickness - positive shells outwards, negative
                shells inwards.
            tolerance (float, optional): modelling tolerance of the method. Defaults to 0.0001.
            kind (Kind, optional): intersection type. Defaults to Kind.ARC.

        Raises:
            ValueError: Kind.TANGENT not supported
            RuntimeError: the kernel could not build the shell

        Returns:
            Solid: A hollow solid.
        """
        faces = list(faces) if faces else []
        if kind == Kind.TANGENT:
            raise ValueError("Kind.TANGENT not supported")

        kind_dict = {
            Kind.ARC: GeomAbs_JoinType.GeomAbs_Arc,
            Kind.INTERSECTION: GeomAbs_JoinType.GeomAbs_Intersection,
        }

        occ_faces_list = NCollection_List[TopoDS_Shape]()
        for face in faces:
            occ_faces_list.Append(face.wrapped)

        shell_builder = BRepOffsetAPI_MakeThickSolid()
        shell_builder.MakeThickSolidByJoin(
            self.wrapped,
            occ_faces_list,
            thickness,
            tolerance,
            Intersection=True,
            Join=kind_dict[kind],
        )
        shell_builder.Build()
        shell_shape = shell_builder.Shape()
        # The kernel can report success and still hand back a null shape, and
        # any method on a null shape is a segfault
        if shell_shape.IsNull():
            raise RuntimeError(
                "hollow Error, an alternative kind may resolve this error"
            )

        if faces:
            return_value = self.__class__.cast(shell_shape)

        else:  # if no faces provided a watertight solid will be constructed
            shell1 = self.__class__.cast(shell_shape).shells()[0].wrapped
            shell2 = self.shells()[0].wrapped  # pylint: disable=no-member

            # s1 can be outer or inner shell depending on the thickness sign
            if thickness > 0:
                sol = BRepBuilderAPI_MakeSolid(shell1, shell2)
            else:
                sol = BRepBuilderAPI_MakeSolid(shell2, shell1)

            # fix needed for the orientations
            return_value = self.__class__.cast(sol.Shape()).fix()

        self.copy_attributes_to(return_value, ["wrapped", "_NodeMixin__children"])
        return return_value

    def _intersect(
        self,
        other: Shape | Vector | Location | Axis | Plane,
        tolerance: float = 1e-6,
        include_touched: bool = False,
    ) -> ShapeList | None:
        """Single-object intersection for Solid.

        Returns same-dimension overlap or crossing geometry:
        - Solid + Solid → Solid (volume overlap)
        - Solid + Face → Face (portion in/on solid)
        - Solid + Edge → Edge (portion through solid)

        Args:
            other: Shape or geometry object to intersect with
            tolerance: tolerance for intersection detection
            include_touched: if True, include boundary contacts
                (shapes touching the solid's surface without penetrating)
        """
        # Convert geometry objects to shapes
        other = Shape.as_shape(other)

        def filter_redundant_touches(items: ShapeList) -> ShapeList:
            """Remove vertices/edges that lie on higher-dimensional results."""
            edges = [r for r in items if isinstance(r, Edge)]
            faces = [r for r in items if isinstance(r, Face)]
            solids = [r for r in items if isinstance(r, Solid)]
            return ShapeList(
                r
                for r in items
                if not (
                    isinstance(r, Vertex)
                    and (
                        any(e.distance_to(r) <= tolerance for e in edges)
                        or any(f.distance_to(r) <= tolerance for f in faces)
                        or any(
                            sf.distance_to(r) <= tolerance
                            for s in solids
                            for sf in s.faces()
                        )
                    )
                )
                and not (
                    isinstance(r, Edge)
                    and any(f.distance_to(r.center()) <= tolerance for f in faces)
                )
            )

        results: ShapeList = ShapeList()

        # Trim infinite edges before OCCT operations
        if isinstance(other, Edge) and other.is_infinite:
            bbox = self.bounding_box(optimal=False)
            other = other.trim_infinite(
                bbox.diagonal + (other.center() - bbox.center()).length
            )

        # Solid + Solid/Face/Shell/Edge/Wire: use Common
        if isinstance(other, (Solid, Face, Shell, Edge, Wire)):
            intersection = self._bool_op_list((self,), (other,), BRepAlgoAPI_Common())
            results.extend(intersection.expand())
        # Solid + Vertex: point containment check
        elif isinstance(other, Vertex):
            if self.is_inside(Vector(other), tolerance):
                results.append(other)

        # Delegate to higher-order shapes (Compound)
        # Don't pass include_touched - outer caller handles touches
        else:
            result = other._intersect(self, tolerance, include_touched=False)
            if result:
                results.extend(result)

        # Add boundary contacts if requested (only Solid has touch method)
        if include_touched and isinstance(self, Solid):
            results.extend(self.touch(other, tolerance))
            results = filter_redundant_touches(ShapeList(dict.fromkeys(results)))

        return results if results else None

    def is_inside(self, point: VectorLike, tolerance: float = 1.0e-6) -> bool:
        """Returns whether or not the point is inside a solid or compound
        object within the specified tolerance.

        Args:
          point: tuple or Vector representing 3D point to be tested
          tolerance: tolerance for inside determination, default=1.0e-6
          point: VectorLike:
          tolerance: float:  (Default value = 1.0e-6)

        Returns:
          bool indicating whether or not point is within solid

        """
        solid_classifier = BRepClass3d_SolidClassifier(self.wrapped)
        solid_classifier.Perform(gp_Pnt(*Vector(point)), tolerance)

        return solid_classifier.State() == ta.TopAbs_IN or solid_classifier.IsOnAFace()

    def max_fillet(
        self,
        edge_list: Iterable[Edge],
        tolerance=0.1,
        max_iterations: int = 10,
    ) -> float:
        """Find Maximum Fillet Size

        Find the largest fillet radius for the given Shape and edges with a
        recursive binary search.

        Example:

              max_fillet_radius = my_shape.max_fillet(shape_edges)
              max_fillet_radius = my_shape.max_fillet(shape_edges, tolerance=0.5, max_iterations=8)

        Args:
            edge_list (Iterable[Edge]): a sequence of Edge objects, which must belong to this solid
            tolerance (float, optional): maximum error from actual value. Defaults to 0.1.
            max_iterations (int, optional): maximum number of recursive iterations. Defaults to 10.

        Raises:
            RuntimeError: failed to find the max value
            ValueError: the provided Shape is invalid

        Returns:
            float: maximum fillet radius
        """

        def __max_fillet(window_min: float, window_max: float, current_iteration: int):
            window_mid = (window_min + window_max) / 2

            if current_iteration == max_iterations:
                raise RuntimeError(
                    f"Failed to find the max value within {tolerance} in {max_iterations}"
                )

            fillet_builder = BRepFilletAPI_MakeFillet(self.wrapped)

            for native_edge in native_edges:
                fillet_builder.Add(window_mid, native_edge)

            # Do these numbers work? - if not try with the smaller window
            try:
                new_shape = self._make_3d_result(fillet_builder.Shape())
                if not new_shape.is_valid:
                    # raise fillet_exception
                    raise Standard_Failure
            # except fillet_exception:
            except (Standard_Failure, StdFail_NotDone):
                return __max_fillet(window_min, window_mid, current_iteration + 1)

            # These numbers work, are they close enough? - if not try larger window
            if window_mid - window_min <= tolerance:
                return_value = window_mid
            else:
                return_value = __max_fillet(
                    window_mid, window_max, current_iteration + 1
                )
            return return_value

        if not self.is_valid:
            raise ValueError("Invalid Shape")

        native_edges = [e.wrapped for e in edge_list]

        # Unfortunately, MacOS doesn't support the StdFail_NotDone exception so platform
        # specific exceptions are required.
        # if platform.system() == "Darwin":
        #     fillet_exception = Standard_Failure
        # else:
        #     fillet_exception = StdFail_NotDone

        max_radius = __max_fillet(0.0, 2 * self.bounding_box().diagonal, 0)

        return max_radius

    def offset_3d(
        self,
        openings: Iterable[Face] | None,
        thickness: float,
        tolerance: float = 0.0001,
        kind: Kind = Kind.ARC,
    ) -> Solid:
        """Shell

        Make an offset solid of self.

        Args:
            openings (Optional[Iterable[Face]]): faces to be removed,
                which must be part of the solid. Can be an empty list.
            thickness (float): offset amount - positive offset outwards, negative inwards
            tolerance (float, optional): modelling tolerance of the method. Defaults to 0.0001.
            kind (Kind, optional): intersection type. Defaults to Kind.ARC.

        Raises:
            ValueError: Kind.TANGENT not supported
            RuntimeError: the kernel could not build the offset

        Returns:
            Solid: A shelled solid.
        """
        openings = list(openings) if openings else []
        if kind == Kind.TANGENT:
            raise ValueError("Kind.TANGENT not supported")

        kind_dict = {
            Kind.ARC: GeomAbs_JoinType.GeomAbs_Arc,
            Kind.INTERSECTION: GeomAbs_JoinType.GeomAbs_Intersection,
            Kind.TANGENT: GeomAbs_JoinType.GeomAbs_Tangent,
        }

        occ_faces_list = NCollection_List[TopoDS_Shape]()
        for face in openings:
            occ_faces_list.Append(face.wrapped)

        offset_builder = BRepOffsetAPI_MakeThickSolid()
        offset_builder.MakeThickSolidByJoin(
            self.wrapped,
            occ_faces_list,
            thickness,
            tolerance,
            Intersection=True,
            RemoveIntEdges=True,
            Join=kind_dict[kind],
        )
        offset_builder.Build()

        try:
            offset_occt_solid = offset_builder.Shape()
        except (StdFail_NotDone, Standard_Failure) as err:
            raise RuntimeError(
                "offset Error, an alternative kind may resolve this error"
            ) from err
        # The kernel can report success and still hand back a null shape, and
        # any method on a null shape is a segfault
        if offset_occt_solid.IsNull():
            raise RuntimeError(
                "offset Error, an alternative kind may resolve this error"
            )

        if offset_occt_solid.ShapeType() == ta.TopAbs_SOLID:
            offset_occt_solid = _forward_solid(TopoDS.Solid(offset_occt_solid))
        offset_solid = self.__class__.cast(offset_occt_solid)
        assert not offset_solid.is_empty

        # The Solid can be inverted, if so reverse
        if offset_solid.volume < 0:
            offset_solid.wrapped.Reverse()

        self.copy_attributes_to(offset_solid, ["wrapped", "_NodeMixin__children"])
        return offset_solid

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


def _fillet_failure_details(
    fillet_builder: BRepFilletAPI_MakeFillet, native_edges: list[TopoDS_Edge]
) -> str:
    """Describe faulty contours in terms of the caller's selected edges."""
    reasons = {
        ChFiDS_ErrorStatus.ChFiDS_WalkingFailure: "walking failure",
        ChFiDS_ErrorStatus.ChFiDS_StartsolFailure: "no starting solution",
        ChFiDS_ErrorStatus.ChFiDS_TwistedSurface: "twisted surface",
    }
    faulty_edges: dict[str, set[Edge]] = {}
    for i in range(1, fillet_builder.NbFaultyContours() + 1):
        contour = fillet_builder.FaultyContour(i)
        # A faulty stripe past NbContours() can lack a spine, and OCCT dereferences
        # it unchecked in StripeStatus() and Edge(), crashing the interpreter
        if not 1 <= contour <= fillet_builder.NbContours():
            continue
        reason = reasons.get(fillet_builder.StripeStatus(contour), "error")
        faulty_edges.setdefault(reason, set()).update(
            Edge(fillet_builder.Edge(contour, j))
            for j in range(1, fillet_builder.NbEdges(contour) + 1)
        )
    if not faulty_edges:
        return ""

    selected_edges = [Edge(edge) for edge in native_edges]
    rejected_indices: set[int] = set()
    groups = []
    for reason, edges in faulty_edges.items():
        entries = []
        for i, edge in enumerate(selected_edges):
            if edge in edges:
                rejected_indices.add(i)
                entries.append(f"[{i}] at {edge.center():.6g}")
        tangent_count = len(edges.difference(selected_edges))
        if tangent_count:
            noun = "edge" if tangent_count == 1 else "edges"
            entries.append(f"{tangent_count} additional tangent {noun}")
        groups.append(f"{reason}: {', '.join(entries)}")
    return (
        f" on {len(rejected_indices)} of {len(native_edges)} edges "
        f"({'; '.join(groups)})"
    )


def _check_sweep_profile(profile: Wire) -> None:
    """Refuse a sweep profile that has a degenerate edge

    A degenerate edge is a side of a surface collapsed to a point, at the pole
    of a sphere face or the apex of a cone face. The kernel's pipe builder
    cannot sweep a wire that holds one: depending on the face and the kind of
    sweep it raises an error that says nothing useful, never returns, or
    crashes the interpreter.

    Raises:
        ValueError: profile has a degenerate edge
    """
    explorer = TopExp_Explorer(profile.wrapped, ta.TopAbs_EDGE)
    while explorer.More():
        if BRep_Tool.Degenerated_s(TopoDS.Edge(explorer.Current())):
            raise ValueError(
                "A sweep profile can't have a degenerate edge, as the boundary "
                "of a sphere or cone face has at its pole or apex. Sweep a "
                "planar profile."
            )
        explorer.Next()


def _forward_solid(solid: TopoDS_Solid) -> TopoDS_Solid:
    """The same solid with FORWARD flags on itself and its shells.

    ``BRepOffsetAPI_MakeThickSolid`` can return a solid whose faces point
    inward under a REVERSED flag on the solid. Everything that composes
    orientations along the topology accepts it: the volume is positive and
    ``BRepCheck`` is satisfied. ``BRepFilletAPI_MakeFillet`` does not compose
    the solid's flag, sees an inside-out solid, and builds an inside-out
    result. Rebuilding the solid FORWARD, with every face carrying the
    orientation it had in effect, keeps the geometry and removes the flag.
    """
    shells = TopoDS_Iterator(solid, True, True)
    flags = [solid.Orientation()]
    while shells.More():
        flags.append(shells.Value().Orientation())
        shells.Next()
    if all(flag == ta.TopAbs_FORWARD for flag in flags):
        return solid

    builder = BRep_Builder()
    forward = TopoDS_Solid()
    builder.MakeSolid(forward)
    shells = TopoDS_Iterator(solid, True, True)  # orientations composed
    while shells.More():
        shell = TopoDS_Shell()
        builder.MakeShell(shell)
        faces = TopoDS_Iterator(shells.Value(), True, True)
        while faces.More():
            builder.Add(shell, faces.Value())
            faces.Next()
        builder.Add(forward, shell)
        shells.Next()
    return forward


class Solid(Mixin3D[TopoDS_Solid]):
    """A Solid in build123d represents a three-dimensional solid geometry
    in a topological structure. A solid is a closed and bounded volume, enclosing
    a region in 3D space. It comprises faces, edges, and vertices connected in a
    well-defined manner. Solid modeling operations, such as Boolean
    operations (union, intersection, and difference), are often performed on
    Solid objects to create or modify complex geometries."""

    build123d_type: ClassVar[str] = "Solid"
    order = 3.0
    # ---- Constructor ----

    def __init__(
        self,
        obj: TopoDS_Solid | Shell | None = None,
        label: str = "",
        color: Color | None = None,
        material: FinishedMaterial | None = None,
        joints: dict[str, Joint] | None = None,
        parent: Compound | None = None,
    ):
        """Build a solid from an OCCT TopoDS_Shape/TopoDS_Solid

        Args:
            obj (TopoDS_Shape | Shell, optional): OCCT Solid or Shell. A Shell
                must be closed, as a solid is the region it encloses.
            label (str, optional): Defaults to ''.
            color (Color, optional): Defaults to None.
            material (str, optional): tag for external tools. Defaults to ''.
            joints (dict[str, Joint], optional): names joints. Defaults to None.
            parent (Compound, optional): assembly parent. Defaults to None.

        Raises:
            ValueError: the Shell is not closed
        """

        if isinstance(obj, Shell):
            obj = Solid._make_solid(obj)

        super().__init__(
            obj=obj,
            # label="" if label is None else label,
            label=label,
            color=color,
            parent=parent,
        )
        self.material = material
        self.joints = JointDict(self, joints)

    # ---- Properties ----

    @property
    def volume(self) -> float:
        """volume - the volume of this Solid"""
        # For backward compatibility, material does not set density of GProp_GProps
        # hence density == 1, and OCCT mass == volume
        return self.compute_volume()

    def mass(self, mass_unit: Unit = Unit.G, length_unit: Unit = Unit.MM) -> float:
        """mass - the mass of this Solid"""
        return self.compute_mass(mass_unit, length_unit)

    # ---- Instance Methods ----

    def touch(
        self,
        other: Shape,
        tolerance: float = 1e-6,
        found_solids: ShapeList | None = None,
    ) -> ShapeList[Vertex | Edge | Face]:
        """Find where this Solid's boundary contacts another shape.

        Returns geometry where boundaries contact without interior overlap:
        - Solid + Solid → Face + Edge + Vertex (all boundary contacts)
        - Solid + Face/Shell → Face + Edge + Vertex (boundary contacts)
        - Solid + Edge/Wire → Vertex (edge endpoints on solid boundary)
        - Solid + Vertex → Vertex if on boundary
        - Solid + Compound → distributes over compound elements

        Args:
            other: Shape to check boundary contacts with
            tolerance: tolerance for contact detection
            found_solids: pre-found intersection solids to filter against

        Returns:
            ShapeList of boundary contact geometry (empty if no contact)
        """

        # Helper functions for common geometric checks (for readability)
        # Single shape versions for checking against one shapes
        def vertex_on_edge(v: Vertex, e: Edge) -> bool:
            return v.distance_to(e) <= tolerance

        def vertex_on_face(v: Vertex, f: Face) -> bool:
            return v.distance_to(f) <= tolerance

        def edge_on_face(e: Edge, f: Face) -> bool:
            # Can't use distance_to (e.g. normal vector would match), need Common
            return bool(self._bool_op_list((e,), (f,), BRepAlgoAPI_Common()))

        # Multi shape versions for checking against multiple shapes
        def vertex_on_edges(v: Vertex, edges: Iterable[Edge]) -> bool:
            return any(vertex_on_edge(v, e) for e in edges)

        def vertex_on_faces(v: Vertex, faces: Iterable[Face]) -> bool:
            return any(vertex_on_face(v, f) for f in faces)

        def edge_on_faces(e: Edge, faces: Iterable[Face]) -> bool:
            return any(edge_on_face(e, f) for f in faces)

        def face_point_normal(face: Face, u: float, v: float) -> tuple[Vector, Vector]:
            """Get both position and normal at UV coordinates.
            Args
                u (float): the horizontal coordinate in the parameter space of the Face,
                    between 0.0 and 1.0
                v (float): the vertical coordinate in the parameter space of the Face,
                    between 0.0 and 1.0
            Returns:
                tuple[Vector, Vector]: [point on Face, normal at point]
            """
            u0, u1, v0, v1 = face._uv_bounds()
            u_val = u0 + u * (u1 - u0)
            v_val = v0 + v * (v1 - v0)
            gp_pnt = gp_Pnt()
            gp_norm = gp_Vec()
            BRepGProp_Face(face.wrapped).Normal(u_val, v_val, gp_pnt, gp_norm)
            return Vector(gp_pnt), Vector(gp_norm)

        def faces_equal(f1: Face, f2: Face, grid_size: int = 4) -> bool:
            """Check if two faces are geometrically equal.

            Face == uses topological equality (same OCC object), but we need
            geometric equality. For performance reasons apply a heuristic
            approach: Compare a grid of UV sample points, checking both position and
            normal direction match within tolerance.
            """
            # Early reject: bounding box check
            bb1 = f1.bounding_box(optimal=False)
            bb2 = f2.bounding_box(optimal=False)
            if not bb1.intersects(bb2, tolerance):
                return False

            # Compare grid_size x grid_size grid of points in UV space
            for i in range(grid_size):
                u = i / (grid_size - 1)
                for j in range(grid_size):
                    v = j / (grid_size - 1)
                    pos1, norm1 = face_point_normal(f1, u, v)
                    pos2, norm2 = face_point_normal(f2, u, v)
                    if (pos1 - pos2).length > tolerance or abs(norm1.dot(norm2)) < 0.99:
                        return False
            return True

        def is_duplicate(shape: Shape, existing: Iterable[Shape]) -> bool:
            if isinstance(shape, Vertex):
                return any(
                    isinstance(v, Vertex) and Vector(shape) == Vector(v)
                    for v in existing
                )
            if isinstance(shape, Edge):
                return any(
                    isinstance(e, Edge) and shape.geom_equal(e, tolerance)
                    for e in existing
                )
            if isinstance(shape, Face):
                # Heuristic approach
                return any(
                    isinstance(f, Face) and faces_equal(shape, f) for f in existing
                )
            return False

        results: ShapeList = ShapeList()

        if isinstance(other, (Solid, Face, Shell)):
            # Unified handling: iterate over face pairs
            # For Solid+Solid: get intersection solids to filter results that bound them
            intersect_faces = []
            if isinstance(other, Solid):
                if found_solids is None:
                    found_solids = ShapeList(
                        self._intersect(other, tolerance, include_touched=False) or []
                    )
                intersect_faces = [f for s in found_solids for f in s.faces()]

            # Pre-calculate bounding boxes for early rejection
            self_faces = [(f, f.bounding_box(optimal=False)) for f in self.faces()]
            other_faces = [(f, f.bounding_box(optimal=False)) for f in other.faces()]

            # First pass: collect touch/intersect results from face pairs,
            # filtering against intersection solid faces
            raw_results: ShapeList = ShapeList()
            for sf, sf_bb in self_faces:
                for of, of_bb in other_faces:
                    if not sf_bb.intersects(of_bb, tolerance):
                        continue

                    # Process touch first (cheap), then intersect (expensive)
                    # Face touch gives tangent vertices
                    for r in sf.touch(of, tolerance=tolerance):
                        if not is_duplicate(r, raw_results) and not vertex_on_faces(
                            r, intersect_faces
                        ):
                            raw_results.append(r)

                    # Face intersect gives shared faces/edges (touch handled above)
                    for r in sf.intersect(of, tolerance=tolerance) or []:
                        if not is_duplicate(r, raw_results) and not edge_on_faces(
                            r, intersect_faces
                        ):
                            raw_results.append(r)

            # Second pass: filter lower-dimensional results against higher-dimensional
            all_faces = [f for f in raw_results if isinstance(f, Face)]
            all_edges = [e for e in raw_results if isinstance(e, Edge)]

            def is_maximal_touch_result(shape: Shape) -> bool:
                """Return True if shape isn't contained by a higher-dimensional result."""
                if isinstance(shape, Face):
                    return True
                if isinstance(shape, Edge):
                    return not edge_on_faces(shape, all_faces)
                if isinstance(shape, Vertex):
                    return not vertex_on_faces(
                        shape, all_faces
                    ) and not vertex_on_edges(shape, all_edges)
                return False

            for r in raw_results:
                if is_maximal_touch_result(r):
                    results.append(r)

        elif isinstance(other, (Edge, Wire)):
            # Solid + Edge: find where edge endpoints touch solid boundary
            # Pre-calculate bounding boxes (optimal=False for speed, used for filtering)
            self_faces = [(f, f.bounding_box(optimal=False)) for f in self.faces()]
            other_bb = other.bounding_box(optimal=False)

            for ov in other.vertices():
                for sf, _ in self_faces:
                    if vertex_on_face(ov, sf):
                        results.append(ov)
                        break

            # Use BRepExtrema to find all tangent contacts (edge tangent to surface)
            for sf, sf_bb in self_faces:
                if not sf_bb.intersects(other_bb, tolerance):
                    continue
                extrema = BRepExtrema_DistShapeShape(sf.wrapped, other.wrapped)
                if not extrema.IsDone() or extrema.Value() > tolerance:
                    continue
                for i in range(1, extrema.NbSolution() + 1):
                    pnt1 = extrema.PointOnShape1(i)
                    pnt2 = extrema.PointOnShape2(i)
                    if pnt1.Distance(pnt2) > tolerance:
                        continue
                    new_vertex = Vertex(pnt1.X(), pnt1.Y(), pnt1.Z())
                    if not is_duplicate(new_vertex, results):
                        results.append(new_vertex)

        elif isinstance(other, Vertex):
            # Solid + Vertex: check if vertex is on boundary
            for sf in self.faces():
                if vertex_on_face(other, sf):
                    results.append(other)
                    break

        # Delegate to other shapes (Compound iterates, others return empty)
        else:
            results.extend(other.touch(self, tolerance))

        # Remove duplicates using Shape's __hash__ and __eq__
        return ShapeList(dict.fromkeys(results))

    # ---- Class Methods ----

    @classmethod
    def _make_solid(cls, shell: Shell) -> TopoDS_Solid:
        """Create a Solid object from the surface shell"""
        if shell and not shell.is_manifold:
            raise ValueError(
                "the shell is not closed, so it does not enclose a solid: "
                "check shell.is_manifold"
            )
        return ShapeFix_Solid().SolidFromShell(shell.wrapped)

    @classmethod
    def extrude(cls, obj: Face, direction: VectorLike) -> Solid:
        """extrude

        Extrude a Face into a Solid.

        Args:
            direction (VectorLike): direction and magnitude of extrusion

        Raises:
            ValueError: Unsupported class
            RuntimeError: Generated invalid result

        Returns:
            Edge: extruded shape
        """
        return Solid(TopoDS.Solid(_extrude_topods_shape(obj.wrapped, direction)))

    @classmethod
    def extrude_linear_with_rotation(
        cls,
        section: Face | Wire,
        center: VectorLike,
        normal: VectorLike,
        angle: float,
        inner_wires: list[Wire] | None = None,
        tolerance: float = TOLERANCE,
    ) -> Solid:
        """Extrude with Rotation

        Creates a 'twisted prism' by extruding, while simultaneously rotating around the
        extrusion vector.

        Args:
            section (Union[Face,Wire]): cross section
            center (VectorLike): the center point about which to rotate
            normal (VectorLike): a vector along which to extrude the wires
            angle (float): the angle to rotate through while extruding
            inner_wires (list[Wire], optional): holes - only used if section is of type Wire.
                Defaults to None.
            tolerance (float, optional): how closely the twisted surface follows
                the true twist. Defaults to TOLERANCE.

        Returns:
            Solid: extruded object
        """
        # Though the signature may appear to be similar enough to extrude to merit
        # combining them, the construction methods used here are different enough that they
        # should be separate.

        # At a high level, the steps followed are:
        # (1) accept a set of wires
        # (2) create another set of wires like this one, but which are transformed and rotated
        # (3) create a ruledSurface between the sets of wires
        # (4) create a shell and compute the resulting object

        inner_wires = inner_wires if inner_wires else []
        center = Vector(center)
        normal = Vector(normal)

        def extrude_aux_spine(
            wire: TopoDS_Wire, spine: TopoDS_Wire, aux_spine: TopoDS_Wire
        ) -> TopoDS_Shape:
            """Helper function"""
            extrude_builder = BRepOffsetAPI_MakePipeShell(spine)
            extrude_builder.SetMode(aux_spine, False)  # auxiliary spine
            extrude_builder.SetTolerance(tolerance, tolerance, 1e-2)
            extrude_builder.Add(wire)
            extrude_builder.Build()
            extrude_builder.MakeSolid()
            return extrude_builder.Shape()

        if isinstance(section, Face):
            outer_wire = section.outer_wire()
            inner_wires = section.inner_wires()
        else:
            outer_wire = section
        for wire in [outer_wire] + inner_wires:
            _check_sweep_profile(wire)

        # make straight spine
        straight_spine_e = Edge.make_line(center, center.add(normal))
        straight_spine_wires = Wire.combine([straight_spine_e])
        straight_spine_w = straight_spine_wires[0].wrapped  # pylint: disable=no-member

        # make an auxiliary spine
        pitch = 360.0 / angle * normal.length
        aux_spine_w = Wire(
            [Edge.make_helix(pitch, normal.length, 1, center=center, normal=normal)]
        ).wrapped

        # extrude the outer wire
        outer_solid = extrude_aux_spine(
            outer_wire.wrapped, straight_spine_w, aux_spine_w
        )

        # extrude inner wires
        inner_solids = [
            extrude_aux_spine(w.wrapped, straight_spine_w, aux_spine_w)
            for w in inner_wires
        ]

        # combine the inner solids into compound
        inner_comp = _make_topods_compound_from_shapes(inner_solids)

        # subtract from the outer solid
        difference = BRepAlgoAPI_Cut(outer_solid, inner_comp).Shape()

        # convert to a TopoDS_Solid - might be wrapped in a TopoDS_Compound
        try:
            result = TopoDS.Solid(difference)
        except Standard_TypeMismatch:
            result = TopoDS.Solid(
                unwrap_topods_compound(TopoDS.Compound(difference), True)
            )

        return Solid(result)

    @classmethod
    def extrude_taper(
        cls, profile: Face, direction: VectorLike, taper: float, flip_inner: bool = True
    ) -> Solid:
        """Extrude a cross section with a taper

        Extrude a cross section into a prismatic solid in the provided direction.

        Note that two different algorithms are used. If direction is along the
        profile normal and the sides of the extrusion are planes, cylinders or
        cones, the profile is extruded and a draft angle applied to its sides,
        which keeps them planes and cones. Otherwise, or if the draft cannot be
        built, a loft is created between the profile and the profile with a 2D
        offset set at the appropriate direction.

        Args:
            profile (Face): cross section
            direction (VectorLike): a vector along which to extrude the profile. The
                length of the vector controls the length of the extrusion.
            taper (float): taper angle in degrees. A positive angle narrows the
                extrusion as it moves away from the profile.
            flip_inner (bool, optional): outer and inner geometry have opposite tapers to
                allow for part extraction when injection molding. Defaults to True.

        Raises:
            RuntimeError: the tapered solid could not be built, as when the taper
                collapses the profile over the extrusion distance

        Returns:
            Solid: extruded cross section
        """
        direction = Vector(direction)
        pull = direction.normalized()
        profile_wires = [profile.outer_wire()] + profile.inner_wires()

        # Extrude the profile; its sides are the faces generated from its edges
        prism_builder = BRepPrimAPI_MakePrism(profile.wrapped, direction.wrapped)
        prism = prism_builder.Shape()
        side_faces: list[tuple[TopoDS_Face, float]] = []
        for i, wire in enumerate(profile_wires):
            angle = -taper if i > 0 and not flip_inner else taper
            for edge in wire.edges():
                for side in prism_builder.Generated(edge.wrapped):
                    side_faces.append((TopoDS.Face(side), angle))

        along_normal = abs(pull.dot(profile.normal_at())) > 1 - TOLERANCE
        draftable = {GeomType.PLANE, GeomType.CYLINDER, GeomType.CONE}
        new_solid: Solid | None = None
        if along_normal and all(
            Face(side).geom_type in draftable for side, _ in side_faces
        ):
            # Draft the sides about the plane of the profile, which keeps its size
            neutral_plane = gp_Pln(profile.center().to_pnt(), pull.to_dir())
            draft_builder = BRepOffsetAPI_DraftAngle(prism)
            try:
                for side, angle in side_faces:
                    draft_builder.Add(
                        side, pull.to_dir(), radians(angle), neutral_plane, True
                    )
                    if not draft_builder.AddDone():
                        raise Standard_Failure
                draft_builder.Build()
                if not draft_builder.IsDone():
                    raise Standard_Failure
                new_solid = Solid(TopoDS.Solid(draft_builder.Shape()))
            except (StdFail_NotDone, Standard_Failure):
                # The draft cannot build every taper that a loft can
                new_solid = None
            if new_solid is not None and not new_solid.is_valid:
                # The draft builds sides that run into each other, as when a
                # hole widens through a wall, without noticing that they do
                new_solid = None
            if new_solid is not None:
                new_solid._made_by(
                    ShapeHistory.from_algorithm(
                        prism_builder, [profile.wrapped], prism
                    ).merge(
                        ShapeHistory.from_algorithm(
                            draft_builder, [prism], new_solid.wrapped
                        )
                    )
                )

        if new_solid is None:
            # Determine the offset to get the taper
            offset_amt = -direction.length * tan(radians(taper))

            try:
                taper_wires = []
                for i, wire in enumerate(profile_wires):
                    flip = -1 if i > 0 and flip_inner else 1
                    local: Wire = Plane(profile).to_local_coords(wire)
                    local_taper = local.offset_2d(
                        flip * offset_amt, kind=Kind.INTERSECTION
                    )
                    taper_wire: Wire = Plane(profile).from_local_coords(local_taper)
                    taper_wire.move(Location(direction))
                    taper_wires.append(taper_wire)

                solids = [
                    Solid.loft([p, t]) for p, t in zip(profile_wires, taper_wires)
                ]
            except (RuntimeError, Standard_Failure) as err:
                raise RuntimeError(
                    f"Tapered extrusion of {taper} degrees over {direction.length} "
                    "could not be built. The taper may collapse the profile - "
                    "reduce the taper or the extrusion distance"
                ) from err
            if len(solids) > 1:
                complex_solid = solids[0].cut(*solids[1:])
                assert isinstance(complex_solid, Solid)  # Can't be a list
                new_solid = complex_solid
            else:
                new_solid = solids[0]

        return new_solid

    @classmethod
    def extrude_until(
        cls,
        profile: Face,
        target: Compound | Solid,
        direction: VectorLike,
        until: Until = Until.NEXT,
        taper: float = 0.0,
    ) -> Solid | Compound:
        """extrude_until

        Extrude `profile` in the provided `direction` until it encounters a
        bounding surface on the `target`. The termination surface is chosen
        according to the `until` option:

        * ``Until.NEXT`` — Extrude forward until the first intersecting surface.
        * ``Until.LAST`` — Extrude forward through all intersections, stopping at
          the farthest surface.
        * ``Until.PREVIOUS`` — Reverse the extrusion direction and stop at the
          first intersecting surface behind the profile.
        * ``Until.FIRST`` — Reverse the direction and stop at the farthest
          surface behind the profile.
        * ``Until.THROUGH_ALL`` — Extrude forward through all of the target,
          stopping where the target ends along the direction. The depth comes
          from the target, so a through cut stays through when the target
          changes size. A profile on the target with no material ahead of it,
          a sketch on a face facing out of the part, goes the other way, into
          the material, as a hole does.

        When ``Until.PREVIOUS`` or ``Until.FIRST`` are used, the extrusion
        direction is automatically inverted before execution.

        The surface reached is the nearest surface of the target along the
        direction from every point of the profile: the faces of the target,
        with the steps between the ones that look back at the profile closed
        by walls swept along the direction from their silhouette. So a profile
        that spans several heights of the target, the silhouette of a sphere
        with a box beside it for instance, stops at the nearest surface
        everywhere, and a profile inside the material stops where the
        extrusion leaves it. A sketch drawn on a face of the target extrudes
        into the material to the next surface within.

        With a ``taper`` the sides of the extrusion lean as they do for
        :meth:`Solid.extrude_taper`, and it is the tapered extrusion that is
        stopped by the target: one that widens stops at what its wider sides
        run into.

        Note:
            The bounding surface on the target must be large enough to
            completely cover the extruded profile at the contact region.
            Partial overlaps may yield open or invalid solids.

        Args:
            profile (Face): The face to extrude.
            target (Union[Compound, Solid]): The object that limits the extrusion.
            direction (VectorLike): Extrusion direction.
            until (Until, optional): Surface selection mode controlling which
                intersection to stop at. Defaults to ``Until.NEXT``.
            taper (float, optional): taper angle in degrees. A positive angle
                narrows the extrusion as it moves away from the profile.
                Defaults to 0.0.

        Raises:
            ValueError: If the provided profile does not intersect the target,
                or the target only touches the extrusion and no surface of it
                cuts the extrusion.
            RuntimeError: The tapered extrusion could not be built, as when the
                taper collapses the profile before it reaches the target.

        Returns:
            Solid | Compound: The extruded and limited solid. A profile that
            straddles a step in the target, part on a face and part inside the
            material, stops each part at its own surface, and the parts come
            back as a Compound when they do not join.
        """
        direction = Vector(direction)
        if until in [Until.PREVIOUS, Until.FIRST]:
            direction *= -1
            until = Until.NEXT if until == Until.PREVIOUS else Until.LAST

        if until == Until.THROUGH_ALL:
            return cls._extrusion_through_all(profile, target, direction, taper)

        # Extrude the profile far enough to pass right through the target
        reach = find_max_dimension([profile, target])
        if taper == 0:
            extrusion = Solid.extrude(profile, direction * reach)
        else:
            try:
                extrusion = Solid.extrude_taper(profile, direction * reach, taper)
            except RuntimeError:
                # The taper closes the profile before it is through the target.
                # A narrowing extrusion stays inside the straight one, so it
                # need go no deeper than the straight one does
                straight = cls.extrude_until(profile, target, direction, until)
                ahead = Plane(profile.center(), z_dir=direction)
                depth = 1.05 * ahead.to_local_coords(straight.bounding_box()).max.Z
                extrusion = Solid.extrude_taper(
                    profile, direction.normalized() * depth, taper
                )
            # The tapered extrusion's own base face is the one followed
            profile = extrusion.faces().sort_by(Axis(profile.center(), direction))[0]

        if until == Until.NEXT:
            return cls._extrusion_until_next(
                extrusion, profile, target, direction, reach
            )

        # LAST: seen from the far end of the extrusion, looking back toward the
        # profile, the last surface is the first one reached; what lies beyond
        # it is cut away
        far_face = extrusion.faces().sort_by(Axis(profile.center(), direction))[-1]
        beyond = cls._extrusion_until_next(
            extrusion, far_face, target, -direction, reach
        )
        solids = extrusion.cut(beyond).solids()
        if len(solids) != 1:  # pragma: no cover
            raise RuntimeError("Extrusion is not a single solid")
        return solids[0]

    @classmethod
    def _extrusion_through_all(
        cls,
        profile: Face,
        target: Compound | Solid,
        direction: Vector,
        taper: float,
    ) -> Solid:
        """``profile`` extruded along ``direction`` to the far end of ``target``.

        If no material of the target lies that way and the profile is on the
        target - a sketch on a face, facing out of the part - the extrusion
        goes the other way, into the material, as a hole does.
        """

        def through(along: Vector) -> Solid | None:
            # Far enough that every point of the profile reaches the far end
            # of the target, measured in a frame looking along the direction
            ahead = Plane(profile.center(), z_dir=along)
            target_end = ahead.to_local_coords(target).bounding_box(optimal=True).max.Z
            profile_start = (
                ahead.to_local_coords(profile).bounding_box(optimal=True).min.Z
            )
            length = target_end - profile_start
            if length <= TOLERANCE:
                return None
            vector = along.normalized() * length
            if taper == 0:
                extrusion = Solid.extrude(profile, vector)
            else:
                extrusion = Solid.extrude_taper(profile, vector, taper)
            # Touching the target is not going through it
            common = extrusion.intersect(target)
            if common is None or sum(s.volume for s in common.solids()) <= TOLERANCE:
                return None
            return extrusion

        extrusion = through(direction)
        if extrusion is None and profile.distance(target) <= TOLERANCE:
            extrusion = through(-direction)
        if extrusion is None:
            raise ValueError("No intersection: extrusion does not pass through target")
        return extrusion

    @classmethod
    def _extrusion_until_next(
        cls,
        extrusion: Solid,
        profile: Face,
        target: Compound | Solid,
        direction: Vector,
        reach: float,
    ) -> Solid | Compound:
        """The part of ``extrusion``, from its ``profile`` face along
        ``direction``, that lies before the first surface of ``target``"""
        # 1: The faces of the target, split where they turn away from the
        #    profile. Every one is a surface the extrusion may stop at: the
        #    ones looking back at the profile when it starts outside the
        #    target, the ones looking away when it starts inside the material.
        #    A face beyond the first surface only cuts what is discarded anyway
        viewer = Viewer.along(direction)
        split, _ = split_by_silhouette(target, viewer)
        # Only what lies ahead of the profile can stop the extrusion; a face
        # wholly behind it belongs to geometry the extrusion never meets, and
        # a wall swept from one of its edges would run through the profile
        ahead = Plane(profile.center(), z_dir=direction)
        faces = ShapeList(
            face
            for face in split.faces()
            if ahead.to_local_coords(face.bounding_box()).max.Z > -TOLERANCE
        )
        facing = front_facing(faces, viewer)

        # 2: Where a face looking back at the profile ends and the surface
        #    steps to another depth, a wall swept along the direction from the
        #    edge closes the step. Every edge owned by one such face is such an
        #    edge, a seam excepted
        edge_face_map = NCollection_IndexedDataMap[
            TopoDS_Shape, NCollection_List[TopoDS_Shape], TopTools_ShapeMapHasher
        ]()
        TopExp.MapShapesAndAncestors_s(
            _make_topods_compound_from_shapes([f.wrapped for f in facing]),
            ta.TopAbs_EDGE,
            ta.TopAbs_FACE,
            edge_face_map,
        )
        seams = [seam for face in facing for seam in face.seams]
        walls: list[Face] = []
        for i in range(1, edge_face_map.Extent() + 1):
            topods_edge = TopoDS.Edge(edge_face_map.FindKey(i))
            if edge_face_map.FindFromIndex(i).Size() != 1 or BRep_Tool.Degenerated_s(
                topods_edge
            ):
                continue
            edge = Edge(topods_edge)
            if any(edge.is_same(seam) for seam in seams):
                continue
            wall = Face.extrude(edge, direction * reach)
            if wall.area < TOLERANCE:  # an edge along the direction sweeps nothing
                continue
            clipped = wall.split(ahead, keep=Keep.TOP)  # the part ahead of the profile
            walls.extend(
                piece
                for piece in (clipped if isinstance(clipped, list) else [clipped])
                if piece
            )

        # 3: Split the extrusion by the faces, then the pieces by the walls.
        #    The walls run the whole way, so beyond the surface they cut the
        #    remainder into pieces, which doesn't matter: only the pieces
        #    holding the profile are wanted. Two passes, since a wall swept
        #    from an edge often lies in the plane of another target face, and
        #    the splitter fails when one pass is given coincident tools.
        #    The profile is the extrusion's own base face. A target edge lying
        #    in the profile's plane cuts it into sub-faces, so the profile is
        #    followed through the splits' records to know what it became.
        #    A piece without the profile is discarded whatever the walls would
        #    make of it, so it is left whole: the kernel can hand back the
        #    remainder beyond a free-form surface as a solid it then fails to
        #    split
        def holding(candidates: Iterable[Shape]) -> list[Shape]:
            """The candidates with a face the profile is, or became"""
            return [
                piece
                for piece in candidates
                if any(
                    face.wrapped.IsSame(base)
                    for face in piece.faces()
                    for base in base_faces
                )
            ]

        pieces = extrusion.split(list(faces), keep=Keep.ALL)
        base_faces = cls._became(pieces, [profile.wrapped])
        if walls:
            with_profile = holding(pieces)
            kept = {id(piece) for piece in with_profile}
            without = [piece for piece in pieces if id(piece) not in kept]
            cut = ShapeList(
                piece
                for whole in with_profile
                for piece in whole.split(walls, keep=Keep.ALL)
            )
            base_faces = cls._became(cut, base_faces)
            pieces = cut + ShapeList(without)

        # 4: The pieces to return are those holding the profile, or what it
        #    became. A target the extrusion never reaches leaves it in one
        #    piece; so does one that only touches it
        holders = holding(pieces)
        if len(pieces) == 1 and extrusion.distance(target) > TOLERANCE:
            raise ValueError("No intersection: extrusion does not contact target")
        if len(pieces) == 1 or not holders:
            raise ValueError(
                "the surface reached does not cut the extrusion - the profile "
                "lies in it, or only touches it"
            )
        if len(holders) == 1:
            return holders[0]
        # The profile straddles a step in the target, part on a face and part
        # inside the material beyond the face's end: each part stopped at its
        # own surface
        return holders[0].fuse(*holders[1:])

    @staticmethod
    def _became(
        pieces: Iterable[Shape], faces: list[TopoDS_Shape]
    ) -> list[TopoDS_Shape]:
        """What ``faces`` became in the split(s) that made ``pieces``: the
        sub-faces a split cut a face into, or the face itself when left whole"""
        records = {id(p._history): p._history for p in pieces if p._history is not None}
        became: list[TopoDS_Shape] = []
        for face in faces:
            modified = [
                sub for record in records.values() for sub in record.modified(face)
            ]
            became.extend(modified if modified else [face])
        return became

    @classmethod
    def from_bounding_box(cls, bbox: BoundBox | OrientedBoundBox) -> Solid:
        """A box of the same dimensions and location"""
        if isinstance(bbox, BoundBox):
            return Solid.make_box(*bbox.size).locate(Location(bbox.min))
        moved_plane: Plane = Plane(Location(-bbox.size / 2)).moved(bbox.location)
        return Solid.make_box(bbox.size.X, bbox.size.Y, bbox.size.Z, plane=moved_plane)

    @classmethod
    def make_box(
        cls, length: float, width: float, height: float, plane: Plane = Plane.XY
    ) -> Solid:
        """make box

        Make a box at the origin of plane extending in positive direction of each axis.

        Args:
            length (float):
            width (float):
            height (float):
            plane (Plane, optional): base plane. Defaults to Plane.XY.

        Returns:
            Solid: Box
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeBox(
                    plane.to_gp_ax2(),
                    length,
                    width,
                    height,
                ).Shape()
            )
        )

    @classmethod
    def make_cone(
        cls,
        base_radius: float,
        top_radius: float,
        height: float,
        plane: Plane = Plane.XY,
        angle: float = 360,
    ) -> Solid:
        """make cone

        Make a cone with given radii and height

        Args:
            base_radius (float):
            top_radius (float):
            height (float):
            plane (Plane): base plane. Defaults to Plane.XY.
            angle (float, optional): arc size. Defaults to 360.

        Returns:
            Solid: Full or partial cone
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeCone(
                    plane.to_gp_ax2(),
                    base_radius,
                    top_radius,
                    height,
                    angle * DEG2RAD,
                ).Shape()
            )
        )

    @classmethod
    def make_cylinder(
        cls,
        radius: float,
        height: float,
        plane: Plane = Plane.XY,
        angle: float = 360,
    ) -> Solid:
        """make cylinder

        Make a cylinder with a given radius and height with the base center on plane origin.

        Args:
            radius (float):
            height (float):
            plane (Plane): base plane. Defaults to Plane.XY.
            angle (float, optional): arc size. Defaults to 360.

        Returns:
            Solid: Full or partial cylinder
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeCylinder(
                    plane.to_gp_ax2(),
                    radius,
                    height,
                    angle * DEG2RAD,
                ).Shape()
            )
        )

    @classmethod
    def loft(cls, objs: Iterable[Vertex | Wire], ruled: bool = False) -> Solid:
        """loft

        Makes a loft from a list of wires and vertices. Vertices can appear only at the
        beginning or end of the list, but cannot appear consecutively within the list
        nor between wires.

        Args:
            objs (list[Vertex, Wire]): wire perimeters or vertices
            ruled (bool, optional): stepped or smooth. Defaults to False (smooth).

        Raises:
            ValueError: Too few wires

        Returns:
            Solid: Lofted object
        """
        return cls(TopoDS.Solid(_make_loft(objs, True, ruled)))

    @classmethod
    @deprecated("Solid.make_loft is deprecated; use Solid.loft instead.")
    def make_loft(cls, objs: Iterable[Vertex | Wire], ruled: bool = False) -> Solid:
        """make loft

        .. deprecated::
            Use :meth:`loft` instead.
        """
        return cls.loft(objs, ruled)

    @classmethod
    def make_sphere(
        cls,
        radius: float,
        plane: Plane = Plane.XY,
        angle1: float = -90,
        angle2: float = 90,
        angle3: float = 360,
    ) -> Solid:
        """Sphere

        Make a full or partial sphere - with a given radius center on the origin or plane.

        Args:
            radius (float):
            plane (Plane): base plane. Defaults to Plane.XY.
            angle1 (float, optional): Defaults to -90.
            angle2 (float, optional): Defaults to 90.
            angle3 (float, optional): Defaults to 360.

        Returns:
            Solid: sphere
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeSphere(
                    plane.to_gp_ax2(),
                    radius,
                    angle1 * DEG2RAD,
                    angle2 * DEG2RAD,
                    angle3 * DEG2RAD,
                ).Shape()
            )
        )

    @classmethod
    def make_torus(
        cls,
        major_radius: float,
        minor_radius: float,
        plane: Plane = Plane.XY,
        start_angle: float = 0,
        end_angle: float = 360,
        major_angle: float = 360,
    ) -> Solid:
        """make torus

        Make a torus with a given radii and angles

        Args:
            major_radius (float):
            minor_radius (float):
            plane (Plane): base plane. Defaults to Plane.XY.
            start_angle (float, optional): start major arc. Defaults to 0.
            end_angle (float, optional): end major arc. Defaults to 360.

        Returns:
            Solid: Full or partial torus
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeTorus(
                    plane.to_gp_ax2(),
                    major_radius,
                    minor_radius,
                    start_angle * DEG2RAD,
                    end_angle * DEG2RAD,
                    major_angle * DEG2RAD,
                ).Shape()
            )
        )

    @classmethod
    def make_wedge(
        cls,
        delta_x: float,
        delta_y: float,
        delta_z: float,
        min_x: float,
        min_z: float,
        max_x: float,
        max_z: float,
        plane: Plane = Plane.XY,
    ) -> Solid:
        """Make a wedge

        Args:
            delta_x (float):
            delta_y (float):
            delta_z (float):
            min_x (float):
            min_z (float):
            max_x (float):
            max_z (float):
            plane (Plane): base plane. Defaults to Plane.XY.

        Returns:
            Solid: wedge
        """
        return cls(
            TopoDS.Solid(
                BRepPrimAPI_MakeWedge(
                    plane.to_gp_ax2(),
                    delta_x,
                    delta_y,
                    delta_z,
                    min_x,
                    min_z,
                    max_x,
                    max_z,
                ).Solid()
            )
        )

    @classmethod
    def revolve(
        cls,
        section: Face | Wire,
        angle: float,
        axis: Axis,
        inner_wires: list[Wire] | None = None,
    ) -> Solid:
        """Revolve

        Revolve a cross section about the given Axis by the given angle.

        Args:
            section (Union[Face,Wire]): cross section
            angle (float): the angle to revolve through
            axis (Axis): rotation Axis
            inner_wires (list[Wire], optional): holes - only used if section is of type Wire.
                Defaults to [].

        Returns:
            Solid: the revolved cross section
        """
        inner_wires = inner_wires if inner_wires else []
        if isinstance(section, Wire):
            section_face = Face(section, inner_wires)
        else:
            section_face = section

        revol_builder = BRepPrimAPI_MakeRevol(
            section_face.wrapped,
            axis.wrapped,
            angle * DEG2RAD,
            True,
        )

        return cls(TopoDS.Solid(revol_builder.Shape()))

    @classmethod
    def sweep(
        cls,
        section: Face | Wire,
        path: Wire | Edge,
        *,
        inner_wires: list[Wire] | None = None,
        make_solid: bool = True,
        transition: Transition = Transition.TRANSFORMED,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
        is_frenet: bool | None = None,
        mode: Vector | Wire | Edge | None = None,
    ) -> Solid:
        """Sweep

        Sweep the given cross section into a prismatic solid along the provided path

        How the section is carried along the path is chosen by ``frame`` or by
        one of ``normal``, ``binormal``, ``support`` and ``guide``; only one
        of the four may be given.

        With SweepFrame.CORRECTED, the default, the orientation of the
        section is kept consistent from point to point, which gives the least
        twist. Unintuitively, when a section is swept along a helix this lets
        its orientation creep slowly as it follows the helix.

        With SweepFrame.FRENET the orientation of the section is taken from
        the local curvature and tangent of the path. This holds the section
        steady along a helix, as the curvature vector of a helix always points
        at its axis, but along other paths it can twist the shape strangely.
        See the Frenet Serret formulas
        http://en.wikipedia.org/wiki/Frenet%E2%80%93Serret_formulas.

        With SweepFrame.FIXED the section is carried without turning, so every
        section is parallel to the first. ``normal`` does the same after
        turning the section to face the given direction.

        ``binormal`` is a direction the section stays upright against while
        it turns to follow the path, as a rail does round a bend on level
        ground. ``support`` holds the section at a constant angle to a surface
        the path lies on, and ``guide`` turns the section towards a second
        curve.

        Args:
            section (Union[Face, Wire]): cross section to sweep
            path (Union[Wire, Edge]): sweep path
            inner_wires (list[Wire]): holes - only used if section is a wire
            make_solid (bool, optional): return Solid or Shell. Defaults to True.
            transition (Transition, optional): handling of profile orientation at C1 path
                discontinuities. Defaults to Transition.TRANSFORMED.
            frame (SweepFrame, optional): how the section is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): the direction every section faces;
                the section is turned to face it and then carried without
                turning. Defaults to None.
            binormal (VectorLike, optional): a direction the section stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the section keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the section turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.
            is_frenet (bool, optional): deprecated, to be removed in v1.0.0:
                use ``frame=SweepFrame.FRENET`` instead. Defaults to None.
            mode (Vector | Wire | Edge, optional): deprecated, to be removed
                in v1.0.0: give a direction as ``normal`` and a curve as
                ``guide`` instead. Defaults to None.

        Raises:
            ValueError: the section has a degenerate edge, as the boundary of a
                sphere or cone face has
            ValueError: more than one of normal, binormal, support and guide
                is given, or one is given with a frame it can't be combined with
            ValueError: the path doesn't lie on support
            TypeError: binormal is an Edge or Wire, which guide now takes

        Returns:
            Solid: the swept cross section
        """
        # pylint: disable=too-many-arguments
        if mode is not None:
            warnings.warn(
                "mode is deprecated and will be removed in v1.0.0; "
                "give a direction as normal and a curve as guide instead",
                DeprecationWarning,
                stacklevel=2,
            )
            if isinstance(mode, (Edge, Wire)):
                guide = mode
            else:
                normal = mode
        if is_frenet is not None:
            frame = _frame_for_is_frenet(
                is_frenet, frame, normal, binormal, support, guide
            )

        if isinstance(section, Face):
            outer_wire = section.outer_wire()
            inner_wires = section.inner_wires()
        else:
            outer_wire = section
            inner_wires = inner_wires if inner_wires else []

        shapes: list[Mixin3D[TopoDS_Shape]] = []
        for wire in [outer_wire] + inner_wires:
            _check_sweep_profile(wire)
            builder = BRepOffsetAPI_MakePipeShell(Wire(path).wrapped)

            rotate = _set_sweep_mode(
                builder, path, frame, normal, binormal, support, guide
            )

            builder.SetTransitionMode(Shape._transModeDict[transition])
            builder.SetTolerance(tolerance, tolerance, 1e-2)

            builder.Add(wire.wrapped, False, rotate)

            builder.Build()
            if make_solid:
                builder.MakeSolid()

            shapes.append(Mixin3D.cast(builder.Shape()))

        outer_shape, inner_shapes = shapes[0], shapes[1:]

        if inner_shapes:
            hollow_outer_shape = outer_shape.cut(*inner_shapes)
            assert isinstance(hollow_outer_shape, Solid)
            outer_shape = hollow_outer_shape

        # The kernel reports success for a sweep that folds over itself
        if make_solid and not outer_shape.is_valid:
            warnings.warn(
                "sweep created an invalid solid. A path with a sharp corner needs "
                "transition=Transition.RIGHT or Transition.ROUND, or a filleted "
                "path, and the section must be small enough to turn each corner.",
                stacklevel=2,
            )
        return outer_shape

    @classmethod
    def sweep_multi(
        cls,
        profiles: Iterable[Wire | Face],
        path: Wire | Edge,
        *,
        make_solid: bool = True,
        frame: SweepFrame = SweepFrame.CORRECTED,
        normal: VectorLike | None = None,
        binormal: VectorLike | None = None,
        support: Face | Shell | None = None,
        guide: Edge | Wire | None = None,
        tolerance: float = TOLERANCE,
        is_frenet: bool | None = None,
    ) -> Solid:
        """Multi section sweep

        Sweep through a sequence of profiles following a path.

        How the section is carried along the path is chosen by ``frame`` or by
        one of ``normal``, ``binormal``, ``support`` and ``guide``; only one
        of the four may be given.

        With SweepFrame.CORRECTED, the default, the orientation of the
        section is kept consistent from point to point, which gives the least
        twist. Unintuitively, when a section is swept along a helix this lets
        its orientation creep slowly as it follows the helix.

        With SweepFrame.FRENET the orientation of the section is taken from
        the local curvature and tangent of the path. This holds the section
        steady along a helix, as the curvature vector of a helix always points
        at its axis, but along other paths it can twist the shape strangely.
        See the Frenet Serret formulas
        http://en.wikipedia.org/wiki/Frenet%E2%80%93Serret_formulas.

        With SweepFrame.FIXED the section is carried without turning, so every
        section is parallel to the first. ``normal`` does the same after
        turning the section to face the given direction.

        ``binormal`` is a direction the section stays upright against while
        it turns to follow the path, as a rail does round a bend on level
        ground. ``support`` holds the section at a constant angle to a surface
        the path lies on, and ``guide`` turns the section towards a second
        curve.

        Args:
            profiles (Iterable[Union[Wire, Face]]): list of profiles
            path (Union[Wire, Edge]): The wire to sweep the face resulting from the wires over
            make_solid (bool, optional): Solid or Shell. Defaults to True.
            frame (SweepFrame, optional): how the section is carried along the
                path when none of ``normal``, ``binormal``, ``support`` and
                ``guide`` is given. Defaults to SweepFrame.CORRECTED.
            normal (VectorLike, optional): the direction every section faces;
                the section is turned to face it and then carried without
                turning. Defaults to None.
            binormal (VectorLike, optional): a direction the section stays
                upright against while it turns to follow the path.
                Defaults to None.
            support (Face | Shell, optional): a surface the path lies on, to
                whose normal the section keeps its angle. The path must be
                made of Edges of the support. Defaults to None.
            guide (Edge | Wire, optional): a second curve the section turns
                towards along the path. Defaults to None.
            tolerance (float, optional): how closely the swept surface follows
                the true sweep. Defaults to TOLERANCE.
            is_frenet (bool, optional): deprecated, to be removed in v1.0.0:
                use ``frame=SweepFrame.FRENET`` instead. Defaults to None.

        Returns:
            Solid: swept object
        """
        if is_frenet is not None:
            frame = _frame_for_is_frenet(
                is_frenet, frame, normal, binormal, support, guide
            )

        path_as_wire = Wire(path).wrapped

        builder = BRepOffsetAPI_MakePipeShell(path_as_wire)
        builder.SetTolerance(tolerance, tolerance, 1e-2)

        translate = False
        rotate = _set_sweep_mode(builder, path, frame, normal, binormal, support, guide)

        for profile in profiles:
            profile_wire = (
                profile if isinstance(profile, Wire) else profile.outer_wire()
            )
            _check_sweep_profile(profile_wire)
            builder.Add(profile_wire.wrapped, translate, rotate)

        builder.Build()

        if make_solid:
            builder.MakeSolid()

        swept = cls(TopoDS.Solid(builder.Shape()))
        # The kernel reports success for a sweep that folds over itself
        if make_solid and not swept.is_valid:
            warnings.warn(
                "sweep_multi created an invalid solid. The profiles may be too "
                "large for the curvature of the path or cross each other along it.",
                stacklevel=2,
            )
        return swept

    @classmethod
    def thicken(
        cls,
        surface: Face | Shell,
        depth: float,
        normal_override: VectorLike | None = None,
    ) -> Solid:
        """Thicken Face or Shell

        Create a solid from a potentially non planar face or shell by thickening along
        the normals.

        .. image:: /reference/assets/api/thickenFace.png

        Non-planar faces are thickened both towards and away from the center of the sphere.

        Args:
            surface (Face | Shell): object to thicken
            depth (float): Amount to thicken face(s), can be positive or negative.
            normal_override (Vector, optional): Face only. The normal_override vector can be
                used to indicate which way is 'up', potentially flipping the face normal
                direction such that many faces with different normals all go in the same
                direction (direction need only be +/- 90 degrees from the face normal).
                Defaults to None.

        Raises:
            RuntimeError: Opencascade internal failures

        Returns:
            Solid: The resulting Solid object
        """
        # Check to see if the normal needs to be flipped
        adjusted_depth = depth
        if isinstance(surface, Face) and normal_override is not None:
            surface_center = surface.center()
            surface_normal = surface.normal_at(surface_center).normalized()
            if surface_normal.dot(Vector(normal_override).normalized()) < 0:
                adjusted_depth = -depth

        offset_builder = BRepOffset_MakeOffset()
        offset_builder.Initialize(
            surface.wrapped,
            Offset=adjusted_depth,
            Tol=1.0e-5,
            Mode=BRepOffset_Skin,
            # BRepOffset_RectoVerso - which describes the offset of a given surface shell along both
            # sides of the surface but doesn't seem to work
            Intersection=True,
            SelfInter=False,
            Join=GeomAbs_Intersection,  # Could be GeomAbs_Arc,GeomAbs_Tangent,GeomAbs_Intersection
            Thickening=True,
            RemoveIntEdges=True,
        )
        offset_builder.MakeOffsetShape()
        try:
            thickened = offset_builder.Shape()
        except StdFail_NotDone as err:
            raise RuntimeError("Error applying thicken to given surface") from err
        # The kernel can report success and still hand back a null shape, and
        # any method on a null shape is a segfault
        if thickened.IsNull():
            raise RuntimeError("Error applying thicken to given surface")

        return Solid(TopoDS.Solid(thickened))

    def draft(self, faces: Iterable[Face], neutral_plane: Plane, angle: float) -> Solid:
        """Apply a draft angle to the given faces of the solid.

        Args:
            faces: Faces to which the draft should be applied.
            neutral_plane: Plane defining the neutral direction and position.
            angle: Draft angle in degrees.

        Returns:
            Solid with the specified draft angles applied.

        Raises:
            RuntimeError: If draft application fails on any face or during build.
        """
        valid_geom_types = {GeomType.PLANE, GeomType.CYLINDER, GeomType.CONE}
        for face in faces:
            if face.geom_type not in valid_geom_types:
                raise ValueError(
                    f"Face {face} has unsupported geometry type {face.geom_type.name}. "
                    "Only PLANAR, CYLINDRICAL, and CONICAL faces are supported."
                )

        draft_angle_builder = BRepOffsetAPI_DraftAngle(self.wrapped)

        for face in faces:
            draft_angle_builder.Add(
                face.wrapped,
                neutral_plane.z_dir.to_dir(),
                radians(angle),
                neutral_plane.wrapped,
                Flag=True,
            )
            if not draft_angle_builder.AddDone():
                raise DraftAngleError(
                    "Draft could not be added to a face.",
                    face=face,
                    problematic_shape=draft_angle_builder.ProblematicShape(),
                )

        try:
            draft_angle_builder.Build()
            result = Solid(TopoDS.Solid(draft_angle_builder.Shape()))
        except StdFail_NotDone as err:
            raise DraftAngleError(
                "Draft build failed on the given solid.",
                face=None,
                problematic_shape=draft_angle_builder.ProblematicShape(),
            ) from err
        self.copy_attributes_to(result, ["wrapped", "_NodeMixin__children"])
        return result._made_by(
            ShapeHistory.from_algorithm(
                draft_angle_builder, [self.wrapped], result.wrapped
            )
        )


class DraftAngleError(RuntimeError):
    """Solid.draft custom exception"""

    def __init__(self, message, face=None, problematic_shape=None):
        super().__init__(message)
        self.face = face
        self.problematic_shape = problematic_shape


Shape.register_shape_constructor(ta.TopAbs_SOLID, Solid)
