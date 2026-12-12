"""
3D Exporter Tests

name: test_exporters3d.py
by:   Gumyr
date: March 19th 2024

desc: Test the build123d 3D exporters.

license:

    Copyright 2024 Gumyr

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

import io
import json
import os
import re
import sys
import unittest
from datetime import datetime
from itertools import product
from pathlib import Path
from tempfile import TemporaryFile
from typing import Optional
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest
import requests
from nanocct.Standard import Standard_Failure
from nanocct.XCAFApp import XCAFApp_Application
from scipy.spatial.transform import Rotation as scipy_Rotation

from build123d.build_common import GridLocations
from build123d.build_constants import M
from build123d.build_enums import Unit
from build123d.build_line import BuildLine
from build123d.build_sketch import BuildSketch
from build123d.exporters3d import (
    export_brep,
    export_gltf,
    export_obj,
    export_step,
    export_stl,
    export_to_pcbway,
)
from build123d.geometry import Color, Location, Pos, Rot, Vector, VectorLike
from build123d.objects_curve import Line
from build123d.objects_part import Box, Cone, Cylinder, Sphere
from build123d.objects_sketch import Circle, Rectangle
from build123d.topology import Compound


class DirectApiTestCase(unittest.TestCase):
    def assertTupleAlmostEquals(
        self,
        first: tuple[float, ...],
        second: tuple[float, ...],
        places: int,
        msg: Optional[str] = None,
    ):
        """Check Tuples"""
        self.assertEqual(len(second), len(first))
        for i, j in zip(second, first):
            self.assertAlmostEqual(i, j, places, msg=msg)

    def assertVectorAlmostEquals(
        self, first: Vector, second: VectorLike, places: int, msg: Optional[str] = None
    ):
        second_vector = Vector(second)
        self.assertAlmostEqual(first.X, second_vector.X, places, msg=msg)
        self.assertAlmostEqual(first.Y, second_vector.Y, places, msg=msg)
        self.assertAlmostEqual(first.Z, second_vector.Z, places, msg=msg)


class TestExportStep(DirectApiTestCase):
    def test_export_step_solid(self):
        b = Box(1, 1, 1).locate(Pos(-1, -2, -3))
        self.assertTrue(export_step(b, self.tmp_path / "box.step"))
        with open(self.tmp_path / "box.step", "r") as file:
            step_data = file.read()
        self.assertEqual(step_data.count("VERTEX_POINT"), len(b.vertices()))

    def test_export_step_child_of_assembly(self):
        assembly = Compound(children=[Box(1, 1, 1)])
        self.assertTrue(export_step(assembly.children[0], self.tmp_path / "box.step"))

    def test_export_step_assembly(self):
        a = Sphere(1).solid()
        a.label = "sphere"
        b = Box(1, 1, 1).locate(Pos(-1, -2, -3))
        b.color = Color(0, 0, 1)
        b.label = "box"
        assembly = Compound(children=[a, b])
        assembly.label = "assembly"
        assembly.color = Color(1, 0, 0)
        self.assertTrue(
            export_step(assembly, self.tmp_path / "assembly.step", unit=Unit.IN)
        )
        with open(self.tmp_path / "assembly.step", "r") as file:
            step_data = file.read()
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('red')"), -1)
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('blue')"), -1)
        # Check for inches
        self.assertGreater(len(re.findall(r"[(,]25\.4[,)]", step_data)), 0)

        self.assertNotEqual(step_data.find("PRODUCT('sphere',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('box',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('assembly',"), -1)

    def test_export_step_sketch(self):
        with BuildSketch() as test:
            with GridLocations(2, 2, 2, 2):
                Rectangle(1, 1)
            Circle(1)
        test_sketch = test.sketch
        test_sketch.label = "sketch"
        test_sketch.color = Color("red")
        self.assertTrue(export_step(test_sketch, self.tmp_path / "sketch.step"))
        with open(self.tmp_path / "sketch.step", "r") as file:
            step_data = file.read()
        self.assertEqual(step_data.count("VERTEX_POINT"), len(test.vertices()))
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('red')"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('sketch',"), -1)

    def test_export_step_curve(self):
        with BuildLine() as test:
            l1 = Line((0, 0), (1, 0))
            l2 = Line(l1 @ 1, (1, 1))
        test_line = test.line
        test_line.label = "curve"
        test_line.color = Color("red")
        self.assertTrue(export_step(test_line, self.tmp_path / "curve.step"))
        with open(self.tmp_path / "curve.step", "r") as file:
            step_data = file.read()
        self.assertEqual(step_data.count("LINE"), len(test.edges()))
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('red')"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('curve',"), -1)

    @unittest.skipIf(
        os.name == "posix" and os.getuid() == 0, "root ignores file permission bits"
    )
    def test_export_step_unknown(self):
        box = Box(1, 1, 1)
        self.assertTrue(export_step(box, self.tmp_path / "box_read_only.step"))
        os.chmod(self.tmp_path / "box_read_only.step", 0o444)  # Make the file read only
        with self.assertRaises(RuntimeError):
            export_step(box, self.tmp_path / "box_read_only.step")
        os.chmod(
            self.tmp_path / "box_read_only.step", 0o777
        )  # Make the file read/write

    def test_export_step_timestamp_datetime(self):
        b = Box(1, 1, 1)
        t = datetime(2025, 5, 6, 21, 30, 25)
        self.assertTrue(export_step(b, self.tmp_path / "box.step", timestamp=t))
        with open(self.tmp_path / "box.step", "r") as file:
            step_data = file.read()
        self.assertEqual(
            re.findall("FILE_NAME\\('[^']*','([^']*)'", step_data),
            ["2025-05-06T21:30:25"],
        )

    def test_export_step_timestamp_str(self):
        b = Box(1, 1, 1)
        self.assertTrue(
            export_step(b, self.tmp_path / "box.step", timestamp="0000-00-00T00:00:00")
        )
        with open(self.tmp_path / "box.step", "r") as file:
            step_data = file.read()
        self.assertEqual(
            re.findall("FILE_NAME\\('[^']*','([^']*)'", step_data),
            ["0000-00-00T00:00:00"],
        )

    def test_export_step_nested_assembly_labels_and_colors(self):
        root = Box(0.5, 0.5, 0.5)
        root.label = "level1"
        root.color = Color(0, 1, 0)  # green

        a = Sphere(1).solid()
        a.label = "sphere_a"
        a.color = Color("red")

        b = Box(1, 2, 3).locate(Pos(10, 0, 0))
        b.label = "box_b"
        b.color = Color("blue")

        sub = Compound(children=[a, b])
        sub.label = "subasm"

        assy = Compound(children=[root, sub])
        assy.label = "assy"

        self.assertTrue(export_step(assy, self.tmp_path / "nested.step"))
        with open(self.tmp_path / "nested.step", "r") as file:
            step_data = file.read()

        self.assertNotEqual(step_data.find("PRODUCT('assy',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('level1',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('subasm',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('sphere_a',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('box_b',"), -1)
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('red')"), -1)
        self.assertNotEqual(
            step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('green')"), -1
        )
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('blue')"), -1)

    def test_export_step_name_propagation(self):
        """Unlabeled nested shapes inherit ancestor names, numbered (issue #1360)"""
        box = Compound(children=[Box(1, 1, 1).solid()])
        box.label = "box"
        sphere = Compound(children=[Sphere(1).solid()])
        sphere.label = "sphere"
        part = Box(1, 1, 1)
        part.label = "part"
        assembly = Compound(label="assembly", children=[box, sphere, part])

        self.assertTrue(export_step(assembly, self.tmp_path / "named.step"))
        with open(self.tmp_path / "named.step", "r") as file:
            step_data = file.read()

        # No auto-generated names may remain in the exported STEP
        self.assertEqual(step_data.find("PRODUCT('SOLID'"), -1)
        self.assertEqual(step_data.find("PRODUCT('COMPOUND'"), -1)
        # The parts' names propagate to their unlabeled nested shapes, and
        # each product gets a name of its own
        for name in ("box-0", "box-1", "sphere-0", "sphere-1"):
            self.assertEqual(len(re.findall(rf"PRODUCT\('{name}',", step_data)), 1)
        self.assertEqual(step_data.find("PRODUCT('box',"), -1)
        # A labeled leaf part, and a label nothing inherits, are as before
        self.assertEqual(len(re.findall(r"PRODUCT\('part',", step_data)), 1)
        self.assertNotEqual(step_data.find("PRODUCT('assembly',"), -1)

    def test_export_step_component_override_parent_color(self):
        c1 = Sphere(1).solid()
        c1.label = "child_red"
        c1.color = Color("red")

        c2 = Box(1, 1, 1)
        c2.label = "child_blue"
        c2.color = Color("blue")

        assy = Compound(children=[c1, c2])
        assy.label = "assy"
        assy.color = Color(0, 1, 0)  # Green

        self.assertTrue(export_step(assy, self.tmp_path / "override.step"))
        with open(self.tmp_path / "override.step", "r") as file:
            step_data = file.read()

        self.assertNotEqual(step_data.find("PRODUCT('child_red',"), -1)
        self.assertNotEqual(step_data.find("PRODUCT('child_blue',"), -1)
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('red')"), -1)
        self.assertNotEqual(step_data.find("DRAUGHTING_PRE_DEFINED_COLOUR('blue')"), -1)


class TestExportToPcbWay(DirectApiTestCase):
    def _mock_response(self, payload=None, json_error=None, http_error=None):
        response = Mock()
        response.text = "response body"
        if http_error is None:
            response.raise_for_status.return_value = None
        else:
            response.raise_for_status.side_effect = http_error
        if json_error is None:
            response.json.return_value = payload
        else:
            response.json.side_effect = json_error
        return response

    def _post_side_effect(self, response, uploaded_paths):
        def post(_url, files, timeout):
            uploaded_paths.append(Path(files["file"][1].name))
            return response

        return post

    @patch("build123d.exporters3d.webbrowser.open", return_value=True)
    @patch("build123d.exporters3d.export_step")
    @patch("build123d.exporters3d.requests.post")
    def test_export_to_pcbway_success(
        self,
        mock_post,
        mock_export_step,
        mock_browser_open,
    ):
        redirect_url = "https://www.pcbway.com/rapid-prototyping/manufacture/test"
        response = self._mock_response({"state": "SUCCESS", "redirect": redirect_url})
        uploaded_paths = []
        mock_post.side_effect = self._post_side_effect(response, uploaded_paths)

        result = export_to_pcbway(Box(1, 1, 1))

        self.assertEqual(result, redirect_url)
        mock_export_step.assert_called_once()
        mock_post.assert_called_once()
        self.assertEqual(mock_post.call_args.kwargs["timeout"], (10, 120))
        mock_browser_open.assert_called_once_with(redirect_url, new=2)
        self.assertEqual(len(uploaded_paths), 1)
        self.assertFalse(uploaded_paths[0].exists())

    @patch("build123d.exporters3d.webbrowser.open")
    @patch("build123d.exporters3d.export_step")
    @patch("build123d.exporters3d.requests.post")
    def test_export_to_pcbway_http_error_removes_temp_file(
        self,
        mock_post,
        _mock_export_step,
        mock_browser_open,
    ):
        response = self._mock_response(http_error=requests.HTTPError("bad status"))
        uploaded_paths = []
        mock_post.side_effect = self._post_side_effect(response, uploaded_paths)

        with self.assertRaises(requests.HTTPError):
            export_to_pcbway(Box(1, 1, 1))

        mock_browser_open.assert_not_called()
        self.assertEqual(len(uploaded_paths), 1)
        self.assertFalse(uploaded_paths[0].exists())

    @patch("build123d.exporters3d.webbrowser.open")
    @patch("build123d.exporters3d.export_step")
    @patch("build123d.exporters3d.requests.post")
    def test_export_to_pcbway_non_json_response_removes_temp_file(
        self,
        mock_post,
        _mock_export_step,
        mock_browser_open,
    ):
        response = self._mock_response(json_error=ValueError("not json"))
        uploaded_paths = []
        mock_post.side_effect = self._post_side_effect(response, uploaded_paths)

        with self.assertRaisesRegex(RuntimeError, "non-JSON response"):
            export_to_pcbway(Box(1, 1, 1))

        mock_browser_open.assert_not_called()
        self.assertEqual(len(uploaded_paths), 1)
        self.assertFalse(uploaded_paths[0].exists())

    @patch("build123d.exporters3d.webbrowser.open")
    @patch("build123d.exporters3d.export_step")
    @patch("build123d.exporters3d.requests.post")
    def test_export_to_pcbway_failure_response_removes_temp_file(
        self,
        mock_post,
        _mock_export_step,
        mock_browser_open,
    ):
        response = self._mock_response({"state": "FAILED", "message": "no file"})
        uploaded_paths = []
        mock_post.side_effect = self._post_side_effect(response, uploaded_paths)

        with self.assertRaisesRegex(RuntimeError, "returned no redirect"):
            export_to_pcbway(Box(1, 1, 1))

        mock_browser_open.assert_not_called()
        self.assertEqual(len(uploaded_paths), 1)
        self.assertFalse(uploaded_paths[0].exists())

    @patch("build123d.exporters3d.webbrowser.open", return_value=False)
    @patch("build123d.exporters3d.export_step")
    @patch("build123d.exporters3d.requests.post")
    def test_export_to_pcbway_browser_warning(
        self,
        mock_post,
        _mock_export_step,
        _mock_browser_open,
    ):
        redirect_url = "https://www.pcbway.com/rapid-prototyping/manufacture/test"
        response = self._mock_response({"state": "SUCCESS", "redirect": redirect_url})
        uploaded_paths = []
        mock_post.side_effect = self._post_side_effect(response, uploaded_paths)

        with self.assertWarnsRegex(Warning, "webbrowser failed"):
            result = export_to_pcbway(Box(1, 1, 1))

        self.assertEqual(result, redirect_url)
        self.assertEqual(len(uploaded_paths), 1)
        self.assertFalse(uploaded_paths[0].exists())


class TestExportGltf(DirectApiTestCase):
    def test_export_gltf(self):
        box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
        box.color = Color(0, 0, 1)
        box.label = "box"
        self.assertTrue(export_gltf(box, self.tmp_path / "box.gltf", binary=False))
        with open(self.tmp_path / "box.gltf", "r") as file:
            gltf_json_str = file.read()
        gltf_json = json.loads(gltf_json_str)
        self.assertEqual(gltf_json["meshes"][0]["name"], box.label)
        self.assertEqual(gltf_json["nodes"][0]["name"], box.label)

    def test_export_gltf_located(self):
        """A located shape is exported where its location puts it"""
        box = Box(1, 2, 3)
        for location in (
            Pos(0, 0, 10),
            Rot(Z=90),
            Location((4, 5, 6), (10, 20, 30)),
        ):
            with self.subTest(location=location):
                located = location * box
                path = self.tmp_path / "located.gltf"
                self.assertTrue(export_gltf(located, path))
                self.assertEqual(located.location, location)
                with open(path, "r") as file:
                    gltf = json.load(file)

                node = gltf["nodes"][0]
                corners = [
                    corner
                    for accessor in gltf["accessors"]
                    if accessor["type"] == "VEC3" and "min" in accessor
                    for corner in product(*zip(accessor["min"], accessor["max"]))
                ]
                turn = scipy_Rotation.from_quat(node.get("rotation", (0, 0, 0, 1)))
                world = turn.apply(corners) + node.get("translation", (0, 0, 0))

                # glTF is in meters with +Y up: (x, y, z) -> (x, z, -y)
                bbox = located.bounding_box()
                self.assertTupleAlmostEquals(
                    tuple(world.min(axis=0) * M),
                    (bbox.min.X, bbox.min.Z, -bbox.max.Y),
                    5,
                )
                self.assertTupleAlmostEquals(
                    tuple(world.max(axis=0) * M),
                    (bbox.max.X, bbox.max.Z, -bbox.min.Y),
                    5,
                )

    # def test_export_gltf_error(self):
    #     box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
    #     export_gltf(box, self.tmp_path / "box.gltf")
    #     os.chmod(self.tmp_path / "box.gltf", 0o444)  # Make the file read only
    #     with self.assertRaises(RuntimeError):
    #         export_gltf(box, self.tmp_path / "box.gltf")
    #     os.chmod(self.tmp_path / "box.gltf", 0o777)  # Make the file read/write
    #         os.remove(self.tmp_path / "box.gltf")
    #         os.remove(self.tmp_path / "box.bin")


def test_export_unicode_labels(tmp_path):
    """Non-ASCII labels must survive as proper UTF-8 in glTF and STEP exports.

    Regression test: without ``isMultiByte=True`` in ``TCollection_ExtendedString``,
    UTF-8 bytes were stored one character per byte and re-encoded by the
    writers, producing mojibake (e.g. "浮筒" -> "æµ®ç...") in glTF node/mesh
    names and STEP PRODUCT names.
    """
    text = "测试浮筒"
    box = Box(1, 1, 1)
    box.label = text

    glb_path = tmp_path / "unicode.glb"
    assert export_gltf(box, glb_path, binary=True)
    raw = glb_path.read_bytes()
    json_len = int.from_bytes(raw[12:16], "little")
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    assert gltf["nodes"][0]["name"] == text
    assert gltf["meshes"][0]["name"] == text

    step_path = tmp_path / "unicode.step"
    assert export_step(box, step_path)
    step_raw = step_path.read_bytes()
    assert text.encode("utf-8") in step_raw
    mojibake = text.encode("utf-8").decode("latin-1").encode("utf-8")
    assert mojibake not in step_raw


def test_exports_do_not_leak_open_xcaf_documents(tmp_path):
    """Regression test for #1522.

    ``_create_xde`` must not leave a document open in the XCAF application
    once the export has finished, otherwise every STEP and glTF export leaks
    one open document for the life of the process.
    """
    application = XCAFApp_Application.GetApplication_s()
    box = Box(1, 1, 1)
    box.label = "box"

    before = application.NbDocuments()
    assert export_step(box, tmp_path / "box.step")
    assert application.NbDocuments() == before

    before = application.NbDocuments()
    assert export_gltf(box, tmp_path / "box.glb", binary=True)
    assert application.NbDocuments() == before


@pytest.mark.parametrize(
    "format", (Path, os.fsencode, os.fsdecode), ids=["path", "bytes", "str"]
)
@pytest.mark.parametrize(
    "exporter", (export_gltf, export_stl, export_step, export_brep)
)
def test_pathlike_exporters(tmp_path, format, exporter):
    path = format(tmp_path / "file")
    box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
    exporter(box, path)


def test_export_stl_missing_destination_directory(tmp_path):
    output_path = tmp_path / "missing" / "box.stl"

    with pytest.raises(FileNotFoundError, match="missing"):
        export_stl(Box(1, 1, 1), output_path)


def test_export_stl_destination_parent_is_file(tmp_path):
    parent_path = tmp_path / "not-a-directory"
    parent_path.touch()

    with pytest.raises(FileNotFoundError, match="not-a-directory"):
        export_stl(Box(1, 1, 1), parent_path / "box.stl")


@pytest.mark.parametrize("exporter", (export_step, export_brep))
def test_exporters_in_memory(exporter):
    buffer = io.BytesIO()
    box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
    exporter(box, buffer)


@pytest.mark.parametrize("exporter", (export_step, export_brep))
def test_exporters_to_binary_fileobj(exporter):
    box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
    with TemporaryFile("wb") as f:
        exporter(box, f)


@pytest.mark.parametrize("exporter", (export_step, export_brep))
def test_exporters_to_stdout(exporter):
    box = Box(1, 1, 1).locate(Pos(-1, -2, -3))
    exporter(box, sys.stdout.buffer)


class TestTessellateWithUVs(DirectApiTestCase):
    """Tests for Shape.tessellate_with_uvs()"""

    def test_empty_shape(self):
        """Empty shapes cannot be tessellated."""
        with self.assertRaisesRegex(ValueError, "empty shape"):
            Compound().tessellate_with_uvs(0.1)

    def test_missing_triangulation(self):
        """Faces without a triangulation are skipped."""
        with patch(
            "build123d.topology.shape_core.BRep_Tool.Triangulation_s",
            return_value=None,
        ):
            self.assertEqual(Box(1, 1, 1).tessellate_with_uvs(0.1), ([], [], [], []))

    def test_missing_uv_nodes(self):
        """Faces without UV nodes receive zero UV coordinates."""
        from build123d.topology.shape_core import BRep_Tool

        triangulation = BRep_Tool.Triangulation_s

        class NoUVTriangulation:
            """Proxy a triangulation while reporting no UV nodes."""

            def __init__(self, wrapped):
                self.wrapped = wrapped

            def HasUVNodes(self):
                return False

            def __getattr__(self, name):
                return getattr(self.wrapped, name)

        with patch(
            "build123d.topology.shape_core.BRep_Tool.Triangulation_s",
            side_effect=lambda face, location: NoUVTriangulation(
                triangulation(face, location)
            ),
        ):
            _, _, _, uvs = Box(1, 1, 1).tessellate_with_uvs(0.1, atlas_packing=False)

        self.assertTrue(uvs)
        self.assertTrue(all(uv == (0.0, 0.0) for uv in uvs))

    def test_arc_length_fallback(self):
        """UV tessellation falls back when OCCT cannot evaluate an isocurve."""
        with patch(
            "build123d.topology.shape_core.BRep_Tool.Surface_s",
            side_effect=Standard_Failure("unsupported surface"),
        ):
            _, triangles, _, uvs = Box(1, 1, 1).tessellate_with_uvs(0.1)

        self.assertTrue(triangles)
        self.assertTrue(uvs)

    def test_zero_arc_lengths(self):
        """Degenerate arc lengths are replaced with usable atlas dimensions."""
        with patch(
            "build123d.topology.shape_core.GCPnts_AbscissaPoint.Length_s",
            return_value=0.0,
        ):
            _, triangles, _, uvs = Box(1, 1, 1).tessellate_with_uvs(0.1)

        self.assertTrue(triangles)
        self.assertTrue(uvs)

    def test_box_basic(self):
        """All output arrays have matching lengths for a box."""
        box = Box(10, 20, 30)
        verts, tris, normals, uvs = box.tessellate_with_uvs(0.1)
        self.assertEqual(len(verts), len(normals))
        self.assertEqual(len(verts), len(uvs))
        self.assertGreater(len(tris), 0)

    def test_atlas_packed_uvs_in_range(self):
        """Atlas-packed UVs should be in [0, 1]."""
        box = Box(10, 20, 30)
        _, _, _, uvs = box.tessellate_with_uvs(0.1, atlas_packing=True)
        for u, v in uvs:
            self.assertGreaterEqual(u, -1e-9)
            self.assertLessEqual(u, 1.0 + 1e-9)
            self.assertGreaterEqual(v, -1e-9)
            self.assertLessEqual(v, 1.0 + 1e-9)

    def test_no_atlas_uvs_in_range(self):
        """Per-face normalized UVs span [0, 1]."""
        box = Box(10, 20, 30)
        _, _, _, uvs = box.tessellate_with_uvs(0.1, atlas_packing=False)
        for u, v in uvs:
            self.assertGreaterEqual(u, -1e-9)
            self.assertLessEqual(u, 1.0 + 1e-9)
            self.assertGreaterEqual(v, -1e-9)
            self.assertLessEqual(v, 1.0 + 1e-9)

    def test_cylinder(self):
        """Curved surfaces produce valid UV coordinates."""
        cyl = Cylinder(10, 20)
        verts, tris, normals, uvs = cyl.tessellate_with_uvs(0.1)
        self.assertEqual(len(verts), len(uvs))
        self.assertGreater(len(tris), 0)

    def test_sphere(self):
        """Sphere tessellation returns matching arrays."""
        sph = Sphere(15)
        verts, tris, normals, uvs = sph.tessellate_with_uvs(0.1)
        self.assertEqual(len(verts), len(uvs))
        self.assertEqual(len(verts), len(normals))

    def test_triangle_indices_valid(self):
        """All triangle indices reference valid vertices."""
        box = Box(5, 5, 5)
        verts, tris, _, _ = box.tessellate_with_uvs(0.1)
        n = len(verts)
        for i0, i1, i2 in tris:
            self.assertGreaterEqual(min(i0, i1, i2), 0)
            self.assertLess(max(i0, i1, i2), n)

    def test_atlas_gutter(self):
        """A non-zero atlas_gutter insets every island away from the edges."""
        box = Box(10, 20, 30)
        gutter = 0.05
        _, _, _, uvs = box.tessellate_with_uvs(
            0.1, atlas_packing=True, atlas_gutter=gutter
        )
        us = [u for u, _ in uvs]
        vs = [v for _, v in uvs]
        # No coordinate falls inside the reserved gutter margin, and the
        # atlas still fits within [0, 1].
        self.assertGreaterEqual(min(us), gutter - 1e-9)
        self.assertGreaterEqual(min(vs), gutter - 1e-9)
        self.assertLessEqual(max(us), 1.0 + 1e-9)
        self.assertLessEqual(max(vs), 1.0 + 1e-9)

    def test_cone_with_atlas(self):
        """Cone (varying-radius surface) packs correctly with atlas."""
        cone = Cone(10, 3, 15)
        verts, tris, normals, uvs = cone.tessellate_with_uvs(0.1)
        self.assertEqual(len(verts), len(uvs))
        self.assertGreater(len(tris), 0)
        for u, v in uvs:
            self.assertGreaterEqual(u, -1e-9)
            self.assertLessEqual(u, 1.0 + 1e-9)
            self.assertGreaterEqual(v, -1e-9)
            self.assertLessEqual(v, 1.0 + 1e-9)


class TestExportObj(DirectApiTestCase):
    """Tests for export_obj()"""

    def test_export_obj_box(self):
        """Box exports valid OBJ with matching vertex/UV/normal counts."""
        box = Box(10, 20, 30)
        path = self.tmp_path / "test_box.obj"
        self.assertTrue(export_obj(box, path))
        with open(path) as f:
            lines = f.readlines()
        v = sum(1 for l in lines if l.startswith("v "))
        vt = sum(1 for l in lines if l.startswith("vt "))
        vn = sum(1 for l in lines if l.startswith("vn "))
        faces = sum(1 for l in lines if l.startswith("f "))
        self.assertEqual(v, vt)
        self.assertEqual(v, vn)
        self.assertGreater(faces, 0)

    def test_export_obj_indices_valid(self):
        """All face indices in OBJ are within bounds."""
        cyl = Cylinder(5, 15)
        path = self.tmp_path / "test_cyl.obj"
        export_obj(cyl, path)
        with open(path) as f:
            lines = f.readlines()
        nv = sum(1 for l in lines if l.startswith("v "))
        for line in lines:
            if not line.startswith("f "):
                continue
            for part in line.strip().split()[1:]:
                vi, ti, ni = (int(x) for x in part.split("/"))
                self.assertGreaterEqual(vi, 1)
                self.assertLessEqual(vi, nv)
                self.assertGreaterEqual(ti, 1)
                self.assertLessEqual(ti, nv)

    def test_export_obj_no_atlas(self):
        """OBJ export works with atlas_packing=False."""
        box = Box(5, 5, 5)
        path = self.tmp_path / "test_no_atlas.obj"
        self.assertTrue(export_obj(box, path, atlas_packing=False))
        self.assertGreater(os.path.getsize(path), 0)

    def test_export_obj_without_uvs(self):
        """OBJ export without UVs omits vt/vn records and uses plain face indices."""
        box = Box(5, 5, 5)
        path = self.tmp_path / "test_no_uvs.obj"
        self.assertTrue(export_obj(box, path, include_uvs=False))
        with open(path) as f:
            lines = f.readlines()
        vt = sum(1 for l in lines if l.startswith("vt "))
        vn = sum(1 for l in lines if l.startswith("vn "))
        face_lines = [l.strip() for l in lines if l.startswith("f ")]
        self.assertEqual(vt, 0)
        self.assertEqual(vn, 0)
        self.assertGreater(len(face_lines), 0)
        for line in face_lines:
            self.assertNotIn("/", line)

    def test_export_obj_to_bytesio(self):
        """OBJ export to BytesIO produces valid content."""
        box = Box(10, 20, 30)
        buf = io.BytesIO()
        self.assertTrue(export_obj(box, buf))
        content = buf.getvalue().decode("utf-8")
        lines = content.splitlines()
        v_count = sum(1 for l in lines if l.startswith("v "))
        vt_count = sum(1 for l in lines if l.startswith("vt "))
        f_count = sum(1 for l in lines if l.startswith("f "))
        self.assertGreater(v_count, 0)
        self.assertEqual(v_count, vt_count)
        self.assertGreater(f_count, 0)

    def test_export_obj_atlas_gutter(self):
        """OBJ UV coordinates respect the requested packed-atlas gutter."""
        gutter = 0.05
        buffer = io.BytesIO()
        export_obj(Box(10, 20, 30), buffer, atlas_gutter=gutter)
        uvs = [
            tuple(map(float, line.split()[1:]))
            for line in buffer.getvalue().decode("utf-8").splitlines()
            if line.startswith("vt ")
        ]

        self.assertGreaterEqual(min(u for u, _ in uvs), gutter - 1e-9)
        self.assertGreaterEqual(min(v for _, v in uvs), gutter - 1e-9)


class TestExportGltfUVs(DirectApiTestCase):
    """Tests for glTF UV export via include_uvs parameter."""

    def test_gltf_with_uvs_has_texcoord(self):
        """glTF with include_uvs=True contains TEXCOORD_0."""
        box = Box(10, 20, 30)
        path = self.tmp_path / "test_uvs.gltf"
        export_gltf(box, path, binary=False)
        with open(path) as f:
            gltf = json.load(f)
        attrs = [
            p.get("attributes", {})
            for m in gltf.get("meshes", [])
            for p in m.get("primitives", [])
        ]
        has_texcoord = any("TEXCOORD_0" in a for a in attrs)
        self.assertTrue(has_texcoord)


if __name__ == "__main__":
    unittest.main()
