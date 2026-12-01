import unittest
from unittest.mock import Mock

from housewatch.detect.detector import validate_output_shape


class DetectorShapeTests(unittest.TestCase):
    def test_expected_export(self):
        validate_output_shape(Mock(is_static=True, **{"to_shape.return_value": (1, 84, 8400)}))

    def test_end_to_end_export_is_rejected(self):
        shape = Mock(is_static=True, **{"to_shape.return_value": (1, 300, 6)})
        with self.assertRaisesRegex(ValueError, "expected"):
            validate_output_shape(shape)

    def test_dynamic_export_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "expected"):
            validate_output_shape(Mock(is_static=False))
