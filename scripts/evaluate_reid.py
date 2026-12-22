"""Evaluate re-ID and calibrate the accept threshold.

Dataset layout: <root>/<tiger-id>/*.jpg  (use a held-out set the model was NOT trained on).
For each known identity the last --query-frac of images become queries, the rest the gallery.
--unknown-frac of identities are removed from the gallery entirely: their images test open-set rejection.

Example: python scripts/evaluate_reid.py --data data/reid_eval
"""
import argparse, json, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from PIL import Image

import config
from src.metrics import rank_and_map, sweep_thresholds
from src.reid import Embedder, IMAGE_EXTS, match_embedding


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--query-frac", type=float, default=0.3)
    ap.add_argument("--unknown-frac", type=float, default=0.2)
    ap.add_argument("--margin", type=float, default=config.REID_MARGIN)
    ap.add_argument("--max-false-accept", type=float, default=0.05)
    a = ap.parse_args()

    ids = {d.name: sorted(p for p in d.iterdir() if p.suffix.lower() in IMAGE_EXTS)
           for d in sorted(Path(a.data).iterdir()) if d.is_dir()}
    ids = {k: v for k, v in ids.items() if len(v) >= 2}
    if len(ids) < 3:
        sys.exit("Need >= 3 identities with >= 2 images each")
    names = sorted(ids); random.Random(0).shuffle(names)
    n_unk = max(1, int(len(names) * a.unknown_frac))
    unknown_ids, known_ids = names[:n_unk], names[n_unk:]

    emb = Embedder()
    def embed(paths): return emb.embed_many([Image.open(p).convert("RGB") for p in paths])

    g_e, g_i, q_e, q_i, u_e = [], [], [], [], []
    for k in known_ids:
        nq = max(1, int(len(ids[k]) * a.query_frac))
        gal, qry = ids[k][:-nq], ids[k][-nq:]
        if not gal: continue
        g_e.append(embed(gal)); g_i += [k] * len(gal); q_e.append(embed(qry)); q_i += [k] * len(qry)
    for k in unknown_ids: u_e.append(embed(ids[k]))
    g_e, q_e, u_e = np.concatenate(g_e), np.concatenate(q_e), np.concatenate(u_e)

    print(f"known ids {len(known_ids)}, unknown ids {len(unknown_ids)}, gallery {len(g_i)}, "
          f"known queries {len(q_i)}, unknown queries {len(u_e)}")
    print("closed-set:", json.dumps(rank_and_map(q_e, q_i, g_e, g_i), indent=1))

    def stats(e, true):
        m = match_embedding(e, g_e, g_i, -1.0, -1.0, config.REID_TOPK)
        top = m["ranking"]
        best, score = top[0]
        delta = score - top[1][1] if len(top) > 1 else score
        return best, score, delta, true
    known = [stats(e, t) for e, t in zip(q_e, q_i)]
    unk = [stats(e, "UNKNOWN") for e in u_e]
    rows = sweep_thresholds(known, unk, np.linspace(0.3, 0.99, 70), a.margin)
    ok = [r for r in rows if r["unknown_false_accept_rate"] <= a.max_false_accept]
    best = max(ok, key=lambda r: r["known_correct_rate"]) if ok else None
    for r in rows[::7]: print({k: round(v, 3) for k, v in r.items()})
    if best:
        print(f"\nRecommended REID_THRESHOLD = {best['threshold']:.3f}  (false-accept <= {a.max_false_accept:.0%}, "
              f"known correct {best['known_correct_rate']:.1%})  -> set in config.py")
    else:
        print("\nNo threshold meets the false-accept target: the embedding does not separate unknown tigers well enough.")


if __name__ == "__main__":
    main()
