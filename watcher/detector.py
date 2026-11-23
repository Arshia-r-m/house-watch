"""Person detection with YOLO26n (OpenVINO, CPU)."""
from dataclasses import dataclass

import numpy as np
import openvino as ov
from PIL import Image


@dataclass
class Detection:
    score: float
    box: tuple  # (x1, y1, x2, y2) in image pixels


class PersonDetector:
    SIZE = 640

    def __init__(self, model_xml, min_conf=0.5, threads=2):
        core = ov.Core()
        # 2 threads: a frame takes ~45 ms; no need to occupy the whole CPU
        self.model = core.compile_model(model_xml, "CPU",
                                        {"INFERENCE_NUM_THREADS": str(threads)})
        self.out = self.model.output(0)
        self.min_conf = min_conf

    def detect(self, img):
        """People in `img`, best first."""
        w, h = img.size
        s = self.SIZE / max(w, h)
        nw, nh = round(w * s), round(h * s)
        px, py = (self.SIZE - nw) // 2, (self.SIZE - nh) // 2
        canvas = Image.new("RGB", (self.SIZE, self.SIZE), (114, 114, 114))
        canvas.paste(img.resize((nw, nh), Image.BILINEAR), (px, py))
        x = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        p = self.model([x])[self.out][0]  # (84, 8400): cx, cy, w, h, 80 class scores
        if p.shape[0] < p.shape[1]:
            p = p.T                       # -> (8400, 84)
        scores = p[:, 4]                  # class 0 = person
        keep = scores >= self.min_conf
        if not keep.any():
            return []
        b, sc = p[keep, :4], scores[keep]
        x1 = (b[:, 0] - b[:, 2] / 2 - px) / s
        y1 = (b[:, 1] - b[:, 3] / 2 - py) / s
        x2 = (b[:, 0] + b[:, 2] / 2 - px) / s
        y2 = (b[:, 1] + b[:, 3] / 2 - py) / s
        boxes = np.stack([x1, y1, x2, y2], 1).clip(0, [w, h, w, h])
        return [Detection(float(sc[i]), tuple(boxes[i].tolist())) for i in nms(boxes, sc)]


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
