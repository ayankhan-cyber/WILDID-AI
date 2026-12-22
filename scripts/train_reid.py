"""Fine-tune DINOv2 + ArcFace head for tiger re-ID.

Dataset layout:  <root>/<tiger-id>/*.jpg   (one flank per id! e.g. T01_left, T01_right)
Example:  python scripts/train_reid.py --data data/reid_train --epochs 20
Hold out whole identities / cameras / dates for evaluation (see evaluate_reid.py) - never random images.
"""
import argparse, math, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import torch, torch.nn as nn, torch.nn.functional as F
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import transforms as T
from transformers import AutoImageProcessor, AutoModel

import config
from src.reid import IMAGE_EXTS


class FolderIds(Dataset):
    def __init__(self, root, tfm):
        self.items, self.classes = [], sorted(d.name for d in Path(root).iterdir() if d.is_dir())
        for ci, c in enumerate(self.classes):
            self.items += [(p, ci) for p in sorted((Path(root) / c).iterdir()) if p.suffix.lower() in IMAGE_EXTS]
        self.tfm = tfm

    def __len__(self): return len(self.items)

    def __getitem__(self, i):
        p, y = self.items[i]
        return self.tfm(Image.open(p).convert("RGB")), y


class ArcFace(nn.Module):
    def __init__(self, dim, n_classes, s=30.0, m=0.4):
        super().__init__()
        self.W, self.s, self.m = nn.Parameter(torch.randn(n_classes, dim) * 0.01), s, m

    def forward(self, x, y):
        cos = F.linear(F.normalize(x), F.normalize(self.W)).clamp(-1 + 1e-7, 1 - 1e-7)
        theta = torch.acos(cos)
        target = torch.cos(theta + self.m)
        onehot = F.one_hot(y, cos.size(1)).bool()
        return F.cross_entropy(self.s * torch.where(onehot, target, cos), y)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--embed-dim", type=int, default=256)
    ap.add_argument("--unfreeze-blocks", type=int, default=4)
    ap.add_argument("--out", default=str(config.REID_CHECKPOINT))
    a = ap.parse_args()
    random.seed(0); torch.manual_seed(0)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    proc = AutoImageProcessor.from_pretrained(config.REID_BACKBONE_ID)
    size = proc.crop_size["height"] if hasattr(proc, "crop_size") else 224
    # NOTE: no horizontal flip - it would turn a left flank into a (different) right flank.
    tfm = T.Compose([T.RandomResizedCrop(size, scale=(0.7, 1.0)), T.ColorJitter(0.4, 0.4, 0.3),
                     T.RandomGrayscale(0.2), T.GaussianBlur(5, (0.1, 1.5)), T.ToTensor(),
                     T.Normalize(proc.image_mean, proc.image_std)])
    ds = FolderIds(a.data, tfm)
    if len(ds.classes) < 2:
        sys.exit("Need at least 2 identity folders")
    dl = DataLoader(ds, batch_size=a.batch, shuffle=True, num_workers=2, drop_last=len(ds) > a.batch)

    backbone = AutoModel.from_pretrained(config.REID_BACKBONE_ID).to(dev)
    for p in backbone.parameters(): p.requires_grad = False
    for blk in backbone.encoder.layer[-a.unfreeze_blocks:]:
        for p in blk.parameters(): p.requires_grad = True
    for p in backbone.layernorm.parameters(): p.requires_grad = True
    head = nn.Linear(backbone.config.hidden_size, a.embed_dim, bias=False).to(dev)
    arc = ArcFace(a.embed_dim, len(ds.classes)).to(dev)
    params = [p for p in backbone.parameters() if p.requires_grad]
    opt = torch.optim.AdamW([{"params": params, "lr": a.lr},
                             {"params": list(head.parameters()) + list(arc.parameters()), "lr": a.lr * 50}],
                            weight_decay=1e-4)
    steps = a.epochs * len(dl)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: 0.5 * (1 + math.cos(math.pi * s / max(steps, 1))))
    print(f"{len(ds)} images, {len(ds.classes)} identities, device={dev}")
    for ep in range(a.epochs):
        backbone.train(); total = 0.0
        for x, y in dl:
            x, y = x.to(dev), y.to(dev)
            loss = arc(head(backbone(pixel_values=x).last_hidden_state[:, 0]), y)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step(); total += loss.item()
        print(f"epoch {ep + 1}/{a.epochs} loss {total / len(dl):.4f}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"backbone": {k: v.cpu() for k, v in backbone.state_dict().items()},
                "head": {k: v.cpu() for k, v in head.state_dict().items()},
                "embed_dim": a.embed_dim, "classes": ds.classes}, a.out)
    print("Saved", a.out)


if __name__ == "__main__":
    main()
