"""
build123d Common

name: build_common.py
by:   Gumyr
date: July 12th 2022

desc:
    This is a Python code defining a class hierarchy for building CAD
    models. The code defines an abstract base class Builder with three
    concrete subclasses BuildLine, BuildPart, and BuildSketch in separate
    modules.

    The Builder class has several methods for adding and retrieving
    geometric shapes such as vertices, edges, faces, and solids. It also
    has a method _add_to_pending for adding shapes to a pending list that
    will be integrated into the final model later. The class has a
    _get_context method for retrieving the current Builder instance and a
    validate_inputs method for validating input shapes.

    The code also defines a validate_inputs function that takes a Builder
    instance and validates the input shapes.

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

from __future__ import annotations

import contextvars
import copy as copy_module
import functools
import inspect
import logging
import sys
import warnings
from abc import ABC, ABCMeta, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field as dataclass_field
from itertools import product
from math import cos, pi, sqrt
from types import FrameType
from typing import Any, Generic, SupportsIndex, Type, TypeVar, cast, overload

from nanocct.Standard import Standard_ConstructionError
from typing_extensions import Self, deprecated

from bd_materials import FinishedMaterial, resolve as resolve_material

from build123d.build_enums import Align, Mode, Select

# Compatibility import, so that existing code can import constants from build_common
from build123d.build_constants import (  # pylint: disable=unused-import
    CM,
    FT,
    G,
    G_PER_LB,
    IN,
    KG,
    LB,
    M,
    MC,
    MM,
    THOU,
    UNITS_PER_KILOGRAM,
    UNITS_PER_METER,
)
from build123d.geometry import (
    Axis,
    Color,
    ColorLike,
    Location,
    Plane,
    Vector,
    VectorLike,
    to_align_offset,
)
from build123d.topology import (
    ShapeHistory,
    Compound,
    Curve,
    Edge,
    Face,
    Joint,
    JointDict,
    Part,
    Shape,
    ShapeList,
    Sketch,
    Solid,
    Vertex,
    Wire,
    tuplify,
)

# Create a build123d logger to distinguish these logs from application logs.
# If the user doesn't configure logging, all build123d logs will be discarded.
logging.getLogger("build123d").addHandler(logging.NullHandler())
logger = logging.getLogger("build123d")

# The recommended user log configuration is as follows:
# logging.basicConfig(
#     filename="myapp.log",
#     level=logging.INFO,
#     format="%(name)s-%(levelname)s %(asctime)s - [%(filename)s:%(lineno)s - \
#     %(funcName)20s() ] - %(message)s",
# )
# Where using %(name)s in the log format will distinguish between user and build123d library logs


def _is_point(obj):
    """Identify points as tuples or lists of numbers"""
    if isinstance(obj, tuple):
        return all(isinstance(item, (int, float)) for item in obj)
    return (
        isinstance(obj, list)
        and bool(obj)
        and all(
            isinstance(item, (int, float)) and not isinstance(item, bool)
            for item in obj
        )
    )


T = TypeVar("T", Any, list[Any])


def flatten_sequence(*obj: T, points: bool = False) -> ShapeList[Any]:
    """Convert a sequence of object potentially containing iterables into a flat list

    A tuple or list of numbers is a point and is kept whole.

    Args:
        obj: objects to flatten
        points (bool, optional): the objects are points, so a number on its own
            is an error. Defaults to False.

    Raises:
        ValueError: a number on its own where a point is required
    """

    flat_list: ShapeList[Any] = ShapeList()
    for item in obj:
        # Note: an Iterable can't be used here as it will match with Vector & Vertex
        # and break them into a list of floats. Iterators are safe to consume.
        if isinstance(item, (list, tuple, set, Iterator)) and not _is_point(item):
            flat_list.extend(flatten_sequence(*item, points=points))
        elif points and isinstance(item, (int, float)):
            raise ValueError(
                f"{item} is not a point, a point is a tuple or list of coordinates"
                f" such as ({item}, 0)"
            )
        else:
            flat_list.append(item)

    return flat_list


operations_apply_to = {
    "add": ["BuildPart", "BuildSketch", "BuildLine"],
    "insert": ["BuildPart", "BuildSketch", "BuildLine", "BuildSheet"],
    "bend": ["BuildSheet"],
    "bend_relief": ["BuildSheet"],
    "bounding_box": ["BuildPart", "BuildSketch", "BuildLine"],
    "chamfer": ["BuildPart", "BuildSketch", "BuildLine", "BuildSheet"],
    "corner_fill": ["BuildSheet"],
    "corner_relief": ["BuildSheet"],
    "draft": ["BuildPart"],
    "extrude": ["BuildPart"],
    "fillet": ["BuildPart", "BuildSketch", "BuildLine", "BuildSheet"],
    "flange": ["BuildSheet"],
    "full_round": ["BuildSketch"],
    "hem": ["BuildSheet"],
    "jog": ["BuildSheet"],
    "loft": ["BuildPart"],
    "make_brake_formed": ["BuildPart"],
    "make_face": ["BuildSketch"],
    "make_hull": ["BuildSketch"],
    "mirror": ["BuildPart", "BuildSketch", "BuildLine", "BuildSheet"],
    "miter": ["BuildSheet"],
    "offset": ["BuildPart", "BuildSketch", "BuildLine"],
    # project is deprecated in favour of project_to_plane and project_to_shape
    "project": ["BuildPart", "BuildSketch", "BuildLine"],
    "project_to_plane": ["BuildSketch", "BuildLine"],
    "project_to_shape": ["BuildPart"],
    "project_workplane": ["BuildPart"],
    "revolve": ["BuildPart"],
    "scale": ["BuildPart", "BuildSketch", "BuildLine"],
    "section": ["BuildPart"],
    "split": ["BuildPart", "BuildSketch", "BuildLine", "BuildSheet"],
    "sweep": ["BuildPart", "BuildSketch"],
    "thicken": ["BuildPart"],
    "unfold": ["BuildSheet"],
}

B = TypeVar("B", bound="Builder")
"""Builder type hint"""

ShapeT = TypeVar("ShapeT", bound=Shape)
"""Builder's are generic shape creators"""


def _normalize_placements(
    placements: Iterable[Face | Plane | Location],
) -> tuple[Location, ...]:
    """Convert Builder placement inputs to immutable Location values."""
    normalized: list[Location] = []
    for placement in flatten_sequence(*placements):
        if isinstance(placement, Location):
            normalized.append(placement)
        elif isinstance(placement, Plane):
            normalized.append(placement.location)
        elif isinstance(placement, Face):
            normalized.append(Plane(placement).location)
        else:
            raise ValueError(f"Builder does not accept placement {type(placement)}")
    return tuple(normalized) if normalized else (Location(),)


