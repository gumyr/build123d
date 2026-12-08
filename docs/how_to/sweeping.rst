.. _sweeping:

#################################
Sweeping a section along a path
#################################

:func:`~operations_generic.sweep` carries a section along a path and keeps
what it passes through: a sketch sweeps out a part, a curve sweeps out a
surface. What sets one sweep apart from another is how the section is
*turned* as it travels, and that is what most of the options choose.

.. list-table::
    :header-rows: 1
    :widths: 50 50

    * - To
      - use
    * - sweep a sketch along a path
      - ``sweep(section, path)``
    * - keep the section level round a helix
      - ``frame=SweepFrame.FRENET``
    * - keep the section upright on a path that climbs
      - ``binormal=(0, 0, 1)``
    * - keep the section flat against the surface the path lies on
      - ``support=face``
    * - carry the section without turning it
      - ``frame=SweepFrame.FIXED``, or ``normal``
    * - turn the section towards a second curve
      - ``guide=curve``
    * - take a path with sharp corners
      - ``transition=Transition.RIGHT`` or ``Transition.ROUND``
    * - change the section along the way
      - ``multisection=True``
    * - make a surface
      - a curve as the section
    * - fit the swept surfaces more loosely
      - ``tolerance``

Everything after the section and the path is given by keyword.

***************************************
Choosing how the section is carried
***************************************

One of these is chosen for a sweep; the sections below show each in use.

.. list-table::
    :header-rows: 1
    :widths: 22 39 39

    * - Choice
      - The section
      - Best for
    * - the default, ``SweepFrame.CORRECTED``
      - stays square to the path, and is turned about it as little as
        possible from one point to the next
      - most paths: flat ones, ones that bend one way and then the other,
        and any round section
    * - ``frame=SweepFrame.FRENET``
      - stays square to the path, and faces the way the path is curving
      - a helix, or any path that keeps curving the same way
    * - ``binormal=direction``
      - follows the path as seen along the direction, and never tilts
      - a wall, a kerb, a rail or an upright-sided groove on a path that
        turns and climbs
    * - ``support=face``
      - stays square to the path, and keeps its angle to the surface
      - a lip, a bead, a rib or a groove along an edge of a curved part
    * - ``frame=SweepFrame.FIXED``, or ``normal=direction``
      - is not turned at all
      - a part every slice of which is to be the same, such as a bar with
        a jog in it
    * - ``guide=curve``
      - stays square to the path, and keeps facing a second curve
      - a lean or a twist that follows no rule but can be drawn

Only one of ``normal``, ``binormal``, ``support`` and ``guide`` can be
given, and ``binormal``, ``support`` and ``guide`` are given without a
``frame``.

*********************
Following the path
*********************

.. image:: /how_to/assets/sweeping/follow.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [follow]
            :end-before: [follow]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [follow_algebra]
            :end-before: [follow_algebra]

The section is drawn where the path starts and across it: ``path ^ 0`` is
a location at the start of the path, facing along it. In builder mode
``sweep()`` with no arguments takes the sketch and the line that are
pending; in algebra mode it is given the two.

Left to itself a sweep keeps the section square to the path and turns it
about the path no more than it has to, so this channel opens upwards from
one end to the other although the path bends both ways. That is the right
choice for most paths, and for a round section, which looks the same
however it is turned, there is no reason to choose another.

The section is swept from where it is drawn. One drawn to the side of the
path is carried along at that distance from it, and one with a hole in it
sweeps to a hollow part.

*****************************************
A helix: turning with the path's curve
*****************************************

.. image:: /how_to/assets/sweeping/helix.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [helix]
            :end-before: [helix]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [helix_algebra]
            :end-before: [helix_algebra]

On a path that curves and climbs at once the default lets the section roll
slowly about the path. After two and a half turns of this helix the strip
has rolled more than 30° out of level, as the left of the picture shows.

``frame=SweepFrame.FRENET`` takes the section's orientation from the way
the path itself is curving. A helix always curves towards its axis, so the
strip stays level from its inner edge to its outer one all the way up,
which is what the flight of an auger, a spiral ramp or a thread needs.

Use it only on a path that keeps curving the same way:

.. image:: /how_to/assets/sweeping/frenet_flip.svg
    :align: center

Where a path straightens there is no direction it is curving in, and where
it bends back that direction swaps sides. The channel of the first example,
swept with ``SweepFrame.FRENET``, is turned over at each of those places.

