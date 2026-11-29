.. _sheet_metal_corner_fill:

###########
Corner fill
###########

Walls folded up from neighbouring edges of a base meet at its corner, and a
negative flange gap closes them there. Anything built on from their rims is
another matter. A jog stepping a wall outward, or a second flange folded off
its top, is only as wide as the wall it comes from, so the corner the walls
had closed opens again above them. Widening the jog with a gap of its own
cannot close it: the opening is nothing at the first bend and grows across
the step. A corner fill widens each side into the opening until the two meet,
leaving only a cut between them.

.. image:: /how_to/assets/sheet_metal/corner_fill_basic.svg
    :align: center

.. tab-set::

    .. tab-item:: Builder
        :sync: builder

        .. literalinclude:: /how_to/sheet_metal/sheet_metal_examples.py
            :language: build123d
            :start-after: [corner_fill_basic]
            :end-before: [corner_fill_basic]

    .. tab-item:: Algebra
        :sync: algebra

        .. literalinclude:: /how_to/sheet_metal/sheet_metal_examples.py
            :language: build123d
            :start-after: [corner_fill_basic_algebra]
            :end-before: [corner_fill_basic_algebra]

``corner_fill`` takes **edges**: the two free ends that face each other across
the open corner, one on each side. They are the ends of the topmost flats to
close, here the upright ends of the two upper walls, and both are among the
sheet's ``rims()``. Any number of corners can be filled in one call; the edges
are paired by the corner they face each other across, so the eight wall ends
of a tray fill its four corners.

Each side is followed from its edge down through its bends to the flanges
that come off a common face. Every flat and bend above those two flanges is
filled. The flanges themselves, and the bends they fold from, are left as they
are, so the corner relief at the base is not disturbed. Selecting the ends of
a lower flat instead fills only up to that flat.

********************
Where the sides meet
********************

Each pair of faces across the corner is settled by what the two faces are:

* **Walls**, flats in different planes, are each run up to the line their
  planes meet on.
* **Steps**, flats in one plane, meet on the line from the corner their inner
  fold lines make to the corner their outer fold lines make. Two steps of the
  same width meet at 45 degrees; steps of different widths meet on whatever
  diagonal joins those two corners, and no angle has to be worked out.
* **Bends** end on the plane through the ends of the flats either side of
  them, so each side stays joined along the whole of every fold line.

Inclined steps, from jogs made with an ``angle``, are flats in different
planes and meet along their hip the way two roof slopes do.

*******
The gap
*******

``gap`` is the clearance left between the two sides, measured across the cut.
Left out, it is measured from the part: the distance between the ends of the
two flanges the sides are built on. The gap those flanges leave then carries
on unchanged through the bends, the steps and the walls above them.

Given a ``gap``, the flats are filled to it, and the bend just above the
flanges runs from the gap the flanges have to the one asked for:

.. image:: /how_to/assets/sheet_metal/corner_fill_gap.svg
    :align: center

A gap has to be positive. Sides that touch are sewn into one face, and a
sheet closed around a corner can no longer be unfolded.

************
On the blank
************

Every face only grows within its own plane or cylinder, so the part unfolds
as it did before. On the blank each step gains a triangle and each wall above
it a rectangle, and the two sides of a corner lie apart:

.. image:: /how_to/assets/sheet_metal/corner_fill_blank.svg
    :align: center

************
Algebra mode
************

``corner_fill`` works on the reference surface alone, so unlike the other
operations it takes no ``sheet_parameters``. The edges must be selected from
the sheet ``Shell`` being filled.

***************
What it refuses
***************

* An edge that is not a free edge of a flat, or one that runs along the fold
  lines rather than across them: a top rim is not an end.
* An edge with no partner, or with more than one: every edge has to face
  exactly one other across an open corner.
* Sides built of different sequences of bends, such as a jogged wall beside a
  plain one.
* Sides that step through different heights, so that their fold lines do not
  meet at the corner: inclined steps of different widths, for example.
* The ends of flanges straight off the base, which have nothing below them to
  carry on from. A negative ``gaps`` on the :ref:`flange <sheet_metal_flange>`
  closes those.
* A ``gap`` that is not positive, and a missing ``gap`` where the flanges
  below touch or their ends are not parallel.

********
See also
********

* :ref:`Jog <sheet_metal_jog>` and :ref:`Flange <sheet_metal_flange>` build
  the sides a corner fill closes.
* :ref:`Corner relief <sheet_metal_corner_relief>` opens the corner at the
  base that the flanges below fold from.
* :ref:`Miter <sheet_metal_miter>` angles the end of a single flange.