class Builder(ABC, Generic[ShapeT]):
    """Builder

    Base class for the build123d Builders.

    Args:
        placements: sequence of Union[Face, Plane, Location]: output placement(s)
        mode (Mode, optional): combination mode. Defaults to Mode.ADD.

    Attributes:
        mode (Mode): builder's combination mode
        placements (tuple[Location, ...]): output placement(s)
        builder_parent (Builder): build to pass objects to on exit
        label (str): label assigned to the builder's output object

    """

    # Abstract class variables
    _tag = "Builder"
    _obj_name = "None"
    # _shape: Shape  # The type of the shape the builder creates
    # _sub_class: Curve | Sketch | Part  # The class of the shape the builder creates

    def __init__(
        self,
        *placements: Face | Plane | Location,
        mode: Mode = Mode.ADD,
    ):
        self.mode = mode
        self._label = ""
        self._color: Color | None = None
        self._material: FinishedMaterial | None = None
        self.output_placements = _normalize_placements(placements)
        self.placements = self.output_placements
        self._scope_context: AbstractContextManager[BuildScope] | None = None
        self._placed_obj: Shape | None = None
        self._published_obj: Shape | None = None
        # The placed output handed out while the context is open, and the
        # local product it was placed from
        self._open_output: Shape | None = None
        self._open_output_source: Shape | None = None
        current_frame = inspect.currentframe()
        assert current_frame is not None
        assert current_frame.f_back is not None
        self._python_frame = current_frame.f_back.f_back
        self.parent_frame = None
        self.builder_parent: Builder | None = None
        self.obj_before: Shape | None = None
        self.to_combine: list[Shape] = []

    @property
    @abstractmethod
    def _obj(self) -> Shape:
        """Object to pass to parent; the empty shape until something is built"""
        raise NotImplementedError  # pragma: no cover

    @_obj.setter
    @abstractmethod
    def _obj(self, value: Part) -> None:
        raise NotImplementedError  # pragma: no cover

    @property
    def max_dimension(self) -> float:
        """Maximum size of object in all directions"""
        return self._obj.bounding_box().diagonal if self._obj else 0.0

    @property
    def label(self) -> str:
        """Label assigned to the builder's output object."""
        return self._label

    @label.setter
    def label(self, value: str) -> None:
        """Assign a label to the builder's output object."""
        self._label = value

    @property
    def color(self) -> Color | None:
        """Color assigned to the builder's output object."""
        return self._color

    @color.setter
    def color(self, value: ColorLike | None) -> None:
        """Assign a color to the builder's output object."""
        self._color = Color(value) if value is not None else None

    @property
    def material(self) -> FinishedMaterial | None:
        """Material assigned to the builder's output object."""
        return self._material

    @material.setter
    def material(self, value: FinishedMaterial | str | None) -> None:
        """Assign a material to the builder's output object, by name or
        as a FinishedMaterial."""
        if value is None or isinstance(value, FinishedMaterial):
            self._material = value
        elif isinstance(value, str):
            self._material = resolve_material(value)
        else:
            raise TypeError(
                f"Non supported type {type(value).__name__}, "
                "need FinishedMaterial, str or None"
            )

    @property
    @deprecated("Builder.new_edges is deprecated; use edges(Select.NEW) instead.")
    def new_edges(self) -> ShapeList[Edge]:
        """Edges the last operation created outright, as ``edges(Select.NEW)``"""
        return self.edges(Select.NEW)

    def __enter__(self) -> Self:
        """Upon entering record the parent and a token to restore contextvars"""

        # Only set parents from the same scope. Note inspect.currentframe() is supported
        # by CPython in Linux, Window & MacOS but may not be supported in other python
        # implementations.  Support outside of these OS's is outside the scope of this
        # project.
        builder_context: Builder | None = Builder._get_context()
        current_frame = inspect.currentframe()
        same_scope = (
            builder_context._python_frame == current_frame.f_back
            if builder_context and current_frame
            else False
        )

        if same_scope:
            self.builder_parent = builder_context
        else:
            self.builder_parent = None

        logger.info(
            "Entering %s with mode=%s which is in %s scope as parent",
            type(self).__name__,
            self.mode,
            "same" if same_scope else "different",
        )

        parent_scope = _get_build_scope()
        location_context = LocationList._get_context()
        if builder_context is not None and not same_scope:
            # An enclosing builder's location context does not reach a builder
            # it does not publish to: a builder made in a function builds in its
            # own frame and is placed by its caller, as an object is. Only the
            # location lists entered since the enclosing builder's frame apply.
            publication_locations = _locations_entered_since(
                builder_context, parent_scope
            )
        elif location_context is not None:
            publication_locations = tuple(location_context.locations)
        else:
            publication_locations = _identity_locations()
        local_locations = LocationList([Location()])
        scope = BuildScope(
            parent=parent_scope,
            builder=self,
            operation_locations=_identity_locations(),
            publication_locations=publication_locations,
            output_placements=self.output_placements,
            owner=self,
            publication_target=self.builder_parent,
            location_context=local_locations,
            object_context=(_object_scope_for(parent_scope)),
        )
        self._scope_context = _build_scope_context(scope)
        self._scope_context.__enter__()

        return self

    def _exit_extras(self):
        """Any builder specific exit actions"""

    def _publication_product(self) -> Shape:
        """Return the local object published to the parent on context exit."""
        return self._obj

    def _publication_result_type(self) -> Type[Shape] | None:
        """Return the wrapper type used for placed publication products."""
        return getattr(type(self), "_sub_class", None)

    def __exit__(self, exception_type, exception_value, traceback):
        """Upon exiting restore context and send object to parent"""
        scope = _get_build_scope()
        assert scope is not None and scope.owner is self
        try:
            self._exit_extras()  # custom builder exit code
        finally:
            assert self._scope_context is not None
            self._scope_context.__exit__(exception_type, exception_value, traceback)

        try:
            construction_product = self._obj
        except AttributeError:
            construction_product = None
        try:
            local_product = self._publication_product()
        except AttributeError:
            local_product = None
        if local_product is not None:
            # A label, color or material assigned to the placed output as the
            # last step before exit is kept: the copy it was set on is about to
            # be discarded, so it moves onto the product that is placed here.
            # The builder's own attributes then go onto the product before it
            # is published or placed, so every copy made from it carries them.
            # Material first: a material's own color must not override one
            # the user assigned.
            self._keep_open_output_attributes(local_product, construction_product)
            if self._label:
                local_product.label = self._label
            if self._material is not None:
                local_product.material = self._material
            if self._color is not None:
                local_product.color = self._color
        if self.builder_parent is not None and self.mode != Mode.PRIVATE:
            logger.debug(
                "Transferring object(s) to %s", type(self.builder_parent).__name__
            )
            if not local_product and not sys.exc_info()[1]:
                warnings.warn(
                    f"{self._tag} created nothing - its {self._obj_name} is empty",
                    stacklevel=2,
                )
        self._published_obj = _PublicationService.publish(
            local_product,
            scope,
            self.mode,
            result_type=self._publication_result_type(),
            source=self,
        )
        self._placed_obj = (
            self._published_obj
            if local_product is construction_product
            else _PublicationService.place(
                construction_product,
                scope,
                result_type=getattr(type(self), "_sub_class", None),
            )
        )

        self._open_output = None
        self._open_output_source = None

        logger.info("Exiting %s", type(self).__name__)

    def _keep_open_output_attributes(
        self, local_product: Shape, construction_product: Shape | None
    ) -> None:
        """Carry label, color and material assigned to the placed output while
        the context was open onto the product(s) it was placed from, where they
        are not already set. The copy is current only if the product it was
        placed from is still the builder's product; an attribute set before a
        later operation is not kept."""
        carried = self._open_output
        if (
            carried is None
            or carried is local_product
            or self._open_output_source is not construction_product
        ):
            return
        targets = [local_product]
        if (
            construction_product is not None
            and construction_product is not local_product
        ):
            targets.append(construction_product)
        for target in targets:
            if carried.label and not target.label:
                target.label = carried.label
            # pylint: disable=protected-access
            if carried._material is not None and target._material is None:
                target._material = carried._material
            if carried._color is not None and target._color is None:
                target._color = carried._color

    def _place_output(self) -> Shape:
        """Apply publication locations and output placements to the local product."""
        scope = _get_build_scope()
        assert scope is not None and scope.owner is self
        local_product = self._obj
        placed = _PublicationService.place(
            local_product, scope, result_type=self._sub_class
        )
        return local_product if placed is None else placed

    def _output_obj(self) -> Shape:
        """Return placed output during and after Builder construction."""
        if self._placed_obj is not None:
            return self._placed_obj
        scope = _get_build_scope()
        if scope is not None and scope.owner is self:
            # The same placed copy is handed out until the product changes, so
            # an attribute assigned to it is still there at exit to be kept
            if self._open_output is None or self._open_output_source is not self._obj:
                self._open_output_source = self._obj
                self._open_output = self._place_output()
            return self._open_output
        return self._obj

    @abstractmethod
    def _add_to_pending(self, *objects: Edge | Face, face_plane: Plane | None = None):
        """Integrate a sequence of objects into existing builder object"""
        return NotImplementedError  # pragma: no cover

    @classmethod
    def _get_context(
        cls: Type[B],
        caller: Builder | Shape | Joint | str | None = None,
        log: bool = True,
    ) -> B | None:
        """Return the instance of the current builder"""
        scope = _get_build_scope()
        result = scope.builder if scope is not None else None
        object_scope = BaseObjectMeta._get_context()
        if (
            result is None
            and object_scope is not None
            and isinstance(object_scope.owner, _BaseObjectScopeOwner)
            and caller is object_scope.owner.root
        ):
            result = cast(B, object_scope.publication_target)
        context_name = "None" if result is None else type(result).__name__

        if log:
            if isinstance(caller, (Part, Sketch, Curve, Wire)):
                caller_name = caller.__class__.__name__
            elif isinstance(caller, str):
                caller_name = caller
            else:
                caller_name = "None"
            logger.info("%s context requested by %s", context_name, caller_name)

        return cast(B, result)

    def _accept_publication(
        self,
        build_product: Shape,
        source: Builder | None,
        mode: Mode,
        placements: Sequence[Location] = (Location(),),
    ) -> None:
        """Receive a product published by a nested Builder or object

        Called on the publication target with the producing Builder, if any, so a
        Builder that needs construction metadata from its child can read it from
        that Builder rather than from the published topology. The default is to
        combine the product into this Builder's context.

        Args:
            build_product (Shape): the placed product being published
            source (Builder | None): Builder that produced it, None for objects
            mode (Mode): combination mode
            placements (Sequence[Location]): where the product was placed in this
                Builder's frame, one Location per copy of it
        """
        del source, placements
        self._add_to_context(build_product, mode=mode)

    def _add_to_context(
        self,
        *objects: Edge | Wire | Face | Solid | Compound,
        faces_to_pending: bool = True,
        clean: bool = True,
        mode: Mode = Mode.ADD,
    ):
        """Add objects to Builder instance

        Core method to interface with Builder instance. Input sequence of objects is
        parsed into lists of edges, faces, and solids. Edges and faces are added to pending
        lists. Solids are combined with current part.

        Each operation generates a list of vertices, edges, faces, and solids that have
        changed during this operation. These lists are only guaranteed to be valid up until
        the next operation as subsequent operations can eliminate these objects.

        Args:
            objects (Union[Edge, Wire, Face, Solid, Compound]): sequence of objects to add
            faces_to_pending (bool, optional): add faces to pending_faces. Default to True.
            clean (bool, optional): Remove extraneous internal structure. Defaults to True.
            mode (Mode, optional): combination mode. Defaults to Mode.ADD.

        Raises:
            ValueError: Invalid input
            ValueError: Nothing to intersect with
            ValueError: Nothing to intersect with
        """

        self.obj_before = self._obj
        self.to_combine = list(objects)
        if mode != Mode.PRIVATE and len(objects) > 0:
            # Typed dictionary: keys are classes, values are lists of instances of those classes
            typed: dict[
                Type[Edge | Wire | Face | Solid | Compound],
                list[Edge | Wire | Face | Solid | Compound],
            ] = {cls: [] for cls in [Edge, Wire, Face, Solid, Compound]}
            for cls in [Edge, Wire, Face, Solid, Compound]:
                typed[cls] = [obj for obj in objects if isinstance(obj, cls)]

            # Check for invalid inputs
            num_stored = sum(len(t) for t in typed.values())
            # Generate an exception if not processing exceptions
            if len(objects) != num_stored and not sys.exc_info()[1]:
                unsupported = set(objects) - {v for l in typed.values() for v in l}
                if unsupported != {None}:
                    raise ValueError(f"{self._tag} doesn't accept {unsupported}")

            # Extract base objects from Compounds
            compound: Compound
            for compound in typed[Compound]:
                for obj_types in [Edge, Wire, Face, Solid]:
                    typed[obj_types].extend(compound.get_type(obj_types))

            # Align sketch planar faces with Plane.XY
            if self._tag == "BuildSketch":
                aligned = []
                new_face: Face
                for new_face in typed[Face]:
                    if not new_face.is_coplanar(Plane.XY):
                        # Try to keep the x direction, if not allow it to be assigned automatically
                        try:
                            plane = Plane(
                                origin=(0, 0, 0),
                                x_dir=(1, 0, 0),
                                z_dir=new_face.normal_at(),
                            )
                        except (TypeError, ValueError, Standard_ConstructionError):
                            plane = Plane(origin=(0, 0, 0), z_dir=new_face.normal_at())

                        new_face = plane.to_local_coords(new_face)
                        new_face.move(Location((0, 0, -new_face.center().Z)))
                    if new_face.normal_at().Z > 0:  # Flip the face if up-side-down
                        aligned.append(new_face)
                    else:
                        aligned.append(-new_face)
                typed[Face] = aligned

            # Convert wires to edges
            new_wire: Wire
            for new_wire in typed[Wire]:
                typed[Edge].extend(new_wire.edges())

            # Allow faces to be combined with solids for section operations
            if not faces_to_pending:
                typed[Solid].extend(typed[Face])
                typed[Face] = []

            # What the operation did to its inputs, when the kernel says
            history: ShapeHistory | None = None
            # Shapes the operation brought in (empty when it rebuilt the whole object)
            brought_in: list[Shape] = []

            if typed[self._shape]:
                logger.debug(
                    "Attempting to integrate %d object(s) into part with Mode=%s",
                    len(typed[self._shape]),
                    mode,
                )
                combined: Shape | list[Shape] | None
                needs_clean = clean
                brought_in = list(typed[self._shape])
                if mode == Mode.ADD:
                    if not self._obj:
                        if len(typed[self._shape]) == 1:
                            combined = typed[self._shape][0]
                            history = ShapeHistory()  # nothing changed: all untouched
                        else:
                            combined = (
                                typed[self._shape].pop().fuse(*typed[self._shape])
                            )
                            needs_clean = False
                            history = ShapeHistory.of(combined)
                    else:
                        combined = self._obj.fuse(*typed[self._shape])
                        needs_clean = False
                        history = ShapeHistory.of(combined)
                elif mode == Mode.SUBTRACT:
                    # a first operation that removes is a mistake, not a zero
                    if not self._obj:
                        raise RuntimeError("Nothing to subtract from")
                    combined = self._obj.cut(*typed[self._shape])
                    needs_clean = False
                    history = ShapeHistory.of(combined)
                elif mode == Mode.INTERSECT:
                    if not self._obj:
                        raise RuntimeError("Nothing to intersect with")
                    combined = self._obj.intersect(Compound(typed[self._shape]))
                    needs_clean = False
                    history = ShapeHistory.of(combined)
                elif mode == Mode.REPLACE:
                    # The replacement is the result, so nothing was brought in;
                    # its history, if the operation kept one, relates it to
                    # the object it replaces
                    brought_in = []
                    # the record rides on the objects as passed, before a
                    # wire or sketch was broken into the builder's shape type
                    history = ShapeHistory.of(*objects)
                    combined = self._sub_class(list(typed[self._shape]))

                if not combined:  # empty intersection result
                    self._obj = self._sub_class()
                elif isinstance(
                    combined, list
                ):  # If the boolean operation created a list, convert back
                    self._obj = self._sub_class(combined)
                else:
                    self._obj = combined
                # If the boolean operation created a list, convert back
                # self._obj = (
                #     self._sub_class(combined)
                #     if isinstance(combined, list)
                #     else combined
                # )

                if needs_clean:
                    self._obj = self._obj.clean()
                    cleaned = getattr(self._obj, "_history", None)
                    if history is not None and cleaned is not None:
                        if cleaned is not history:
                            history.merge(cleaned)

                logger.info(
                    "Completed integrating %d object(s) into part with Mode=%s",
                    len(typed[self._shape]),
                    mode,
                )

            # The record of this operation, with what was there before and what
            # was brought in, answers Select.LAST and Select.NEW on the object.
            # Without a record - nothing was integrated, or a replacement
            # arrived from an operation that keeps none - an empty record says
            # the sub-shapes still identical to before are untouched and
            # everything else is new
            record = (history if history is not None else ShapeHistory()).with_inputs(
                [] if not self.obj_before else [self.obj_before.wrapped],
                (s.wrapped for s in brought_in),
            )

            # Cast to appropriate base types (Curve, Sketch or Part)
            # _sub_class is an abstract class variable assigned in the sub classes
            # pylint: disable=not-callable
            if isinstance(self._obj, Compound):
                self._obj = self._sub_class(self._obj.wrapped)
            else:
                self._obj = self._sub_class(Compound(self._shapes()).wrapped)
            self._obj._made_by(record)

            # Add to pending
            if self._tag == "BuildPart":
                self._add_to_pending(*typed[Edge])
                for pending_face in typed[Face]:
                    pending_plane: Plane | None
                    try:
                        pending_plane = Plane(pending_face)
                    except ValueError:
                        pending_plane = Plane.XY
                    self._add_to_pending(pending_face, face_plane=pending_plane)
            elif self._tag == "BuildSketch":
                self._add_to_pending(*typed[Edge])

    # Known pylint issue with Enums
    # pylint: disable=no-member
    def vertices(self, select: Select = Select.ALL) -> ShapeList[Vertex]:
        """Return Vertices

        Return either all or the vertices created during the last operation.

        Args:
            select (Select, optional): Vertex selector. Defaults to Select.ALL.

        Returns:
            ShapeList[Vertex]: Vertices extracted
        """
        vertex_list: list[Vertex] = []
        if select == Select.ALL:
            obj_edges = self._obj.edges()
            for obj_edge in obj_edges:
                vertex_list.extend(obj_edge.vertices())
        else:
            return self._selected(Vertex, select)
        return ShapeList(dict.fromkeys(vertex_list))

    def vertex(self, select: Select = Select.ALL) -> Vertex:
        """Return Vertex

        Return a vertex.

        Args:
            select (Select, optional): Vertex selector. Defaults to Select.ALL.

        Returns:
            Vertex: Vertex extracted
        """
        all_vertices = self.vertices(select)
        vertex_count = len(all_vertices)
        if vertex_count != 1:
            raise ValueError(f"Expected exactly one vertex, found {vertex_count}")
        return all_vertices[0]

    def edges(self, select: Select = Select.ALL) -> ShapeList[Edge]:
        """Return Edges

        Return either all or the edges created during the last operation.

        Args:
            select (Select, optional): Edge selector. Defaults to Select.ALL.

        Returns:
            ShapeList[Edge]: Edges extracted
        """
        if select == Select.ALL:
            edge_list = self._obj.edges()
        else:
            edge_list = self._selected(Edge, select)
        return ShapeList(edge_list)

    def edge(self, select: Select = Select.ALL) -> Edge:
        """Return Edge

        Return an edge.

        Args:
            select (Select, optional): Edge selector. Defaults to Select.ALL.

        Returns:
            Edge: Edge extracted
        """
        all_edges = self.edges(select)
        edge_count = len(all_edges)
        if edge_count != 1:
            raise ValueError(f"Expected exactly one edge, found {edge_count}")
        return all_edges[0]

    def wires(self, select: Select = Select.ALL) -> ShapeList[Wire]:
        """Return Wires

        Return either all or the wires created during the last operation.

        Args:
            select (Select, optional): Wire selector. Defaults to Select.ALL.

        Returns:
            ShapeList[Wire]: Wires extracted
        """
        if select == Select.ALL:
            wire_list = self._obj.wires()
        else:
            wire_list = Wire.combine(self.edges(select))
        return ShapeList(wire_list)

    def wire(self, select: Select = Select.ALL) -> Wire:
        """Return Wire

        Return a wire.

        Args:
            select (Select, optional): Wire selector. Defaults to Select.ALL.

        Returns:
            Wire: Wire extracted
        """
        all_wires = self.wires(select)
        wire_count = len(all_wires)
        if wire_count != 1:
            raise ValueError(f"Expected exactly one wire, found {wire_count}")
        return all_wires[0]

    def faces(self, select: Select = Select.ALL) -> ShapeList[Face]:
        """Return Faces

        Return either all or the faces created during the last operation.

        Args:
            select (Select, optional): Face selector. Defaults to Select.ALL.

        Returns:
            ShapeList[Face]: Faces extracted
        """
        if select == Select.ALL:
            face_list = self._obj.faces()
        else:
            face_list = self._selected(Face, select)
        return ShapeList(face_list)

    def face(self, select: Select = Select.ALL) -> Face:
        """Return Face

        Return a face.

        Args:
            select (Select, optional): Face selector. Defaults to Select.ALL.

        Returns:
            Face: Face extracted
        """
        all_faces = self.faces(select)
        face_count = len(all_faces)
        if face_count != 1:
            raise ValueError(f"Expected exactly one face, found {face_count}")
        return all_faces[0]

    def solids(self, select: Select = Select.ALL) -> ShapeList[Solid]:
        """Return Solids

        Return either all or the solids created during the last operation.

        Args:
            select (Select, optional): Solid selector. Defaults to Select.ALL.

        Returns:
            ShapeList[Solid]: Solids extracted
        """
        if select == Select.ALL:
            solid_list = self._obj.solids()
        else:
            solid_list = self._selected(Solid, select)
        return ShapeList(solid_list)

    def solid(self, select: Select = Select.ALL) -> Solid:
        """Return Solid

        Return a solid.

        Args:
            select (Select, optional): Solid selector. Defaults to Select.ALL.

        Returns:
            Solid: Solid extracted
        """
        all_solids = self.solids(select)
        solid_count = len(all_solids)
        if solid_count != 1:
            raise ValueError(f"Expected exactly one solid, found {solid_count}")
        return all_solids[0]

    def _selected(
        self,
        cls: Type[Vertex] | Type[Edge] | Type[Face] | Type[Solid],
        select: Select,
    ) -> ShapeList:
        """Shapes of one type as the object's own record classifies them."""
        if cls == Vertex:
            return self._obj.vertices(select)
        if cls == Edge:
            return self._obj.edges(select)
        if cls == Face:
            return self._obj.faces(select)
        return self._obj.solids(select)

    @property
    def lasts(self) -> dict:
        """Shapes the last operation brought in or created, by type"""
        return {
            cls: self._selected(cls, Select.LAST) for cls in (Vertex, Edge, Face, Solid)
        }

    @property
    def news(self) -> dict:
        """Shapes the last operation created outright, by type"""
        return {
            cls: self._selected(cls, Select.NEW) for cls in (Vertex, Edge, Face, Solid)
        }

    def _shapes(
        self,
        obj_type: Type[Vertex] | Type[Edge] | Type[Face] | Type[Solid] | None = None,
    ) -> ShapeList:
        """Extract Shapes"""
        obj_type = self._shape if obj_type is None else obj_type

        if obj_type == Vertex:
            return self._obj.vertices()
        if obj_type == Edge:
            return self._obj.edges()
        if obj_type == Face:
            return self._obj.faces()
        if obj_type == Solid:
            return self._obj.solids()
        return ShapeList()

    def validate_inputs(
        self, validating_class, objects: Shape | Iterable[Shape] | None = None
    ):
        """Validate that objects/operations and parameters apply"""

        if not objects:
            objects = []
        elif not isinstance(objects, Iterable):
            objects = [objects]

        if (
            isinstance(validating_class, (Part, Sketch, Curve, Wire))
            and self._tag not in validating_class._applies_to
        ):
            raise RuntimeError(
                f"{self.__class__.__name__} doesn't have a "
                f"{validating_class.__class__.__name__} object or operation "
                f"({validating_class.__class__.__name__} applies to {validating_class._applies_to})"
            )
        if (
            isinstance(validating_class, str)
            and self.__class__.__name__ not in operations_apply_to[validating_class]
        ):
            raise RuntimeError(
                f"({validating_class} doesn't apply to {operations_apply_to[validating_class]})"
            )
        # Check for valid object inputs
        for obj in objects:
            operation = (
                validating_class
                if isinstance(validating_class, str)
                else validating_class.__class__.__name__
            )
            if obj is None:
                pass
            elif not isinstance(obj, Shape):
                raise RuntimeError(
                    f"{operation} doesn't accept {type(obj).__name__},"
                    f" did you intend <keyword>={obj}?"
                )

    def _invalid_combine(self):
        """Raise an error for invalid boolean combine operations"""
        raise RuntimeError(
            f"{self.__class__.__name__} is a builder of Shapes and can't be "
            f"combined. The object being constructed is accessible via the "
            f"'{self._obj_name}' attribute."
        )

    def __add__(self, _other) -> Self:
        """Invalid add"""
        return self._invalid_combine()

    def __sub__(self, _other) -> Self:
        """Invalid sub"""
        return self._invalid_combine()

    def __and__(self, _other) -> Self:
        """Invalid and"""
        return self._invalid_combine()

    def __getattr__(self, name):
        """The user is likely trying to reference the builder's object"""
        raise AttributeError(
            f"'{self.__class__.__name__}' has no attribute '{name}'. "
            f"Did you intend '<{self.__class__.__name__}>.{self._obj_name}.{name}'?"
        )


