"""Finding people in a photo."""
from housewatch.detect.detector import PersonDetector
from housewatch.detect.types import Detection, nms

__all__ = ["Detection", "PersonDetector", "nms"]
