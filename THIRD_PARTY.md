# Third-party components

House Watch's own source license is a separate decision from the terms for
its dependencies and models. Downloading a model separately does not by
itself establish that a particular distribution complies with its terms.
This list records upstream provenance; it does not grant rights.

| Component | Provenance and upstream terms |
| --- | --- |
| YOLO26n checkpoint and derived OpenVINO export | [Official release assets](https://github.com/ultralytics/assets/releases/tag/v8.4.0); the exporter metadata identifies AGPL-3.0. See [Ultralytics licensing](https://www.ultralytics.com/license). |
| Qwen3.5-2B quantization and vision projector | [Unsloth's pinned model card](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) lists Apache-2.0. |
| OpenVINO | [Upstream license](https://github.com/openvinotoolkit/openvino/blob/master/LICENSE). |
| go2rtc | [Upstream license](https://github.com/AlexxIT/go2rtc/blob/master/LICENSE); used as a separate container. |
| llama.cpp | [Upstream license](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE); used as a separate container. |

Model weights are not tracked by git or included in the watcher image.
See [model setup](deploy/models.md) for URLs and checksum verification. Before
public release, select the source license and confirm the notice, source,
and redistribution requirements for the exact artifacts being distributed.