def validate_inputs(
    context: Builder | None, validating_class, objects: Iterable[Shape] | None = None
):
    """A function to wrap the method when used outside of a Builder context"""
    if context is None:
        pass
    else:
        context.validate_inputs(validating_class, objects)


class LocationList(list[Location]):
    """Location Context

    A stateful context of active locations, and a ``list`` of them. At least
    one must be active at all times. Locations are expressed in the Builder's
    local Plane.XY construction coordinates. Consequently, ordinary ``Vector``
    and tuple arithmetic is already local and no workplane-aware Vector
    monkeypatch is required; output placements are applied only when the
    product is published.

    A list made inside another location context holds its own locations
    composed with that context's. It is edited like any list - appended to,
    sliced, sorted, concatenated with ``+`` - except while it is the active
    context, whose locations were fixed on entry, or when the enclosing context
    had several locations, since its entries are then a product and don't
    stand for single own locations. ``*`` composes two lists; it doesn't
    repeat one.

    Args:
        locations (Iterable[Location]): the locations, composed with the
            enclosing context where there is one
        own_locations (list[Location], optional): the locations before that
            composition; needed when ``group`` has several locations, derived
            otherwise
        group (tuple[Location, ...], optional): the enclosing context's
            locations the contents were composed with. Defaults to the active
            location context's when ``own_locations`` is given, else to the
            identity.
    """

    def __init__(
        self,
        locations: Iterable[Location],
        own_locations: list[Location] | None = None,
        group: tuple[Location, ...] | None = None,
    ):
        super().__init__(locations)
        self._scope_context: AbstractContextManager[BuildScope] | None = None
        self._python_frame: FrameType | None = None
        if group is None:
            context = LocationList._get_context() if own_locations is not None else None
            group = tuple(context) if context is not None else (Location(),)
        self._group = group
        # With one location in the group each entry stands for one own location
        # and the own locations are derived from the entries; with several the
        # entries are a product and the own locations are kept as given
        self._frozen_own: list[Location] | None = None
        if len(group) > 1:
            if own_locations is None:
                raise ValueError(
                    "own_locations are needed for a group of several locations"
                )
            self._frozen_own = list(own_locations)
        self._group_inverse: Location | None = (
            group[0].inverse() if len(group) == 1 and group[0] != Location() else None
        )

    @property
    def locations(self) -> list[Location]:
        """Current locations in local construction coordinates."""
        return self

    @property
    def local_locations(self) -> list[Location]:
        """Current locations in local construction coordinates."""
        return self

    @property
    def _own_locations(self) -> list[Location]:
        """The locations before composition with the enclosing context, for a
        builder entered in another frame that must not inherit that context"""
        if self._frozen_own is not None:
            return self._frozen_own
        if self._group_inverse is None:
            return list(self)
        return [self._group_inverse * location for location in self]

    def __enter__(self):
        """Upon entering create a token to restore contextvars"""
        current_frame = inspect.currentframe()
        self._python_frame = current_frame.f_back if current_frame else None
        active_scope = _get_build_scope()
        if active_scope is not None:
            location_scope = active_scope.derive(
                operation_locations=tuple(self),
                owner=self,
                location_context=self,
                object_context=_object_scope_for(active_scope),
            )
        else:
            location_scope = BuildScope(
                operation_locations=tuple(self),
                owner=self,
                location_context=self,
            )
        self._scope_context = _build_scope_context(location_scope)
        self._scope_context.__enter__()

        logger.info(
            "%s is pushing %d points: %s", type(self).__name__, len(self), list(self)
        )
        return self

    def __exit__(self, exception_type, exception_value, traceback):
        """Upon exiting restore context"""
        assert self._scope_context is not None
        self._scope_context.__exit__(exception_type, exception_value, traceback)
        self._scope_context = None
        logger.info("%s is popping %d points", type(self).__name__, len(self))

    # Editing: the list contents are authoritative, so an edit needs nothing
    # beyond the list's own behaviour, where an edit is meaningful at all

    def _check_editable(self) -> None:
        """Raise unless the entries can be changed or added to"""
        if self._scope_context is not None:
            raise RuntimeError(
                f"{type(self).__name__} can't be changed while it is the active "
                "location context"
            )
        self._check_entries_stand_alone()

    def _check_entries_stand_alone(self) -> None:
        """Raise unless each entry stands for one own location"""
        if self._frozen_own is not None:
            raise ValueError(
                f"{type(self).__name__} was made inside a context of "
                f"{len(self._group)} locations, so its entries are a product "
                "that can't be changed or added to"
            )

    def append(self, location: Location) -> None:
        self._check_editable()
        super().append(location)

    def extend(self, locations: Iterable[Location]) -> None:
        self._check_editable()
        super().extend(locations)

    def insert(self, index: SupportsIndex, location: Location) -> None:
        self._check_editable()
        super().insert(index, location)

    def remove(self, location: Location) -> None:
        self._check_editable()
        super().remove(location)

    def pop(self, index: SupportsIndex = -1) -> Location:
        self._check_editable()
        return super().pop(index)

    def clear(self) -> None:
        self._check_editable()
        super().clear()

    def reverse(self) -> None:
        self._check_editable()
        super().reverse()

    def sort(  # type: ignore[override]
        self, *, key: Callable[[Location], Any] | None = None, reverse: bool = False
    ) -> None:
        self._check_editable()
        super().sort(key=key, reverse=reverse)  # type: ignore[arg-type]

    def __setitem__(self, index, value) -> None:
        self._check_editable()
        super().__setitem__(index, value)

    def __delitem__(self, index: SupportsIndex | slice) -> None:
        self._check_editable()
        super().__delitem__(index)

    def __iadd__(self, other: Iterable[Location]) -> Self:  # type: ignore[override,misc]
        self._check_editable()
        super().__iadd__(other)
        return self

    @overload
    def __getitem__(self, key: SupportsIndex) -> Location: ...

    @overload
    def __getitem__(self, key: slice) -> LocationList: ...

    def __getitem__(self, key: SupportsIndex | slice) -> Location | LocationList:
        """A slice is a LocationList. A slice of a list made inside a context of
        several locations stands on its own, its entries being a product."""
        if isinstance(key, slice):
            return LocationList(
                super().__getitem__(key),
                group=self._group if self._frozen_own is None else None,
            )
        return super().__getitem__(key)

    def copy(self) -> LocationList:
        return LocationList(self, own_locations=self._frozen_own, group=self._group)

    def __add__(self, other: Iterable[Location]) -> LocationList:  # type: ignore[override]
        """Concatenate with locations into a LocationList"""
        if not isinstance(other, Iterable):
            return NotImplemented
        self._check_entries_stand_alone()
        return LocationList([*self, *other], group=self._group)

    def __radd__(self, other: Iterable[Location]) -> LocationList:
        """Concatenate locations and this list into a LocationList"""
        if not isinstance(other, Iterable):
            return NotImplemented
        self._check_entries_stand_alone()
        return LocationList([*other, *self], group=self._group)

    def __mul__(self, other: LocationList) -> LocationList:  # type: ignore[override]
        """Compose two location lists: every location of this list applied to
        every location of ``other``, in the order nesting ``other`` inside this
        list would place them. This list stands as it is, composed with any
        enclosing context; ``other`` contributes its own locations, so that
        context is not applied twice."""
        if not isinstance(other, LocationList):
            return NotImplemented
        # pylint: disable=protected-access
        return LocationList(
            [outer * inner for outer in self for inner in other._own_locations],
            own_locations=[
                outer * inner
                for outer in self._own_locations
                for inner in other._own_locations
            ],
            group=self._group,
        )

    def moved(self, location: Location | Plane) -> LocationList:
        """This list moved as a whole, each entry composed with ``location``:
        what ``location * self`` and ``plane * self`` give. The result of a
        list made inside a context of several locations stands on its own."""
        placement = Location(location) if isinstance(location, Plane) else location
        return LocationList(
            [placement * entry for entry in self],
            group=self._group if self._frozen_own is None else None,
        )

    def __rmul__(self, other: Location | Plane) -> LocationList:  # type: ignore[override,misc]
        """A Location or Plane on the left moves the list as a whole; ``*``
        never repeats a list"""
        if isinstance(other, (Location, Plane)):
            return self.moved(other)
        return NotImplemented

    def __imul__(self, other: Any) -> Any:  # type: ignore[override,misc]
        """``*=`` composes, through ``__mul__``; it doesn't repeat"""
        return NotImplemented

    @classmethod
    def _get_context(cls):
        """Return the LocationList held by the authoritative BuildScope.

        LocationList previously owned a class-level ContextVar. Delegating to
        the unified scope ensures Builder, location, and BaseObject state are
        pushed and restored together instead of through independent stacks.
        """
        scope = _get_build_scope()
        return scope.location_context if scope is not None else None


