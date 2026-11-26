"""Person detection with YOLO26n (OpenVINO, CPU).

OpenVINO is imported when a PersonDetector is created, not when the module is
loaded: only this detector needs it.
"""
from PIL import Image

from housewatch.detect.types import Detection, nms


class PersonDetector:
    SIZE = 640

    def __init__(self, model_xml, min_conf=0.5, threads=2):
        import numpy as np
        import openvino as ov

        core = ov.Core()
        # 2 threads: a frame takes ~45 ms; no need to occupy the whole CPU
        self.model = core.compile_model(model_xml, "CPU",
                                        {"INFERENCE_NUM_THREADS": str(threads)})
        self.out = self.model.output(0)
        self.min_conf = min_conf

    def detect(self, img):
        """People in `img`, best first."""
        import numpy as np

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
