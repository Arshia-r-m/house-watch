# Model setup

On Linux, run `sh scripts/download-models.sh` from the project root. Add
`--with-llm` only if you want descriptions (approximately 1.9 GB more disk
space). Downloads are checked against `deploy/models.sha256`; an existing file
that does not match is reported and left untouched.

The detector uses the OpenVINO export, not the downloaded `.pt` file directly.
In a separate Python environment with `ultralytics==8.4.208` and
`openvino==2026.4.1`, run this from the project root:

```sh
yolo export model=models/yolo26n.pt format=openvino imgsz=640 \
  nms=None dynamic=False quantize=16
```

The expected output is `models/yolo26n_openvino_model/yolo26n.xml` and its
companion `.bin`. The expected tensor layout is `1 × 84 × 8400`. Keep the
checkpoint and exported weights out of git.
For this Ultralytics release, `nms=False` selects the end-to-end head; omit
`nms` or set `nms=None` to get the raw output House Watch expects.

- [YOLO26n upstream assets](https://github.com/ultralytics/assets/releases/tag/v8.4.0) —
  see [Ultralytics licensing](https://www.ultralytics.com/license).
- [Unsloth Qwen3.5-2B GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) —
  the pinned upstream model card lists Apache-2.0.