class HexLocations(LocationList):
    """Location Context: Hex Array

    Creates a context of hexagon array of locations for Part or Sketch. When creating
    hex locations for an array of circles, set `radius` to the radius of the circle
    plus one half the spacing between the circles.

    Args:
        radius (float): distance from origin to vertices (major), or
            optionally from the origin to side (minor or apothem)
            with major_radius = False
        x_count (int): number of points ( > 0 )
        y_count (int): number of points ( > 0 )
        major_radius (bool): If True the radius is the major radius, else the
            radius is the minor radius (also known as inscribed radius).
            Defaults to False.
        align (Union[Align, tuple[Align, Align]], optional): align min, center, or max of object.
            Defaults to (Align.CENTER, Align.CENTER).

    Attributes:
        radius (float): distance from origin to vertices (major), or
            optionally from the origin to side (minor or apothem)
            with major_radius = False
        apothem (float): radius of the inscribed circle, also known as minor radius
        x_count (int): number of points ( > 0 )
        y_count (int): number of points ( > 0 )
        major_radius (bool): If True the radius is the major radius, else the
            radius is the minor radius (also known as inscribed radius).
        align (Union[Align, tuple[Align, Align]]): align min, center, or max of object.
        diagonal (float): major radius
        local_locations (list{Location}): locations relative to workplane

    Raises:
        ValueError: Spacing and count must be > 0
    """

    def __init__(
        self,
        radius: float,
        x_count: int,
        y_count: int,
        major_radius: bool = False,
        align: Align | tuple[Align, Align] = (Align.CENTER, Align.CENTER),
    ):

        if major_radius:
            diagonal = 2 * radius
            apothem = radius * cos(pi / 6)
        else:
            diagonal = 4 * radius / sqrt(3)
            apothem = radius

        x_spacing = 3 * diagonal / 4
        y_spacing = diagonal * sqrt(3) / 2
        if x_spacing <= 0 or y_spacing <= 0 or x_count < 1 or y_count < 1:
            raise ValueError("Spacing and count must be > 0 ")

        self.radius = radius
        self.apothem = apothem
        self.diagonal = diagonal
        self.x_count = x_count
        self.y_count = y_count
        self.major_radius = major_radius
        self.align = tuplify(align, 2)

        # Generate the raw coordinates relative to bottom left point
        points = ShapeList[Vector]()
        for x_val in range(0, x_count, 2):
            for y_val in range(y_count):
                points.append(
                    Vector(x_spacing * x_val, y_spacing * y_val + y_spacing / 2)
                )
        for x_val in range(1, x_count, 2):
            for y_val in range(y_count):
                points.append(Vector(x_spacing * x_val, y_spacing * y_val + y_spacing))

        # Determine the minimum point and size of the array
        sorted_points = [points.sort_by(Axis.X), points.sort_by(Axis.Y)]
        # pylint doesn't recognize that a ShapeList of Vector is valid
        # pylint: disable=no-member
        size = [
            sorted_points[0][-1].X - sorted_points[0][0].X,
            sorted_points[1][-1].Y - sorted_points[1][0].Y,
        ]
        min_corner = Vector(sorted_points[0][0].X, sorted_points[1][0].Y)

        # Calculate the amount to offset the array to align it
        align_offset = to_align_offset((0, 0), size, align)

        # Align the points
        points = ShapeList(
            [point + Vector(*align_offset) - min_corner for point in points]
        )

        # Convert to locations and store the reference plane
        local_locations = [Location(point) for point in points]

        super().__init__(
            Locations._move_to_existing(local_locations), own_locations=local_locations
        )


