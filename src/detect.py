from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageOps
import torch
from transformers import Owlv2Processor, Owlv2ForObjectDetection

import config


class TigerDetector:
    """Open-vocabulary tiger detector. Scores are detector scores, not identity confidence."""

    def __init__(self, model_id=config.DETECTOR_MODEL_ID, threshold=config.DETECT_THRESHOLD, device=None):
        self.threshold = float(threshold)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = Owlv2Processor.from_pretrained(model_id)
        self.model = Owlv2ForObjectDetection.from_pretrained(model_id).to(self.device).eval()

    @staticmethod
    def to_pil(image):
        if isinstance(image, (str, Path)):
            image = Image.open(image)
        elif isinstance(image, np.ndarray):
            if image.ndim != 3 or image.shape[2] != 3:
                raise ValueError("Expected a 3-channel BGR image")
            image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        if not isinstance(image, Image.Image) or image.width < 2 or image.height < 2:
            raise ValueError("Invalid or empty image")
        return ImageOps.exif_transpose(image).convert("RGB")   # honour camera orientation

    def _run(self, image, queries):
        """Run OWLv2 once for `queries` (list of text prompts); return clamped raw boxes with the query index."""
        inputs = self.processor(text=[queries], images=image, return_tensors="pt").to(self.device)
        outputs = self.model(**inputs)
        # OWLv2 pads images to a square; target size must be the padded square.
        side = max(image.width, image.height)
        res = self.processor.post_process_grounded_object_detection(
            outputs=outputs, target_sizes=torch.tensor([[side, side]], device=self.device), threshold=self.threshold)[0]
        raw = []
        for box, score, lab in zip(res["boxes"].cpu().tolist(), res["scores"].cpu().tolist(), res["labels"].cpu().tolist()):
            x1, y1, x2, y2 = map(int, box)
            x1, x2 = max(0, min(x1, image.width - 1)), max(0, min(x2, image.width))
            y1, y2 = max(0, min(y1, image.height - 1)), max(0, min(y2, image.height))
            if x2 > x1 and y2 > y1:
                raw.append(([x1, y1, x2, y2], float(score), int(lab)))
        return raw

    @torch.inference_mode()
    def detect(self, image):
        image = self.to_pil(image)
        raw = self._run(image, ["a photo of a tiger"])
        return self._nms([{"box": b, "score": s, "label": "tiger"} for b, s, _ in raw])

    @torch.inference_mode()
    def detect_species(self, image, species, generic=True):
        """Open-vocabulary detection of several species at once.

        `species` = [(name, query_text), ...]. Each box gets the best-scoring species label. Boxes that only match the
        generic "an animal" query are labelled "Unknown" and never given a species. Zero-shot: NOT validated per species.
        """
        image = self.to_pil(image)
        queries = [(n, f"a photo of {q}") for n, q in species]
        if generic:
            queries.append(("Unknown", "a photo of an animal"))
        if not queries:
            return []
        raw = self._run(image, [q for _, q in queries])
        return self.merge_labels([{"box": b, "score": s, "label": queries[l][0]} for b, s, l in raw])

    @classmethod
    def merge_labels(cls, dets, thr=0.5):
        """Specific species win over the generic 'Unknown' box; overlapping specific boxes keep the best score."""
        from src.tracker import iou
        specific = cls._nms([d for d in dets if d["label"] != "Unknown"], thr)
        generic = [d for d in cls._nms([d for d in dets if d["label"] == "Unknown"], thr)
                   if all(iou(d["box"], k["box"]) < thr for k in specific)]
        return sorted(specific + generic, key=lambda d: d["score"], reverse=True)

    @staticmethod
    def _nms(dets, thr=0.5):
        from src.tracker import iou
        keep = []
        for d in sorted(dets, key=lambda d: d["score"], reverse=True):
            if all(iou(d["box"], k["box"]) < thr for k in keep):
                keep.append(d)
        return keep
