"""Tiger re-identification: embedding model + gallery matching.

Matching logic (`match_embedding`) is pure numpy so it can be tested without a model.
"""
from pathlib import Path
import numpy as np

import config

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def l2norm(x):
    x = np.asarray(x, dtype=np.float32)
    return x / max(float(np.linalg.norm(x)), 1e-12)


def unknown(reason, similarity=None, margin=None, ranking=None):
    return {"tiger_id": "UNKNOWN", "similarity": similarity, "margin": margin,
            "reason": reason, "ranking": ranking or []}


def match_embedding(query, ref_embs, ref_ids, threshold, margin, topk=2):
    """Open-set match. Per identity score = mean of its best `topk` reference similarities."""
    if len(ref_ids) == 0:
        return unknown("Reference gallery is empty")
    sims = np.asarray(ref_embs, dtype=np.float32) @ l2norm(query)
    per_id = {}
    for tid, s in zip(ref_ids, sims):
        per_id.setdefault(tid, []).append(float(s))
    scores = {tid: float(np.mean(sorted(v, reverse=True)[:topk])) for tid, v in per_id.items()}
    ranking = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best_id, best = ranking[0]
    delta = best - ranking[1][1] if len(ranking) > 1 else best  # single identity: no competitor
    if best >= threshold and delta >= margin:
        return {"tiger_id": best_id, "similarity": best, "margin": delta, "ranking": ranking[:5],
                "reason": "Similarity and margin criteria met; identity still requires expert validation"}
    return unknown("Insufficient similarity or separation from next candidate", best, delta, ranking[:5])


class Embedder:
    """DINOv2 backbone, optionally with a fine-tuned checkpoint from scripts/train_reid.py."""

    def __init__(self, model_id=config.REID_BACKBONE_ID, checkpoint=config.REID_CHECKPOINT, device=None):
        import torch
        from transformers import AutoImageProcessor, AutoModel
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = AutoImageProcessor.from_pretrained(model_id)
        self.model = AutoModel.from_pretrained(model_id)
        self.head = None
        self.tag = model_id
        checkpoint = Path(checkpoint) if checkpoint else None
        if checkpoint and checkpoint.exists():
            state = torch.load(checkpoint, map_location="cpu")
            self.model.load_state_dict(state["backbone"])
            self.head = torch.nn.Linear(self.model.config.hidden_size, state["embed_dim"], bias=False)
            self.head.load_state_dict(state["head"])
            self.head.to(self.device).eval()
            self.tag = f"{model_id}+ft:{checkpoint.stat().st_mtime_ns}"
        self.model.to(self.device).eval()

    def _forward(self, images):
        torch = self.torch
        inputs = self.processor(images=[im.convert("RGB") for im in images], return_tensors="pt").to(self.device)
        feats = self.model(**inputs).last_hidden_state[:, 0]
        if self.head is not None:
            feats = self.head(feats)
        return torch.nn.functional.normalize(feats, p=2, dim=1).cpu().numpy()

    def embed_many(self, images, batch_size=16):
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(images), batch_size):
                out.append(self._forward(images[i:i + batch_size]))
        return np.concatenate(out) if out else np.zeros((0, 1), np.float32)

    def embed(self, image):
        return self.embed_many([image])[0]


class Gallery:
    """Reference embeddings for data/gallery/<id>/*, cached on disk by (path, mtime, size, model tag)."""

    def __init__(self, gallery_dir=config.GALLERY_DIR, cache_dir=config.CACHE_DIR):
        self.gallery_dir, self.cache_path = Path(gallery_dir), Path(cache_dir) / "gallery_embeddings.npz"
        self.embs, self.ids = np.zeros((0, 1), np.float32), []

    def files(self):
        if not self.gallery_dir.exists():
            return []
        return [(d.name, p) for d in sorted(x for x in self.gallery_dir.iterdir() if x.is_dir())
                for p in sorted(d.iterdir()) if p.suffix.lower() in IMAGE_EXTS]

    def _load_cache(self, tag):
        if not self.cache_path.exists():
            return {}
        try:
            z = np.load(self.cache_path, allow_pickle=False)
            if str(z["tag"]) != tag:
                return {}
            return {str(k): (e, str(i)) for k, e, i in zip(z["keys"], z["embs"], z["ids"])}
        except Exception:
            return {}

    def build(self, embedder):
        from PIL import Image
        files = self.files()
        cache = self._load_cache(embedder.tag)
        keys, todo = [], []
        for tid, p in files:
            st = p.stat()
            key = f"{p.relative_to(self.gallery_dir).as_posix()}|{st.st_mtime_ns}|{st.st_size}"
            keys.append((key, tid))
            if key not in cache:
                todo.append((key, p))
        if todo:
            imgs, ok = [], []
            for key, p in todo:
                try:
                    with Image.open(p) as im:
                        imgs.append(im.convert("RGB").copy())
                    ok.append(key)
                except Exception:
                    continue
            for key, e in zip(ok, embedder.embed_many(imgs)):
                cache[key] = (e, dict(keys)[key])
        keys = [(k, t) for k, t in keys if k in cache]
        self.ids = [t for _, t in keys]
        self.embs = np.stack([cache[k][0] for k, _ in keys]) if keys else np.zeros((0, 1), np.float32)
        if todo and keys:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(self.cache_path, tag=embedder.tag, keys=np.array([k for k, _ in keys]),
                     embs=self.embs, ids=np.array(self.ids))
        return self

    def identities(self):
        out = {}
        for t in self.ids:
            out[t] = out.get(t, 0) + 1
        return out


class TigerReidentifier:
    """Visual-similarity re-identification. Output is a candidate match, not verified identity."""

    def __init__(self, gallery_dir=config.GALLERY_DIR, threshold=config.REID_THRESHOLD,
                 margin=config.REID_MARGIN, topk=config.REID_TOPK, embedder=None):
        self.threshold, self.margin, self.topk = float(threshold), float(margin), int(topk)
        self.embedder = embedder or Embedder()
        self.gallery = Gallery(gallery_dir).build(self.embedder)

    def refresh(self):
        self.gallery.build(self.embedder)

    def identify_embedding(self, emb):
        return match_embedding(emb, self.gallery.embs, self.gallery.ids, self.threshold, self.margin, self.topk)

    def identify(self, crop):
        return self.identify_embedding(self.embedder.embed(crop))
