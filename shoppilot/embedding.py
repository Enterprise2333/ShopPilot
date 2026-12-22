"""Optional BGE CPU inference. Network access only during explicit setup."""
import hashlib
import importlib.util
import os
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

MODEL = Path(__file__).resolve().parents[1] / "models" / "bge-small-zh-v1.5"
REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
FILES = {
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
}


def installed():
    if not all(importlib.util.find_spec(name) for name in ("onnxruntime", "tokenizers", "numpy")):
        return False
    return all((MODEL / Path(name).name).is_file() for name in FILES)


def prepare():
    MODEL.mkdir(exist_ok=True, parents=True)
    for name, digest in FILES.items():
        dest = MODEL / Path(name).name
        if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        url = f"https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/{REVISION}/{name}"
        with urlopen(url, timeout=90) as response:
            data = response.read(32_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"模型文件校验失败 {name}")
        with NamedTemporaryFile(dir=MODEL, delete=False) as f:
            f.write(data)
        os.replace(f.name, dest)


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    for name, digest in FILES.items():
        path = MODEL / Path(name).name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("模型文件校验失败，请重新安装。")
    tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(MODEL / "model_quantized.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session


def embed(text, *, query=False):
    import numpy as np
    tokenizer, session = encoder()
    if query:
        text = "为这个句子生成表示以用于检索相关文章：" + text
    encoded = tokenizer.encode(text)
    inputs = {"input_ids": [encoded.ids], "attention_mask": [encoded.attention_mask],
              "token_type_ids": [encoded.type_ids]}
    vector = session.run(None, {k: np.asarray(v, dtype=np.int64) for k, v in inputs.items()})[0][0, 0]
    return (vector / np.linalg.norm(vector)).tolist()
