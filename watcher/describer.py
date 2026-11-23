"""Scene description by the local vision-language model (llama.cpp server, Qwen3.5-2B)."""
import base64
import json
import urllib.request

from imaging import to_jpeg

PROMPT = (
    "This is a frame from an indoor home security camera. A person detector "
    "flagged it. In at most 3 short sentences say: how many people are visible, "
    "what they look like (clothing, build), what they are doing (entering, "
    "walking, standing, carrying something) and whether anything looks "
    "suspicious. Do not guess who they are. If you see no person, say so."
)


class Describer:
    def __init__(self, url, prompt=PROMPT, timeout=240):
        self.url = f"{url}/v1/chat/completions"
        self.prompt = prompt
        self.timeout = timeout  # the model may first have to wake up and load

    def describe(self, img):
        data_uri = "data:image/jpeg;base64," + base64.b64encode(to_jpeg(img, 768)).decode()
        body = {
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": data_uri}},
                {"type": "text", "text": self.prompt},
            ]}],
            "max_tokens": 200,
            "temperature": 0.2,
            "chat_template_kwargs": {"enable_thinking": False},  # answer directly
        }
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)["choices"][0]["message"]["content"].strip()
