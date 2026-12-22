"""Re-ID evaluation metrics (numpy only)."""
import numpy as np


def rank_and_map(q_embs, q_ids, g_embs, g_ids, ks=(1, 5)):
    """Closed-set CMC (rank-k) and mAP. Embeddings must be L2-normalised."""
    sims = np.asarray(q_embs) @ np.asarray(g_embs).T
    g_ids = np.asarray(g_ids)
    hits = {k: 0 for k in ks}
    aps = []
    for i, qid in enumerate(q_ids):
        order = np.argsort(-sims[i])
        match = (g_ids[order] == qid)
        if not match.any():
            continue
        first = int(np.argmax(match))
        for k in ks:
            hits[k] += int(first < k)
        prec = np.cumsum(match) / (np.arange(len(match)) + 1)
        aps.append(float((prec * match).sum() / match.sum()))
    n = max(len(aps), 1)
    return {**{f"rank{k}": hits[k] / n for k in ks}, "mAP": float(np.mean(aps)) if aps else 0.0, "n_queries": len(aps)}


def sweep_thresholds(known, unknown, thresholds, margin):
    """known/unknown: lists of match_embedding-style (best_id, score, delta, true_id) tuples.

    A known query is 'correct' if accepted with the right id; an unknown query is
    'correct' if rejected. Returns per-threshold stats."""
    rows = []
    for t in thresholds:
        ok_known = sum(1 for bid, s, d, tid in known if s >= t and d >= margin and bid == tid)
        wrong_known = sum(1 for bid, s, d, tid in known if s >= t and d >= margin and bid != tid)
        false_accept = sum(1 for bid, s, d, _ in unknown if s >= t and d >= margin)
        rows.append({"threshold": float(t),
                     "known_correct_rate": ok_known / max(len(known), 1),
                     "known_wrong_rate": wrong_known / max(len(known), 1),
                     "unknown_false_accept_rate": false_accept / max(len(unknown), 1)})
    return rows