class PolarLocations(LocationList):
    """Location Context: Polar Array

    Creates a context of polar array of locations for Part or Sketch

    Args:
        radius (float): array radius
        count (int): Number of points to push
        start_angle (float, optional): angle to first point from +ve X axis. Defaults to 0.0.
        angular_range (float, optional): magnitude of array from start angle. Defaults to 360.0.
        rotate (bool, optional): Align locations with arc tangents. Defaults to True.
        endpoint (bool, optional): If True, `start_angle` + `angular_range` is the last sample.
            Otherwise, it is not included. Defaults to False.

    Attributes:
        local_locations (list{Location}): locations relative to workplane

    Raises:
        ValueError: Count must be greater than or equal to 1
    """

    def __init__(
        self,
        radius: float,
        count: int,
        start_angle: float = 0.0,
        angular_range: float = 360.0,
        rotate: bool = True,
        endpoint: bool = False,
    ):
        if count < 1:
            raise ValueError(f"At least 1 elements required, requested {count}")
        if count == 1:
            angle_step = 0.0
        else:
            angle_step = angular_range / (count - int(endpoint))

        # Note: rotate==False==0 so the location orientation doesn't change
        local_locations = []
        for i in range(count):
            local_locations.append(
                Location(
                    Vector(radius, 0).rotate(Axis.Z, start_angle + angle_step * i),
                    Vector(0, 0, 1),
                    rotate * (angle_step * i + start_angle),
                )
            )

        super().__init__(
            Locations._move_to_existing(local_locations), own_locations=local_locations
        )


