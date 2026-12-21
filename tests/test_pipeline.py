"""File-camera pipeline with real inference and transport encoders, no external network."""
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from housewatch.cli import wire
from housewatch.config import Settings
from housewatch.core import Watcher
from housewatch.detect import PersonDetector
from housewatch.members import MemberStore
from housewatch.notify.telegram import TelegramAPI, TelegramNotifier


@unittest.skipUnless(importlib.util.find_spec("openvino"), "requires OpenVINO")
class PipelineTests(unittest.TestCase):
    def test_loading_the_detector_opens_no_network_connection(self):
        """The README promises no usage statistics: the detector library ships an
        opt-in telemetry helper that must never be started by House Watch."""
        import socket

        import openvino as ov

        def refuse(*args, **kwargs):
            raise AssertionError("the detector tried to open a network connection")

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(socket.socket, "connect", refuse), \
                patch.object(socket, "create_connection", refuse), \
                patch.object(socket, "getaddrinfo", refuse):
            model_file = Path(directory) / "fixture.xml"
            output = ov.opset13.constant(np.zeros((1, 84, 8400), dtype=np.float32))
            inputs = [ov.opset13.parameter((1, 3, 640, 640), name="image")]
            ov.save_model(ov.Model([output], inputs, "synthetic-detector"), model_file)
            detector = PersonDetector(str(model_file))
            detector.detect(Image.new("RGB", (64, 48), "white"))

    def test_demo_frame_creates_photo_and_description_for_the_admin(self):
        import openvino as ov

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            demo = work / "demo.png"
            Image.new("RGB", (128, 96), color="white").save(demo)
            model_file = work / "fixture.xml"
            tensor = np.zeros((1, 84, 8400), dtype=np.float32)
            tensor[0, :5, 0] = [320, 320, 160, 320, 0.9]
            image_input = ov.opset13.parameter((1, 3, 640, 640), name="image")
            model = ov.Model([ov.opset13.constant(tensor)], [image_input], "synthetic-detector")
            ov.save_model(model, model_file)
            settings = Settings(camera_source=demo.as_uri(), model_xml=str(model_file),
                                data_dir=work, describe=True)
            camera, detector, describer = wire(settings)
            api = TelegramAPI("test-only")
            notifier = TelegramNotifier(api, MemberStore(work / "members.json", "42"))
            watcher = Watcher(camera, detector, describer, notifier, check_interval=300,
                              capture_seconds=0.2, frame_every=2, summary_interval=3600,
                              data_dir=work, keep_alert_days=30)
            sent = []

            def fake_open(request, timeout):
                method = request.full_url.rsplit("/", 1)[-1]
                sent.append((method, request.data))
                responses = {
                    "sendPhoto": {"result": {"message_id": 7}},
                    "completions": {"choices": [
                        {"message": {"content": json.dumps({
                            "person_present": True,
                            "description": "A test person-shaped detection."})}}]},
                    "sendMessage": {"result": {"message_id": 8}},
                }
                return io.BytesIO(json.dumps(responses[method]).encode())

            with patch("urllib.request.urlopen", side_effect=fake_open):
                watcher._check(False)
            self.assertEqual(watcher.status().last.outcome, "person")
            self.assertEqual([method for method, _ in sent],
                             ["completions", "sendPhoto", "sendMessage"])
            self.assertIn(b"Content-Type: image/jpeg", sent[1][1])
            self.assertIn(b"data:image/jpeg;base64,", sent[0][1])
            self.assertIn(b"reply_to_message_id=7", sent[2][1])
            self.assertEqual(len(list((work / "alerts").glob("*.jpg"))), 1)