************************************
A section that stays upright
************************************

.. image:: /how_to/assets/sweeping/upright.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [upright]
            :end-before: [upright]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [upright_algebra]
            :end-before: [upright_algebra]

``binormal`` names a direction for the section to stay upright against.
The section still turns with the path as a map of it would show, but it
does not tilt: this wall climbs 20 as it turns a corner, and its sides and
both of its ends are vertical. Swept the default way it leans, as on the
left.

Use it for anything that has to stay plumb on a path that turns and
climbs: a wall, a kerb, a handrail, a groove whose sides are to be
upright. The direction is usually an axis of the part.

The path must not head along the direction anywhere. Where it does there
is nothing left to stand the section up against, and the sweep pinches to
nothing there without raising an error.

**************************************************
A section that stays flat against a surface
**************************************************

.. image:: /how_to/assets/sweeping/support.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [support]
            :end-before: [support]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [support_algebra]
            :end-before: [support_algebra]

``support`` is a face, or a shell, that the path lies on. The section
keeps the angle to that surface it was drawn at, so a lip drawn standing
straight out from the side of this scoop stands straight out from it all
the way round the slanted rim, 4 proud of the side and hanging below the
rim. The default takes its bearings from the rim alone, which is a flat
ellipse, and so sets the lip square to the cut instead: on the left of the
picture it stands above the cut on the high side.

The section is drawn on a plane made from the two directions that matter,
the normal of the surface where the path starts and the tangent of the
path there.

Use it for a lip, a bead, a rib or a groove that runs along an edge of a
curved part, whichever way the surface faces.

The path has to be made of edges of the support itself, selected from it
as ``rim`` is here. An edge that only lies in the same place, a copy or
one drawn again, raises ``ValueError``.

*******************************************
A section that is carried without turning
*******************************************

.. image:: /how_to/assets/sweeping/fixed.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [fixed]
            :end-before: [fixed]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [fixed_algebra]
            :end-before: [fixed_algebra]

With ``frame=SweepFrame.FIXED`` the section is moved along the path and
never turned, so every section of the result is parallel to the first.
The picture looks down on a bar with a jog in it. Swept the default way,
on the left, the bar keeps its width across the path; with
``SweepFrame.FIXED`` every slice across the length of the bar is the 6 by 3
section, and the bar is narrower across the jog.

Use it where slices are what matter: a bar or a moulding that has to line
up with straight lengths of the same section at both ends, or a shape
that is one outline shifted from place to place.

``normal=direction`` chooses the same sweep and names the direction the
sections face. A sketch is first turned to face that direction and then
carried; with ``SweepFrame.FIXED`` it is carried as it was drawn. A curve
used as the section is carried as drawn either way.

A section that is not turned gets thinner the more the path turns away
from the direction it faces, and where the path runs in the plane of the
section there is nothing left of it. Keep this for paths that hold roughly
to one direction.

*****************************************
A section that follows a second curve
*****************************************

.. image:: /how_to/assets/sweeping/guide.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [guide]
            :end-before: [guide]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [guide_algebra]
            :end-before: [guide_algebra]

``guide`` is a second curve that runs alongside the path, drawn in blue
here. All the way along, the section is turned about the path so that it
keeps facing the guide as it did at the start. This guide begins straight
above the path and drifts to the inside of the bend, where half way round
it is 3 inside the path and 5 above it. The deck leans into the bend to
match, by 31° at the middle, with its outer edge raised.

Use it for a lean or a twist that none of the rules above gives but that
can be drawn as a curve: the banking of a track, a blade that twists
along its length.

A guided sweep is also much the slowest of these: this track takes tens
of times as long as the same section swept the default way.

.. warning::

    With the OpenCascade 8.0 kernel a guided sweep can only be relied on
    along a path that is a ``Bezier``, as this one is. Along a ``Line`` or
    a ``Spline`` longer than about ten units the result can be distorted
    without any warning, come back invalid, or fail: a track of this shape
    with its path and guide drawn as splines raises an error. The cause is a
    defect in the kernel,
    `OCCT issue 1681 <https://github.com/Open-Cascade-SAS/OCCT/issues/1681>`_.
    Check a guided sweep against something known about it, its volume or
    a slice across it, and where ``binormal`` or ``support`` gives the
    shape wanted, use that.