class Locations(LocationList):
    """Location Context: Push Points

    Creates a context of locations for Part or Sketch

    Args:
        pts (Union[VectorLike, Vertex, Location, Face, Plane, Axis] or iterable of same):
            sequence of points to push

    Attributes:
        local_locations (list{Location}): locations relative to workplane

    """

    def __init__(
        self,
        *pts: (
            VectorLike
            | Vertex
            | Location
            | Face
            | Plane
            | Axis
            | Iterable[VectorLike | Vertex | Location | Face | Plane | Axis]
        ),
    ):
        local_locations = []
        for point in flatten_sequence(*pts):
            if isinstance(point, Location):
                local_locations.append(point)
            elif isinstance(point, Vector):
                local_locations.append(Location(point))
            elif isinstance(point, Vertex):
                local_locations.append(Location(Vector(point)))
            elif isinstance(point, (tuple, list)):
                local_locations.append(Location(Vector(point)))
            elif isinstance(point, Plane):
                local_locations.append(Location(point))
            elif isinstance(point, Axis):
                local_locations.append(point.location)
            elif isinstance(point, Face):
                local_locations.append(Location(Plane(point)))
            else:
                raise ValueError(f"Locations doesn't accept type {type(point)}")

        super().__init__(
            Locations._move_to_existing(local_locations), own_locations=local_locations
        )

    @staticmethod
    def _move_to_existing(local_locations: list[Location]) -> list[Location]:
        """_move_to_existing

        Move as a group the local locations to any existing locations  Note that existing
        polar locations may be rotated so this rotates the group not the individuals.

        Args:
            local_locations (list[Location]): location group to move to existing locations

        Returns:
            list[Location]: group of locations moved to existing locations as a group
        """
        location_group = []
        if LocationList._get_context() is not None:
            for group_center in LocationList._get_context().local_locations:
                location_group.extend([group_center * l for l in local_locations])
        else:
            location_group = local_locations
        return location_group


class GridLocations(LocationList):
    """Location Context: Rectangular Array

    Creates a context of rectangular array of locations for Part or Sketch

    Args:
        x_spacing (float): horizontal spacing
        y_spacing (float): vertical spacing
        x_count (int): number of horizontal points
        y_count (int): number of vertical points
        align (Union[Align, tuple[Align, Align]], optional): align min, center, or max of object.
            Defaults to (Align.CENTER, Align.CENTER).

    Attributes:
        x_spacing (float): horizontal spacing
        y_spacing (float): vertical spacing
        x_count (int): number of horizontal points
        y_count (int): number of vertical points
        align (Union[Align, tuple[Align, Align]]): align min, center, or max of object.
        local_locations (list{Location}): locations relative to workplane

    Raises:
        ValueError: Either x or y count must be greater than or equal to one.
    """

    def __init__(
        self,
        x_spacing: float,
        y_spacing: float,
        x_count: int,
        y_count: int,
        align: Align | tuple[Align, Align] = (Align.CENTER, Align.CENTER),
    ):
        if x_count < 1 or y_count < 1:
            raise ValueError(
                f"At least 1 elements required, requested {x_count}, {y_count}"
            )
        self.x_spacing = x_spacing
        self.y_spacing = y_spacing
        self.x_count = x_count
        self.y_count = y_count
        self.align = tuplify(align, 2)

        size = [x_spacing * (x_count - 1), y_spacing * (y_count - 1)]
        self.size = Vector(*size)  #: size of the grid

        align_offset = to_align_offset((0, 0), size, align)

        self.min = align_offset  #: bottom left corner
        self.max = self.min + self.size  #: top right corner

        # Create the list of local locations
        local_locations = [
            Location(
                align_offset
                + Vector(
                    i * x_spacing,
                    j * y_spacing,
                )
            )
            for i, j in product(range(x_count), range(y_count))
        ]

        self.planes: list[Plane] = []
        super().__init__(
            Locations._move_to_existing(local_locations), own_locations=local_locations
        )


class _InheritedScopeValue:
    """Sentinel identifying an omitted ``BuildScope.derive()`` argument.

    A nullable scope field needs three instructions when deriving a child:
    inherit the parent value, replace it, or explicitly clear it with ``None``.
    The sentinel represents inheritance without making ``None`` ambiguous.
    It is only an argument state; it is never stored in a ``BuildScope`` field.
    """


_INHERITED_SCOPE_VALUE = _InheritedScopeValue()
_ScopeValueT = TypeVar("_ScopeValueT")


def _scope_value(
    value: _ScopeValueT | _InheritedScopeValue, inherited: _ScopeValueT
) -> _ScopeValueT:
    """Resolve a derive argument while preserving the field's static type."""
    return inherited if value is _INHERITED_SCOPE_VALUE else cast(_ScopeValueT, value)


