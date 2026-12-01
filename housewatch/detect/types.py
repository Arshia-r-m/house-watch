"""What a detection is. Pure numpy, so the rest of the package (and the unit
tests) can talk about detections without OpenVINO."""
from dataclasses import dataclass

import numpy as np


@dataclass
class Detection:
    score: float
    box: tuple  # (x1, y1, x2, y2) in image pixels


def nms(boxes, scores, iou=0.5):
    """Drop boxes that overlap a higher-scoring box by more than `iou`."""
    order, keep = scores.argsort()[::-1], []
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        order = rest[inter / (area[i] + area[rest] - inter + 1e-9) <= iou]
    return keep
