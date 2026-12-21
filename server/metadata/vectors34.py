"""Private document embeddings keyed by model revision and normalized text."""

from sources import *
import hashlib, sqlite3, unicodedata

os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
import numpy as np

VERSION = b"bge-small-zh-v1.5-int8/doc34.1|"


def documents(q):
    p = CACHE / ("bg_" + str(q["bg"]) + ".json")
    raw = (
        [("s", q["summary"])]
        + [("c", v[1]) for v in q.get("chars", [])[:4]]
        + [("r", s) for s in (read(p).get("texts", []) if p.is_file() else [])]
    )
    seen = set()
    for source, txt in raw:
        if not txt or not re.search("[一-龥]{4,}", txt):
            continue
        txt = " ".join(unicodedata.normalize("NFKC", txt).split())
        norm = re.sub(r"[\W_]+", "", txt).lower()
        if (source, norm) in seen:
            continue
        seen.add((source, norm))
        yield source, txt


def sections(texts):
    for i, (src, txt) in enumerate(texts):
        buf = ""
        pieces = []
        for part in re.split(r"(?<=[。？！!?；;])", txt):
            if not part:
                continue
            if len(buf) + len(part) > 78:
                if buf:
                    pieces.append(buf)
                    buf = ""
                while len(part) > 78:
                    cut = max([part.rfind(c, 30, 77) for c in "，,、：: "] + [-1]) + 1 or 76
                    pieces.append(part[:cut])
                    part = part[cut:]
            buf += part
        if buf:
            pieces.append(buf)
        for part in pieces[: {"s": 12, "c": 5, "r": 3}[src]]:
            if len(part.strip()) >= 4:
                yield (src, i, part.strip())


def key(txt):
    return hashlib.sha256(VERSION + txt.encode()).digest()[:18]


def load_model():
    global model, tok
    import onnxruntime as ort
    from tokenizers import Tokenizer

    so = ort.SessionOptions()
    so.intra_op_num_threads = 2
    so.inter_op_num_threads = 1
    model = ort.InferenceSession(
        "bge/model_quantized.onnx", sess_options=so, providers=["CPUExecutionProvider"]
    )
    tok = Tokenizer.from_file("bge/tokenizer.json")
    tok.enable_truncation(max_length=86)
    tok.enable_padding()


def embed(texts):
    rows = tok.encode_batch(texts)
    inputs = {
        k: np.asarray([getattr(r, v) for r in rows], dtype=np.int64)
        for k, v in [
            ("input_ids", "ids"),
            ("attention_mask", "attention_mask"),
            ("token_type_ids", "type_ids"),
        ]
    }
    vec = model.run(["last_hidden_state"], inputs)[0][:, 0, :]
    return vec / np.maximum(1.0e-8, np.linalg.norm(vec, axis=1, keepdims=True))


def database():
    db = sqlite3.connect("embeddings34.db", timeout=45)
    db.execute("CREATE TABLE IF NOT EXISTS vectors(k blob primary key,vec blob not null) without rowid")
    return db


def prepare(items, loaded=False):
    db = database()
    previous = {v[0] for v in db.execute("select k from vectors")}
    wanted = {key(txt): txt for texts in items.values() for src, i, txt in sections(texts)}
    todo = sorted([(txt, k) for k, txt in wanted.items() if k not in previous], key=lambda r: len(r[0]))
    print("BGE passages", len(wanted), "uncached", len(todo), flush=True)
    if todo and not loaded:
        load_model()
    t = time.monotonic()
    for i in range(0, len(todo), 48):
        batch = todo[i : i + 48]
        matrix = embed([v[0] for v in batch]).astype("<f2")
        db.executemany(
            "insert or ignore into vectors values(?,?)",
            [(k, arr.tobytes()) for (txt, k), arr in zip(batch, matrix)],
        )
        if i % 960 == 0 or i + 48 >= len(todo):
            db.commit()
            if i % 4800 == 0 or i + 48 >= len(todo):
                print(
                    "BGE progress", min(i + 48, len(todo)), round(time.monotonic() - t, 1), flush=True
                )
    db.close()


if __name__ == "__main__":
    prepare({k: list(documents(q)) for k, q in read("selected.json").items()})
