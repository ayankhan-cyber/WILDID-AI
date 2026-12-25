# One-shot environment setup for WildID-AI (Windows PowerShell). Run: .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path venv)) { py -3.14 -m venv venv }
$py = ".\venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
# CUDA 12.8 build (needed for RTX 50-series); falls back to CPU wheels if it fails
& $py -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
if ($LASTEXITCODE -ne 0) { & $py -m pip install torch torchvision }
& $py -m pip install -r requirements.txt
foreach ($d in "data\gallery","data\videos","data\reid_train","data\reid_eval","data\cache","data\outputs","database","models","logs") {
    New-Item -ItemType Directory -Force $d | Out-Null
}
& $py -m src.profile_db
# Pre-download model weights so the first app run is fast
& $py -c "from transformers import Owlv2Processor, Owlv2ForObjectDetection, AutoImageProcessor, AutoModel; import config; Owlv2Processor.from_pretrained(config.DETECTOR_MODEL_ID); Owlv2ForObjectDetection.from_pretrained(config.DETECTOR_MODEL_ID); AutoImageProcessor.from_pretrained(config.REID_BACKBONE_ID); AutoModel.from_pretrained(config.REID_BACKBONE_ID); print('weights cached')"
# Live streaming (MediaMTX + ffmpeg) and the YOLO animal-gate weights
.\setup_streaming.ps1
& $py -c "from src.gate import ensure_yolo_weights; print('YOLO weights:', ensure_yolo_weights())"
& $py -m pytest -q
Write-Host "Done. Start the app with: .\run.ps1"