def _called_from(frame: FrameType | None, ancestor: FrameType | None) -> bool:
    """Whether ``frame`` is executing in a call made, directly or not, from
    ``ancestor``; the frame itself does not count"""
    caller = frame.f_back if frame is not None else None
    while caller is not None:
        if caller is ancestor:
            return True
        caller = caller.f_back
    return False


def _locations_entered_since(
    builder: Builder, scope: BuildScope | None
) -> tuple[Location, ...]:
    """Compose the location lists entered in calls made from ``builder``'s frame.

    Walks ``scope`` out to the scope ``builder`` owns. Location lists entered in
    ``builder``'s own frame, or in its callers, belong to its build and are left
    out; the rest are composed from their own locations, outermost first.
    """
    inner: list[LocationList] = []
    while scope is not None and scope.owner is not builder:
        owner = scope.owner
        if isinstance(owner, LocationList) and _called_from(
            owner._python_frame, builder._python_frame
        ):
            inner.append(owner)
        scope = scope.parent
    locations = [Location()]
    for location_list in reversed(inner):
        locations = [
            group * local
            for group in locations
            for local in location_list._own_locations
        ]
    return tuple(locations)


def _identity_locations() -> tuple[Location, ...]:
    """Return identity placement state owned by one scope.

    ``Location`` is mutable, even though the containing tuple is not. A default
    factory prevents otherwise independent scopes from sharing one mutable
    identity ``Location`` created at class-definition time.
    """
    return (Location(),)


