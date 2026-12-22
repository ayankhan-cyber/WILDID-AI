from pathlib import Path
import cv2
import numpy as np
from PIL import Image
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
        return image.convert("RGB")

    @torch.inference_mode()
    def detect(self, image):
        image = self.to_pil(image)
        inputs = self.processor(text=[["a photo of a tiger"]], images=image, return_tensors="pt").to(self.device)
        outputs = self.model(**inputs)
        # OWLv2 pads images to a square; target size must be the padded square.
        side = max(image.width, image.height)
        target_sizes = torch.tensor([[side, side]], device=self.device)
        results = self.processor.post_process_grounded_object_detection(
            outputs=outputs, target_sizes=target_sizes, threshold=self.threshold, text_labels=[["tiger"]]
        )[0]
        detections = []
        for box, score in zip(results["boxes"].cpu().tolist(), results["scores"].cpu().tolist()):
            x1, y1, x2, y2 = map(int, box)
            x1, x2 = max(0, min(x1, image.width - 1)), max(0, min(x2, image.width))
            y1, y2 = max(0, min(y1, image.height - 1)), max(0, min(y2, image.height))
            if x2 > x1 and y2 > y1:
                detections.append({"box": [x1, y1, x2, y2], "score": float(score), "label": "tiger"})
        return self._nms(detections)

    @staticmethod
    def _nms(dets, thr=0.5):
        from src.tracker import iou
        keep = []
        for d in sorted(dets, key=lambda d: d["score"], reverse=True):
            if all(iou(d["box"], k["box"]) < thr for k in keep):
                keep.append(d)
        return keep
