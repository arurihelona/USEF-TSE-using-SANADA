import os
import sys
from pathlib import Path
from typing import Tuple, Dict, Any, Optional, Union, List
import numpy as np
import scipy.io.wavfile as wavfile
import torch
import torch.nn as nn
import torchaudio

# Add src to sys.path
SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from model import build_usef_tfgridnet
from dataset import apply_energy_vad

def compute_sisnr(x: torch.Tensor, s: torch.Tensor, eps: float = 1e-8) -> float:
    """
    Scale-Invariant Signal-to-Noise Ratio (SI-SNR) in dB.
    x: estimated waveform tensor [1, T] or [T]
    s: clean target reference tensor [1, T] or [T]
    """
    s = s.to(x.device)
    if x.dim() == 1:
        x = x.unsqueeze(0)
    if s.dim() == 1:
        s = s.unsqueeze(0)
    
    min_len = min(x.shape[-1], s.shape[-1])
    x = x[:, :min_len]
    s = s[:, :min_len]

    x_zm = x - torch.mean(x, dim=-1, keepdim=True)
    s_zm = s - torch.mean(s, dim=-1, keepdim=True)

    s_norm_sq = torch.sum(s_zm ** 2, dim=-1, keepdim=True) + eps
    t = torch.sum(x_zm * s_zm, dim=-1, keepdim=True) * s_zm / s_norm_sq
    n = x_zm - t

    t_norm = torch.norm(t, dim=-1) + eps
    n_norm = torch.norm(n, dim=-1) + eps

    sisnr_val = 20.0 * torch.log10(t_norm / n_norm)
    return float(sisnr_val.squeeze().cpu().item())

def load_audio_wav(file_path: str) -> Tuple[torch.Tensor, int]:
    """Loads a WAV file as a float32 torch tensor [1, T] in range [-1.0, 1.0]."""
    sr, data = wavfile.read(file_path)
    if data.ndim > 1:
        # Convert stereo to mono
        data = np.mean(data, axis=-1)
    
    if data.dtype == np.int16:
        float_data = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        float_data = data.astype(np.float32) / 2147483648.0
    elif data.dtype == np.uint8:
        float_data = (data.astype(np.float32) - 128.0) / 128.0
    else:
        float_data = data.astype(np.float32)

    tensor = torch.from_numpy(float_data).unsqueeze(0)
    return tensor, sr

def save_audio_wav(file_path: str, tensor: torch.Tensor, sample_rate: int = 16000):
    """Saves a torch tensor [1, T] or [T] as a 16-bit PCM WAV file."""
    os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
    np_data = tensor.squeeze().detach().cpu().numpy()
    
    # Peak limit to prevent hard clipping distortion
    peak = np.max(np.abs(np_data))
    if peak > 0.99:
        np_data = np_data / (peak + 1e-6) * 0.95
        
    int_data = (np.clip(np_data, -1.0, 1.0) * 32767.0).astype(np.int16)
    wavfile.write(file_path, sample_rate, int_data)


