"""Single Metal owner. Isolated interpreter, JSON lines over private pipes only."""

import base64
import io
import json
import sys
from pathlib import Path

import mlx.core as mx
import mlx.nn as nn
from mlx_vlm import load, stream_generate
from mlx_vlm.prompt_utils import apply_chat_template
from mlx_vlm.utils import prepare_inputs
from mlx_vlm.vision_cache import processed_image_key
from PIL import Image


class LastFrame(nn.Module):
    """Cache the complete Qwen tower result, including its deep-stack features."""

    def __init__(self, tower):
        super().__init__()
        self.tower = tower
        self._key = None
        self._features = None
        self.hits = 0

    @property
    def patch_embed(self):
        return self.tower.patch_embed

    def __call__(self, pixels, grid):
        key = processed_image_key(pixels, grid)
        if key == self._key:
            self.hits += 1
            return self._features
        features = self.tower(pixels, grid)
        mx.eval(features)
        self._features = features
        self._key = key
        return features


def emit(**fields):
    print(json.dumps(fields), flush=True)


class Worker:
    def __init__(self, folder):
        if not folder.is_dir() or not mx.metal.is_available():
            raise RuntimeError("Missing model folder or Metal GPU")
        self.model, self.processor = load(str(folder), trust_remote_code=False)
        self.encoder = LastFrame(self.model.vision_tower)
        self.model.vision_tower = self.encoder

    def run(self, request):
        images = []
        for raw in request["images"]:
            with Image.open(io.BytesIO(base64.b64decode(raw))) as image:
                if image.width * image.height > 16_000_000:
                    raise ValueError("Frame too large")
                image.thumbnail((1024, 1024))
                images.append(image.convert("RGB"))
        prompt = apply_chat_template(self.processor, self.model.config, request["messages"], num_images=len(images))
        if request["op"] == "observe":
            data = prepare_inputs(
                self.processor, images=images, prompts=prompt, image_token_index=self.model.config.image_token_index
            )
            pixels = data["pixel_values"].astype(self.encoder.patch_embed.proj.weight.dtype)
            self.encoder(pixels, data["image_grid_thw"])
            emit(done=True)
            return

        before = self.encoder.hits
        for part in stream_generate(
            self.model,
            self.processor,
            prompt,
            image=images or None,
            temperature=0,
            max_tokens=request["limit"],
            skip_special_tokens=True,
        ):
            if part.text:
                if request["op"] == "step" and "\n" in part.text:
                    emit(delta=part.text.partition("\n")[0] + "\n")
                    break
                emit(delta=part.text)
        emit(
            done=True,
            cached=self.encoder.hits > before,
            prompt=part.prompt_tokens,
            output=part.generation_tokens,
            truncated=part.generation_tokens >= request["limit"],
        )


def main():
    worker = Worker(Path(sys.argv[1]))
    emit(ready=True)
    for line in sys.stdin:
        try:
            worker.run(json.loads(line))
        except Exception as exc:
            # Do not include the request, screen, or model response in diagnostics.
            emit(error=type(exc).__name__)
            return


if __name__ == "__main__":
    main()