***********************
A path with corners
***********************

.. image:: /how_to/assets/sweeping/corners.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [corners]
            :end-before: [corners]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [corners_algebra]
            :end-before: [corners_algebra]

A sweep expects a smooth path. Where the path has a sharp corner,
``transition`` says what to do there: ``Transition.RIGHT`` carries each
side on until the two meet, which mitres the corners of this frame, and
``Transition.ROUND`` rounds the outside of each corner instead.

The default, ``Transition.TRANSFORMED``, is for a path without corners.
Given one with a sharp corner it returns a shape that is not valid and
warns that it has. The other way round a corner is to take the corner
out of the path, with a fillet or a tangent arc.

*************************************
A section that changes on the way
*************************************

.. image:: /how_to/assets/sweeping/multi.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [multi]
            :end-before: [multi]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [multi_algebra]
            :end-before: [multi_algebra]

With ``multisection=True`` the sweep passes through several sections, one
after another, changing from each to the next along the path. Each is
placed where it belongs with ``path ^ t``, where ``t`` runs from 0 at the
start of the path to 1 at its end; this duct has a square at one end and a
circle at the other, and a third section placed part way along would be
passed through as well. In builder mode the pending sketches are the
sections.

Use it for a duct, a handle or a transition whose centre line is curved.
Between sections that face each other along a straight line,
:func:`~operations_part.loft` does the same job without a path.

************************************
A curve swept into a surface
************************************

.. image:: /how_to/assets/sweeping/surface.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [surface]
            :end-before: [surface]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sweeping.py
            :language: build123d
            :start-after: [surface_algebra]
            :end-before: [surface_algebra]

A curve given as the section sweeps out a surface, not a part: here an
arc makes a trough, which :func:`~operations_part.thicken` turns into a
chute 1 thick. Every way of carrying the section described above works
for a curve as well.

In builder mode there are two lines, so both are passed to ``sweep``, and
the face it makes is left pending for ``thicken`` to pick up. In algebra
mode ``sweep`` returns a sketch holding the faces.

*****************************************
How closely the surfaces are fitted
*****************************************

.. literalinclude:: /how_to/sweeping.py
    :language: build123d
    :start-after: [tolerance]
    :end-before: [tolerance]

Most swept surfaces are splines fitted to the true sweep, and
``tolerance`` is how far they may stray from it. It defaults to one
millionth of a unit. A looser tolerance fits the surfaces with fewer
control points: at 0.01 the auger flight above takes about half as many,
and its volume changes by less than a thousandth. Loosen it when a model
made of many sweeps is heavy to work with and that exactness is not
needed.

**************************
What cannot be swept
**************************

* A section too wide for the bends of the path runs into itself on the
  inside of a bend. The result is not valid, and ``sweep`` warns that it
  is not.
* A path with a sharp corner needs ``Transition.RIGHT`` or
  ``Transition.ROUND``, as above.
* More than one of ``normal``, ``binormal``, ``support`` and ``guide``
  raises ``ValueError``, and so does ``binormal``, ``support`` or
  ``guide`` given with a ``frame``.
* A curve given as ``binormal`` raises ``TypeError``: ``binormal`` is a
  direction, and a curve for the section to follow is a ``guide``.
* A path that is not made of edges of the ``support`` raises
  ``ValueError``.
* A ``binormal`` that lies along the path somewhere, and a fixed section
  where the path runs in its plane, both thin the result to nothing there
  without an error.
* A guided sweep is subject to the kernel defect described above.

********
See also
********

* :ref:`drawing_lines_and_curves` draws a path, and :ref:`placing_sketches`
  has more on ``path ^ 0``.
* :ref:`tutorial_beyond_extrude` introduces ``sweep`` beside ``revolve``
  and ``loft``, and :ref:`tutorial_spiral_ramp` builds a part round a sweep
  along a helix.
* :func:`~operations_generic.sweep`,
  :class:`~build_enums.SweepFrame` and :class:`~build_enums.Transition` in
  the reference.
* :meth:`Solid.sweep <topology.Solid.sweep>`,
  :meth:`Shell.sweep <topology.Shell.sweep>` and
  :meth:`Face.sweep <topology.Face.sweep>` are the methods behind the
  operation, for when a ``Solid``, a ``Shell`` or a ``Face`` is wanted
  and not a part or a sketch. They take the same options.
