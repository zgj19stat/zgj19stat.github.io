"""SPECTER encodes each title [SEP] abstract locally in one pinned space."""
import hashlib
import os
import re

import numpy as np
from .transport import save

MODEL = "sentence-transformers/allenai-specter"
REVISION = "2c68eeca61259b2dd70c3f2628219f925df7031a"


def input_text(title, abstract):
    """The cache key identifies the exact input text, independently of vector similarity."""
    return (title + " [SEP] " + abstract).strip()


class Encoder:
    def __init__(self, directory, model, offline=False):
        if model != MODEL:
            raise ValueError("Pin the new model revision before re-embedding")
        self.directory = directory / REVISION
        self.model = None
        self.offline = offline

    def encode(self, records):
        if any("abstract" not in r for r in records):
            # Archived candidates carry the exact vector used before their source text was discarded.
            fresh = [r for r in records if "abstract" in r]
            encoded = iter(self.encode(fresh)) if fresh else iter(())
            vectors = []
            for record in records:
                if "abstract" in record:
                    vectors.append(next(encoded))
                    continue
                ref = record["embedding"]
                if not re.fullmatch(REVISION + r"/[0-9a-f]{64}\.f16", ref):
                    raise ValueError("Unknown archived embedding")
                v = np.fromfile(self.directory.parent / ref, dtype="<f2").astype("float32")
                if v.shape != (768,) or not abs(np.linalg.norm(v) - 1) < .002:
                    raise ValueError("Invalid archived SPECTER vector")
                vectors.append(v)
            return np.asarray(vectors)
        vectors, missing = {}, {}
        for r in records:
            text = input_text(r["title"], r["abstract"])
            fingerprint = hashlib.sha256(text.encode()).hexdigest()
            path = self.directory / (fingerprint + ".f16")
            r["embedding"] = f"{REVISION}/{fingerprint}.f16"
            if path.exists():
                v = np.fromfile(path, dtype="<f2").astype("float32")
                if v.shape == (768,) and abs(np.linalg.norm(v) - 1) < .002:
                    vectors[text] = v
                    continue
            missing[text] = path
        if missing:
            from sentence_transformers import SentenceTransformer
            if self.model is None:
                local = os.environ.get("HYPERLENS_MODEL_DIR")
                self.model = SentenceTransformer(local or MODEL, revision=None if local else REVISION,
                                                 device="cpu", local_files_only=self.offline, trust_remote_code=False)
            texts = list(missing)
            arr = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False, batch_size=8)
            for t, vector in zip(texts, arr):
                if vector.shape != (768,) or not np.isclose(np.linalg.norm(vector), 1., atol=.001):
                    raise ValueError("Invalid SPECTER output")
                v = vector.astype("<f2")
                save(missing[t], v.tobytes())
                vectors[t] = v.astype("float32")
        return np.asarray([vectors[(r["title"] + " [SEP] " + r["abstract"]).strip()] for r in records])