@dataclass(frozen=True, slots=True)
class BuildScope:
    """Immutable context state shared by Builders and BaseObjects.

    One scope groups Builder construction, publication, location, and BaseObject
    isolation state so a context transition replaces all related state atomically.
    Earlier implementations used independent ``ContextVar`` stacks for Builder,
    LocationList, WorkplaneList, and BaseObject; those stacks could temporarily
    disagree and made firewall restoration dependent on reset ordering.
    """

    parent: BuildScope | None = None
    builder: Builder | None = None
    operation_locations: tuple[Location, ...] = dataclass_field(
        default_factory=_identity_locations
    )
    publication_locations: tuple[Location, ...] = dataclass_field(
        default_factory=_identity_locations
    )
    output_placements: tuple[Location, ...] = dataclass_field(
        default_factory=_identity_locations
    )
    owner: object | None = None
    publication_target: Builder | None = None
    isolated: bool = False
    location_context: LocationList | None = None
    object_context: BuildScope | None = None
    object_local_locations: tuple[Location, ...] = dataclass_field(
        default_factory=_identity_locations
    )
    object_placements: tuple[Location, ...] = dataclass_field(
        default_factory=_identity_locations
    )

    def __post_init__(self):
        """Reject empty transform sets that would silently produce no geometry.

        Internal factories normally guarantee this invariant, but ``derive()``
        can be called directly with an empty tuple. Publication and operation
        code use Cartesian products over these fields, so an empty value would
        discard a valid product rather than fail near the source of the error.
        """
        for name in (
            "operation_locations",
            "publication_locations",
            "output_placements",
            "object_local_locations",
            "object_placements",
        ):
            if not getattr(self, name):
                raise ValueError(f"BuildScope.{name} cannot be empty")

    # pylint: disable=too-many-arguments
    def derive(
        self,
        *,
        builder: Builder | None | _InheritedScopeValue = _INHERITED_SCOPE_VALUE,
        operation_locations: (
            tuple[Location, ...] | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        publication_locations: (
            tuple[Location, ...] | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        output_placements: (
            tuple[Location, ...] | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        owner: object | _InheritedScopeValue = _INHERITED_SCOPE_VALUE,
        publication_target: (
            Builder | None | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        isolated: bool | _InheritedScopeValue = _INHERITED_SCOPE_VALUE,
        location_context: (
            LocationList | None | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        object_context: (
            BuildScope | None | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        object_local_locations: (
            tuple[Location, ...] | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
        object_placements: (
            tuple[Location, ...] | _InheritedScopeValue
        ) = _INHERITED_SCOPE_VALUE,
    ) -> BuildScope:
        """Create a child scope, inheriting arguments that were omitted.

        For nullable fields such as ``builder``, omission inherits the parent,
        ``None`` explicitly clears the field, and an object replaces it. The
        private sentinel distinguishes omission from the meaningful ``None``.
        """
        return BuildScope(
            parent=self,
            builder=_scope_value(builder, self.builder),
            operation_locations=_scope_value(
                operation_locations, self.operation_locations
            ),
            publication_locations=_scope_value(
                publication_locations, self.publication_locations
            ),
            output_placements=_scope_value(output_placements, self.output_placements),
            owner=_scope_value(owner, self.owner),
            publication_target=_scope_value(
                publication_target, self.publication_target
            ),
            isolated=_scope_value(isolated, self.isolated),
            location_context=_scope_value(location_context, self.location_context),
            object_context=_scope_value(object_context, self.object_context),
            object_local_locations=_scope_value(
                object_local_locations, self.object_local_locations
            ),
            object_placements=_scope_value(object_placements, self.object_placements),
        )


# This is the single authoritative context stack. ContextVar gives each thread
# or asynchronous task its own active scope, while token reset restores nested
# scopes safely. It is module state rather than a BuildScope ClassVar because
# BuildScope is only the immutable value being stored; activating that value is
# a separate runtime responsibility.
_build_scope: contextvars.ContextVar[BuildScope | None] = contextvars.ContextVar(
    "BuildScope.current", default=None
)


def _get_build_scope() -> BuildScope | None:
    """Return the active unified build scope."""
    return _build_scope.get()


def _push_build_scope(scope: BuildScope) -> contextvars.Token[BuildScope | None]:
    """Push a BuildScope and return the token required to restore its parent."""
    logger.debug(
        "Pushing BuildScope owner=%s isolated=%s",
        type(scope.owner).__name__ if scope.owner is not None else "None",
        scope.isolated,
    )
    return _build_scope.set(scope)


def _pop_build_scope(token: contextvars.Token[BuildScope | None]) -> None:
    """Restore the BuildScope associated with a previous push token."""
    _build_scope.reset(token)
    scope = _build_scope.get()
    logger.debug(
        "Restored BuildScope owner=%s",
        type(scope.owner).__name__ if scope and scope.owner is not None else "None",
    )


@contextmanager
def _build_scope_context(scope: BuildScope) -> Iterator[BuildScope]:
    """Activate a BuildScope for the duration of a context manager."""
    token = _push_build_scope(scope)
    try:
        yield scope
    finally:
        _pop_build_scope(token)


@dataclass(slots=True)
class _BaseObjectScopeOwner:
    """Mutable lifecycle state for an otherwise immutable object scope."""

    root: BaseObject | None = None


def _object_scope_for(scope: BuildScope | None) -> BuildScope | None:
    """Return the nearest BaseObject scope represented by ``scope``."""
    if scope is None:
        return None
    if scope.isolated and isinstance(scope.owner, _BaseObjectScopeOwner):
        return scope
    return scope.object_context


class BaseObjectMeta(ABCMeta):
    """Isolate BaseObject internals from their caller's implicit contexts."""

    @classmethod
    def _get_context(mcs) -> BuildScope | None:
        """Return the active object construction compatibility context."""
        scope = _get_build_scope()
        return _object_scope_for(scope) if scope is not None else None

    @staticmethod
    def _validate_builder(object_type: type, builder: Builder | None) -> None:
        """Validate a declared object-to-Builder restriction before construction.

        Base object classes provide ``_applies_to`` and custom subclasses inherit
        that declaration automatically. A class without the attribute has not
        declared a restriction, so it remains compatible with custom object
        implementations written before this centralized validation existed.
        """
        applies_to = getattr(object_type, "_applies_to", None)
        if (
            builder is not None
            and applies_to is not None
            and builder._tag not in applies_to
        ):
            raise RuntimeError(
                f"{builder.__class__.__name__} doesn't have a "
                f"{object_type.__name__} object or operation "
                f"({object_type.__name__} applies to {applies_to})"
            )

    def __call__(cls, *args, **kwargs):
        """Construct the outer object behind a Builder and placement firewall."""
        if _get_build_scope() is None:
            return super().__call__(*args, **kwargs)

        parent_object_scope = BaseObjectMeta._get_context()
        location_context = LocationList._get_context()
        publication_target = Builder._get_context(log=False)
        BaseObjectMeta._validate_builder(cls, publication_target)
        parent_scope = _get_build_scope()
        publication_locations = (
            tuple(location_context.locations)
            if location_context is not None
            else _identity_locations()
        )
        object_local_locations = (
            tuple(location_context.local_locations)
            if location_context is not None
            else _identity_locations()
        )
        owner = _BaseObjectScopeOwner()
        isolated_scope = BuildScope(
            parent=parent_scope,
            builder=None,
            operation_locations=_identity_locations(),
            publication_locations=publication_locations,
            owner=owner,
            publication_target=publication_target,
            isolated=True,
            location_context=LocationList([Location()]),
            object_context=parent_object_scope,
            object_local_locations=object_local_locations,
            object_placements=(
                parent_scope.output_placements
                if parent_scope is not None
                else _identity_locations()
            ),
        )
        with _build_scope_context(isolated_scope):
            instance = super().__call__(*args, **kwargs)
        instance._publish_to_context(isolated_scope)
        return instance


class _PublicationService:
    """Place completed products and publish them to captured Builders."""

    @staticmethod
    def _topology_copy(build_product: Shape) -> Shape:
        """Copy topology without deepcopying arbitrary custom-object state."""
        if isinstance(build_product, Edge):
            result = Edge(build_product.wrapped)
        elif isinstance(build_product, Wire):
            result = Wire(build_product.wrapped)
        elif isinstance(build_product, Part):
            result = Part(build_product.wrapped)
        elif isinstance(build_product, Sketch):
            result = Sketch(build_product.wrapped)
        elif isinstance(build_product, Curve):
            result = Curve(build_product.wrapped)
        elif isinstance(build_product, Compound):
            result = Compound(build_product.wrapped)
        else:
            result = build_product
        return result

    @staticmethod
    def _can_adopt_placement(build_product: Shape, placed: Shape) -> bool:
        """Return whether placed topology can be adopted by the original object."""
        return isinstance(build_product, Compound) or (
            build_product.__class__ is placed.__class__
        )

    @staticmethod
    def placements(scope: BuildScope) -> list[Location]:
        """Where a scope's product is placed in its publication target's frame:
        every publication location combined with every output placement"""
        return [
            publication * output
            for publication in scope.publication_locations
            for output in scope.output_placements
        ]

    @classmethod
    def place(
        cls,
        build_product: Shape | None,
        scope: BuildScope,
        *,
        result_type: Type[Shape] | None = None,
    ) -> Shape | None:
        """Apply every publication/output placement combination exactly once."""
        if build_product is None:
            return None
        if scope.publication_locations == (Location(),) and scope.output_placements == (
            Location(),
        ):
            return build_product

        placement_source = _PublicationService._topology_copy(build_product)
        placed = [placement * placement_source for placement in cls.placements(scope)]
        if not all(isinstance(placed_product, Shape) for placed_product in placed):
            return build_product
        if len(placed) == 1:
            result = placed[0]
        else:
            if result_type is None:
                result_type = (
                    {1: Curve, 2: Sketch, 3: Part}.get(build_product._dim, Compound)
                    if build_product._dim is not None
                    else Compound
                )
            if not issubclass(result_type, Compound):
                # Curve, Sketch and Part are Compounds and can hold one copy per
                # placement; a concrete topology type such as Shell cannot, so
                # collect those placements in a plain Compound instead.
                result_type = Compound
            result = result_type(Compound(placed).wrapped)
        build_product.copy_attributes_to(
            result,
            exceptions=("wrapped", "_NodeMixin__children", "joints"),
        )
        # The placed copy is the local product moved, so its joints move with it,
        # where copy_attributes_to would keep them where they are in the world
        if isinstance(result, (Solid, Compound)) and getattr(
            build_product, "joints", None
        ):
            result.joints = copy_module.deepcopy(build_product.joints)
            JointDict._adopt(result)
        return result

    @classmethod
    def publish(
        cls,
        build_product: Shape | None,
        scope: BuildScope,
        mode: Mode,
        *,
        result_type: Type[Shape] | None = None,
        place: bool = True,
        preserve_identity: bool = False,
        source: Builder | None = None,
    ) -> Shape | None:
        """Place a product and dispatch it once to its publication target.

        ``source`` is the Builder that produced the product, when a Builder did,
        and is passed to the target so construction metadata can travel between
        Builders instead of being attached to the published Shape.
        """
        placed = (
            cls.place(build_product, scope, result_type=result_type)
            if place
            else build_product
        )
        if (
            preserve_identity
            and build_product is not None
            and placed is not None
            and placed is not build_product
            and cls._can_adopt_placement(build_product, placed)
        ):
            build_product.wrapped = placed.wrapped
            placed = build_product
        target = scope.publication_target
        if placed is None or target is None or mode == Mode.PRIVATE:
            return placed

        if target._tag not in {
            "BuildPart",
            "BuildSheet",
            "BuildSketch",
            "BuildLine",
        }:
            raise RuntimeError(
                f"Unsupported publication target {type(target).__name__}"
            )

        target._accept_publication(
            placed, source, mode, placements=cls.placements(scope)
        )
        return placed


class BaseObject(metaclass=BaseObjectMeta):
    """Common context-isolation behavior for builder-aware objects."""

    __slots__ = ()

    def __new__(cls, *_args, **_kwargs):
        instance = super().__new__(cls)
        object_scope = BaseObjectMeta._get_context()
        if (
            object_scope is not None
            and isinstance(object_scope.owner, _BaseObjectScopeOwner)
            and object_scope.owner.root is None
        ):
            object_scope.owner.root = instance
        return instance

    @staticmethod
    def _get_object_context() -> BuildScope | None:
        """Return the active isolated object-construction context."""
        return BaseObjectMeta._get_context()

    @staticmethod
    def _get_builder_context() -> Builder | None:
        """Return the caller Builder captured for the active construction."""
        object_scope = BaseObjectMeta._get_context()
        return object_scope.publication_target if object_scope is not None else None

    @staticmethod
    def _get_object_locations() -> tuple[Location, ...]:
        """Return the caller locations captured for the active construction."""
        object_scope = BaseObjectMeta._get_context()
        return object_scope.publication_locations if object_scope is not None else ()

    @staticmethod
    def _get_object_local_locations() -> tuple[Location, ...]:
        """Return the caller local locations captured for the active construction."""
        object_scope = BaseObjectMeta._get_context()
        return object_scope.object_local_locations if object_scope is not None else ()

    @staticmethod
    def _get_object_placements() -> tuple[Location, ...]:
        """Return the caller Builder output placements captured for construction."""
        object_scope = BaseObjectMeta._get_context()
        return object_scope.object_placements if object_scope is not None else ()

    def _publish_to_context(self, object_scope: BuildScope):
        """Publish a completed object to its caller's captured context."""
        if not isinstance(self, Shape):
            return
        _PublicationService.publish(
            self,
            object_scope,
            getattr(self, "mode", Mode.ADD),
            preserve_identity=True,
        )


# Type variable representing the return type of the wrapped function
T2 = TypeVar("T2")


def __gen_context_component_getter(
    func: Callable[[Builder, Select], T2],
) -> Callable[[Select], T2]:
    """
    Wraps a Builder method to automatically provide the Builder context.

    This function creates a wrapper around the provided Builder method (`func`) that
    automatically retrieves the current Builder context and passes it as the first
    argument to the method. This allows the method to be called without explicitly
    providing the Builder context.

    Args:
        func (Callable[[Builder, Select], T2]): The Builder method to be wrapped.
            - The method must take a `Builder` instance as its first argument and
              a `Select` instance as its second argument.

    Returns:
        Callable[T2]: A callable that takes only a `Select` argument and
        internally retrieves the Builder context to call the original method.

    Raises:
        RuntimeError: If no Builder context is available when the returned function
        is called.
    """

    @functools.wraps(func)
    def getter(select: Select = Select.ALL) -> T2:
        # Retrieve the current Builder context based on the method name
        context: Builder | None = Builder._get_context(func.__name__)
        if context is None:
            raise RuntimeError(
                f"{func.__name__}() requires a Builder context to be in scope"
            )
        # Call the original method with the retrieved context and provided select
        return func(context, select)

    return getter


# The following functions are used to get the shapes from the builder in context
vertices = __gen_context_component_getter(Builder.vertices)
edges = __gen_context_component_getter(Builder.edges)
wires = __gen_context_component_getter(Builder.wires)
faces = __gen_context_component_getter(Builder.faces)
solids = __gen_context_component_getter(Builder.solids)

vertex = __gen_context_component_getter(Builder.vertex)
edge = __gen_context_component_getter(Builder.edge)
wire = __gen_context_component_getter(Builder.wire)
face = __gen_context_component_getter(Builder.face)
solid = __gen_context_component_getter(Builder.solid)
