"""Fetch only the two reviewed BGE artifacts. Verify both before installation."""

from pathlib import Path
import os, hashlib, requests
from settings import DATA

FILES = {
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}


def prepare():
    root = DATA / "anime-meta/bge"
    root.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = root / Path(name).name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        temp = path.with_suffix(".part")
        for prefix in (
            "https://www.modelscope.cn/models/Xenova/bge-small-zh-v1.5/resolve/master/",
            "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/main/",
            "https://hf-mirror.com/Xenova/bge-small-zh-v1.5/resolve/main/",
        ):
            try:
                with requests.get(prefix + name, stream=True, timeout=(10, 50)) as r:
                    r.raise_for_status()
                    with temp.open("wb") as f:
                        for chunk in r.iter_content(262144):
                            if f.tell() + len(chunk) > 40000000:
                                raise ValueError()
                            f.write(chunk)
                if hashlib.sha256(temp.read_bytes()).hexdigest() != digest:
                    continue
                os.replace(temp, path)
                break
            except (requests.RequestException, ValueError):
                pass
            finally:
                temp.unlink(missing_ok=True)
        else:
            raise RuntimeError("Could not verify " + name)


if __name__ == "__main__":
    prepare()