class USEFInferenceEngine:
    """
    Production-grade inference engine using the official USEF-TFGridNet pretrained model.
    Handles high-quality polyphase anti-aliasing resampling between SANADA (16 kHz)
    and USEF-TFGridNet native rate (8 kHz).
    """
    def __init__(
        self,
        checkpoint_path: Optional[str] = None,
        device: Optional[str] = None
    ):
        if device is None:
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        else:
            self.device = device
            
        if checkpoint_path is None:
            checkpoint_path = str(SRC_DIR.parent / "pretrained_model" / "usef_tfgridnet_wsj02mix.pth.tar")
            
        print(f"[USEFInferenceEngine] Loading model from: {checkpoint_path}")
        print(f"[USEFInferenceEngine] Target device: {self.device}")
        
        self.model = build_usef_tfgridnet(checkpoint_path=checkpoint_path, device=self.device)
        self.model.eval()

        # Polyphase anti-aliasing resamplers
        self.resample_16k_to_8k = torchaudio.transforms.Resample(
            orig_freq=16000,
            new_freq=8000,
            resampling_method="sinc_interp_hann"
        ).to(self.device)

        self.resample_8k_to_16k = torchaudio.transforms.Resample(
            orig_freq=8000,
            new_freq=16000,
            resampling_method="sinc_interp_hann"
        ).to(self.device)

    def extract_from_tensors(
        self,
        mix_16k: torch.Tensor,
        ref_16k: Union[torch.Tensor, List[torch.Tensor]],
        use_vad: bool = False
    ) -> torch.Tensor:
        """
        Runs target speaker extraction given 16 kHz tensors.
        Supports single reference tensor or list of multi-utterance reference tensors.
        Supports optional energy-based VAD silence stripping.
        Returns:
            extracted_16k: torch.Tensor [1, T] at 16 kHz
        """
        mix_16k = mix_16k.to(self.device)
        orig_len_16k = mix_16k.shape[-1]

        # 1. Prepare and pool reference audio(s)
        if isinstance(ref_16k, (list, tuple)):
            ref_8k_list = []
            for r in ref_16k:
                r = r.to(self.device)
                if r.dim() == 1:
                    r = r.unsqueeze(0)
                r_8k = self.resample_16k_to_8k(r)
                if use_vad:
                    r_8k = apply_energy_vad(r_8k, sr=8000)
                    if r_8k.dim() == 1:
                        r_8k = r_8k.unsqueeze(0)
                ref_8k_list.append(r_8k)
            ref_8k = torch.cat(ref_8k_list, dim=-1)
        else:
            ref_16k = ref_16k.to(self.device)
            if ref_16k.dim() == 1:
                ref_16k = ref_16k.unsqueeze(0)
            ref_8k = self.resample_16k_to_8k(ref_16k)
            if use_vad:
                ref_8k = apply_energy_vad(ref_8k, sr=8000)
                if ref_8k.dim() == 1:
                    ref_8k = ref_8k.unsqueeze(0)

        # 2. Anti-aliasing downsampling mixture to 8 kHz (model native domain)
        if mix_16k.dim() == 1:
            mix_16k = mix_16k.unsqueeze(0)
        mix_8k = self.resample_16k_to_8k(mix_16k)

        # 3. Model forward pass
        with torch.no_grad():
            est_8k = self.model(mix_8k, ref_8k)

        # 4. High-fidelity upsampling back to 16 kHz
        est_16k = self.resample_8k_to_16k(est_8k)

        # 5. Align length to original mixture length
        if est_16k.shape[-1] > orig_len_16k:
            est_16k = est_16k[:, :orig_len_16k]
        elif est_16k.shape[-1] < orig_len_16k:
            est_16k = torch.nn.functional.pad(est_16k, (0, orig_len_16k - est_16k.shape[-1]))

        return est_16k

    def extract_from_files(
        self,
        mix_path: str,
        ref_path: Union[str, List[str]],
        output_path: Optional[str] = None,
        use_vad: bool = False
    ) -> Dict[str, Any]:
        """Loads files, runs extraction, and optionally saves the output WAV."""
        mix_tensor, sr_mix = load_audio_wav(mix_path)
        if sr_mix != 16000:
            resample_fn = torchaudio.transforms.Resample(sr_mix, 16000).to(self.device)
            mix_tensor = resample_fn(mix_tensor.to(self.device))

        if isinstance(ref_path, (list, tuple)):
            ref_tensors = []
            for rp in ref_path:
                r_tens, sr_r = load_audio_wav(str(rp))
                if sr_r != 16000:
                    resample_fn = torchaudio.transforms.Resample(sr_r, 16000).to(self.device)
                    r_tens = resample_fn(r_tens.to(self.device))
                ref_tensors.append(r_tens)
            ref_input = ref_tensors
        else:
            ref_tensor, sr_ref = load_audio_wav(str(ref_path))
            if sr_ref != 16000:
                resample_fn = torchaudio.transforms.Resample(sr_ref, 16000).to(self.device)
                ref_tensor = resample_fn(ref_tensor.to(self.device))
            ref_input = ref_tensor

        est_16k = self.extract_from_tensors(mix_tensor, ref_input, use_vad=use_vad)

        if output_path is not None:
            save_audio_wav(output_path, est_16k, sample_rate=16000)

        return {
            "extracted_tensor": est_16k,
            "output_path": output_path,
            "sample_rate": 16000
        }
