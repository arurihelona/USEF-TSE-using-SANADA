import os
import sys
import time
import json
import platform
from pathlib import Path

def run_verification():
    report = {}

    # 1. Python Environment & Versions
    report["python"] = {
        "version": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "architecture": platform.architecture()[0],
    }

    import numpy as np
    import scipy
    import scipy.io.wavfile as wavfile
    import torch
    import torchaudio
    import fastapi
    import uvicorn
    import multipart
    import pydantic
    import starlette

    report["packages"] = {
        "torch": torch.__version__,
        "torchaudio": torchaudio.__version__,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "fastapi": fastapi.__version__,
        "uvicorn": uvicorn.__version__,
        "python_multipart": getattr(multipart, "__version__", "installed"),
        "pydantic": pydantic.__version__,
        "starlette": starlette.__version__,
    }

    # 2. CUDA & GPU Verification
    cuda_avail = torch.cuda.is_available()
    report["cuda"] = {
        "is_available": cuda_avail,
        "cuda_version_torch": torch.version.cuda,
        "device_count": torch.cuda.device_count() if cuda_avail else 0,
    }
    if cuda_avail:
        dev_idx = 0
        props = torch.cuda.get_device_properties(dev_idx)
        report["cuda"]["device_name"] = torch.cuda.get_device_name(dev_idx)
        report["cuda"]["device_capability"] = f"{props.major}.{props.minor}"
        report["cuda"]["total_memory_gb"] = round(props.total_memory / (1024**3), 2)
        report["cuda"]["allocated_memory_mb"] = round(torch.cuda.memory_allocated(dev_idx) / (1024**2), 2)

    # 3. Import Test for Backend Dependencies
    backend_imports = {}
    modules_to_test = [
        "fastapi", "uvicorn", "multipart", "starlette", "pydantic",
        "torch", "torch.nn", "torchaudio", "torchaudio.transforms",
        "scipy.io.wavfile", "numpy", "json", "uuid", "shutil"
    ]
    all_imports_passed = True
    for mod in modules_to_test:
        try:
            __import__(mod)
            backend_imports[mod] = "OK"
        except Exception as e:
            backend_imports[mod] = f"FAILED: {str(e)}"
            all_imports_passed = False
    report["backend_imports"] = {
        "all_passed": all_imports_passed,
        "details": backend_imports,
    }

    # 4. Checkpoint Loading Test
    ckpt_path = Path(r"D:\3rd_yr_PS\Acoustic_PS\USEF_TSE_FullStack_Reference\usef tse project\backend\checkpoints\best_sanada_usef.pt")
    report["checkpoint"] = {
        "path": str(ckpt_path),
        "exists": ckpt_path.exists(),
        "size_bytes": ckpt_path.stat().st_size if ckpt_path.exists() else 0,
        "size_mb": round(ckpt_path.stat().st_size / (1024**2), 2) if ckpt_path.exists() else 0,
    }

    if ckpt_path.exists():
        ckpt_data = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
        report["checkpoint"]["keys"] = list(ckpt_data.keys())
        if "epoch" in ckpt_data:
            report["checkpoint"]["epoch"] = ckpt_data["epoch"]
        if "val_loss" in ckpt_data:
            report["checkpoint"]["val_loss"] = float(ckpt_data["val_loss"])
        if "val_sisnr" in ckpt_data:
            report["checkpoint"]["val_sisnr_db"] = float(ckpt_data["val_sisnr"])

    # 5. Model Inference Test
    backend_dir = Path(r"D:\3rd_yr_PS\Acoustic_PS\USEF_TSE_FullStack_Reference\usef tse project\backend")
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    from inference import USEFExtractor

    extractor = USEFExtractor(checkpoint_path=str(ckpt_path))
    report["extractor_initialization"] = {
        "model_status": extractor.model_status,
        "status_detail": extractor.status_detail,
        "device": str(extractor.device),
        "total_parameters": sum(p.numel() for p in extractor.model.parameters()) if extractor.model else 0,
    }

    mix_sample = backend_dir / "samples" / "mixed_speaker.wav"
    ref_sample = backend_dir / "samples" / "speaker_a_ref.wav"
    out_sample = backend_dir / "temp" / "final_verification_output.wav"

    start_time = time.perf_counter()
    res = extractor.extract(str(mix_sample), str(ref_sample), str(out_sample))
    inf_time = time.perf_counter() - start_time

    # Inspect generated WAV
    sr, audio_data = wavfile.read(str(out_sample))
    audio_float = audio_data.astype(np.float32) / 32768.0
    peak = float(np.max(np.abs(audio_float)))
    rms = float(np.sqrt(np.mean(audio_float**2)))
    duration_sec = len(audio_data) / sr

    report["inference_test"] = {
        "status": "PASS",
        "output_path": str(out_sample),
        "sample_rate": sr,
        "duration_sec": round(duration_sec, 2),
        "total_samples": len(audio_data),
        "peak_amplitude": round(peak, 4),
        "rms_energy": round(rms, 4),
        "is_non_silent": bool(rms > 1e-4),
        "no_clipping": bool(peak <= 0.99),
        "inference_wall_time_sec": round(inf_time, 2),
    }

    # 6. Backend HTTP Endpoint Check (Live or Test Handler)
    from app import get_status, list_samples
    status_resp = get_status()
    samples_resp = list_samples()
    report["fastapi_endpoint_test"] = {
        "status_endpoint": status_resp,
        "samples_endpoint": samples_resp,
        "app_ready": status_resp.get("status") == "ready",
    }

    # Output formatted report
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    run_verification()
