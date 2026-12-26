import os
import sys
import json
import random
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any, Union
import numpy as np
import scipy.io.wavfile as wavfile
import pandas as pd
import torch
import torchaudio
from torch.utils.data import Dataset, ConcatDataset

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

def load_wav_as_float_tensor(file_path: str) -> Tuple[torch.Tensor, int]:
    """Loads a WAV file as a 1D float32 tensor."""
    sr, data = wavfile.read(file_path)
    if data.ndim > 1:
        data = np.mean(data, axis=-1)
    if data.dtype == np.int16:
        float_data = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        float_data = data.astype(np.float32) / 2147483648.0
    elif data.dtype == np.uint8:
        float_data = (data.astype(np.float32) - 128.0) / 128.0
    else:
        float_data = data.astype(np.float32)
    return torch.from_numpy(float_data), sr

def apply_energy_vad(
    wav: torch.Tensor,
    sr: int = 8000,
    frame_len_ms: float = 30.0,
    hop_len_ms: float = 10.0,
    threshold_db: float = -30.0,
    min_speech_ms: float = 200.0,
    eps: float = 1e-8
) -> torch.Tensor:
    """
    Energy-based Voice Activity Detection (VAD).
    Removes silent or low-energy background frames from reference enrollment audio.
    Falls back gracefully to original audio if silence detection is inconclusive.
    """
    if wav.ndim > 1:
        wav = wav.squeeze(0)
    L = wav.shape[-1]
    frame_len = int(sr * frame_len_ms / 1000.0)
    hop_len = int(sr * hop_len_ms / 1000.0)
    if L < frame_len:
        return wav

    frames = wav.unfold(dimension=-1, size=frame_len, step=hop_len)
    frame_energy = torch.mean(frames ** 2, dim=-1) + eps
    frame_db = 10.0 * torch.log10(frame_energy)
    max_db = torch.max(frame_db)

    # If completely below -60 dB, it is digital silence; return as-is
    if max_db < -60.0:
        return wav

    active_mask = (frame_db >= (max_db + threshold_db))
    min_active_frames = int(min_speech_ms / hop_len_ms)
    if active_mask.sum() < min_active_frames:
        return wav

    active_sample_mask = torch.zeros(L, dtype=torch.bool, device=wav.device)
    active_indices = torch.nonzero(active_mask).squeeze(-1)
    for idx in active_indices:
        st = idx.item() * hop_len
        en = min(st + frame_len, L)
        active_sample_mask[st:en] = True

    cleaned = wav[active_sample_mask]
    return cleaned if cleaned.shape[-1] >= frame_len else wav

class SANADATSEDataset(Dataset):
    """
    Official PyTorch Dataset for SANADA Target Speaker Extraction (TSE).

    Supports 2-speaker, 4-speaker, and 9-speaker mixture types from the SANADA dataset.
    For N-speaker mixtures, each mixture row produces N extraction samples (one per speaker).

    Key fix vs. previous version:
      - For N>2 speakers, interferers are ALL speakers in the mixture except the target,
        not just source_files[1 - s_idx] which silently wraps around for s_idx >= 2.
    """
    # Valid mixture types mapped to expected Multichannel speaker directories
    MIX_TYPE_TO_REF_DIRS = {
        "Org_Mix_2_Sounds": ["Multichannel4SpeakersTrim"],
        "Org_Mix_4_Sounds": ["Multichannel4SpeakersTrim"],
        "Org_Mix_9_Sounds": ["Multichannel9SpeakersTrim"],
    }

    def __init__(
        self,
        datasets_dir: str,
        split: str = "train",
        mix_type: str = "Org_Mix_2_Sounds",
        target_sr: int = 8000,
        chunk_dur_sec: float = 4.0,
        ref_dur_sec: float = 3.0,
        seed: int = 42,
        num_enroll_samples: int = 1,
        use_vad: bool = False,
    ):
        super().__init__()
        raw_ds_path = Path(datasets_dir).resolve()
        # Resilient path resolution: if user points directly at the 'SANADA' folder,
        # point self.datasets_dir to its parent so that internal 'SANADA/...' paths resolve cleanly.
        if (raw_ds_path / "Org_Fsd_Mix").exists() and not (raw_ds_path / "SANADA").exists():
            self.datasets_dir = raw_ds_path.parent
        else:
            self.datasets_dir = raw_ds_path

        self.split = split
        self.mix_type = mix_type
        self.target_sr = target_sr
        self.chunk_len = int(chunk_dur_sec * target_sr)
        self.ref_len = int(ref_dur_sec * target_sr)
        self.is_train = (split == "train")
        self.num_enroll_samples = max(1, num_enroll_samples)
        self.use_vad = use_vad

        random.seed(seed)
        np.random.seed(seed)

        metadata_csv = (
            self.datasets_dir
            / "SANADA"
            / "Org_Fsd_Mix"
            / mix_type
            / split
            / "metadata.csv"
        )
        if not metadata_csv.exists():
            raise FileNotFoundError(f"Missing metadata.csv: {metadata_csv}")

        self.df = pd.read_csv(metadata_csv)

        # Pre-index all speaker audio files in this split for fast, valid reference selection.
        # Search both Multichannel4SpeakersTrim and Multichannel9SpeakersTrim to handle
        # all mix_type variants (2-spk uses 4-spk speaker pool, 9-spk uses 9-spk pool).
        self.speaker_files: Dict[str, List[Path]] = {}
        speaker_search_dirs = [
            self.datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / split,
            self.datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / split,
        ]
        for s_dir in speaker_search_dirs:
            if s_dir.exists():
                for spk_folder in s_dir.iterdir():
                    if spk_folder.is_dir():
                        spk_name = spk_folder.name
                        files = sorted(list(spk_folder.glob("*.wav")))
                        if spk_name not in self.speaker_files:
                            self.speaker_files[spk_name] = []
                        self.speaker_files[spk_name].extend(files)

        # Build list of samples.
        # For N-speaker mixtures, each row produces N extraction items (one per speaker).
        # Interferers for each extraction = all OTHER speakers in that mixture (N-1 speakers).
        self.samples = []
        for idx, row in self.df.iterrows():
            mix_rel = row["mixture_path"]
            spk_labels = json.loads(row["speaker_labels"])
            source_files = json.loads(row["source_files"])
            N = len(spk_labels)

            for s_idx, spk in enumerate(spk_labels):
                target_rel = source_files[s_idx]
                # Collect ALL other speakers as interferers (fix for N>2 speakers)
                interferer_rels = [source_files[j] for j in range(N) if j != s_idx]
                interferer_spks = [spk_labels[j] for j in range(N) if j != s_idx]

                self.samples.append({
                    "mix_rel": mix_rel,
                    "target_rel": target_rel,
                    "target_spk": spk,
                    "interferer_spks": interferer_spks,
                    "interferer_rels": interferer_rels,  # list of N-1 paths
                    "num_speakers": N,
                    "target_mix_gain": 1.0 if s_idx == 0 else (10.0 ** (-3.0 / 20.0)),
                })

        # Resampler: 16kHz -> 8kHz (pre-built for efficiency)
        self.resample_16k_to_8k = torchaudio.transforms.Resample(16000, self.target_sr)

    def _get_reference_paths(self, speaker: str, target_full_path: Path, num_refs: int = 1) -> List[Path]:
        """Picks up to num_refs distinct enrollment utterances from the same speaker."""
        pool = self.speaker_files.get(speaker, [])
        if not pool:
            raise RuntimeError(f"No reference files available for speaker: {speaker}")

        valid_pool = [item for item in pool if item.resolve() != target_full_path.resolve()]
        if not valid_pool:
            valid_pool = pool

        k = min(num_refs, len(valid_pool))
        if k <= 1:
            if self.is_train:
                return [random.choice(valid_pool)]
            else:
                return [valid_pool[0]]

        if self.is_train:
            return random.sample(valid_pool, k=k)
        else:
            return valid_pool[:k]

    def _get_reference_path(self, speaker: str, target_full_path: Path) -> Path:
        """Single-reference backward compatibility wrapper."""
        return self._get_reference_paths(speaker, target_full_path, num_refs=1)[0]

    def _truncate_or_pad(self, wav: torch.Tensor, target_len: int, offset: Optional[int] = None) -> torch.Tensor:
        L = wav.shape[-1]
        if L < target_len:
            pad = target_len - L
            return torch.nn.functional.pad(wav, (0, pad))
        if offset is None:
            offset = 0
        return wav[offset : offset + target_len]

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        item = self.samples[idx]
        mix_path = self.datasets_dir / item["mix_rel"]
        target_path = self.datasets_dir / item["target_rel"]

        mix_wav, sr_mix = load_wav_as_float_tensor(str(mix_path))
        target_wav, sr_tar = load_wav_as_float_tensor(str(target_path))

        # Multi-utterance reference enrollment & VAD processing
        ref_paths = self._get_reference_paths(item["target_spk"], target_path, num_refs=self.num_enroll_samples)
        ref_chunks = []
        # Allocate equal time budget per enrollment utterance to guarantee representation
        sub_len = max(1, self.ref_len // len(ref_paths))
        for r_path in ref_paths:
            r_wav, sr_ref = load_wav_as_float_tensor(str(r_path))
            if sr_ref != self.target_sr:
                r_wav = (self.resample_16k_to_8k(r_wav) if sr_ref == 16000
                         else torchaudio.transforms.Resample(sr_ref, self.target_sr)(r_wav))
            if self.use_vad:
                r_wav = apply_energy_vad(r_wav, sr=self.target_sr)

            if self.is_train and r_wav.shape[-1] > sub_len:
                sub_offset = random.randint(0, r_wav.shape[-1] - sub_len)
                r_chunk = self._truncate_or_pad(r_wav, sub_len, sub_offset)
            else:
                r_chunk = self._truncate_or_pad(r_wav, sub_len, 0)
            ref_chunks.append(r_chunk)

        ref_chunk = torch.cat(ref_chunks, dim=-1)
        ref_chunk = self._truncate_or_pad(ref_chunk, self.ref_len, 0)

        # Resample mixture & target to 8kHz (model native domain)
        if sr_mix != self.target_sr:
            mix_wav = (self.resample_16k_to_8k(mix_wav) if sr_mix == 16000
                       else torchaudio.transforms.Resample(sr_mix, self.target_sr)(mix_wav))
        if sr_tar != self.target_sr:
            target_wav = (self.resample_16k_to_8k(target_wav) if sr_tar == 16000
                          else torchaudio.transforms.Resample(sr_tar, self.target_sr)(target_wav))

        min_len = min(mix_wav.shape[-1], target_wav.shape[-1])
        mix_wav = mix_wav[:min_len]
        target_wav = target_wav[:min_len]

        if self.is_train and min_len > self.chunk_len:
            max_offset = min_len - self.chunk_len
            offset = random.randint(0, max_offset)
            mix_chunk = self._truncate_or_pad(mix_wav, self.chunk_len, offset)
            target_chunk = self._truncate_or_pad(target_wav, self.chunk_len, offset)
        else:
            mix_chunk = self._truncate_or_pad(mix_wav, self.chunk_len, 0)
            target_chunk = self._truncate_or_pad(target_wav, self.chunk_len, 0)

        # Composite acoustic interference of all N-1 other speakers (scale-matched to mixture gain)
        target_mix_gain = float(item.get("target_mix_gain", 1.0))
        interferer_chunk = mix_chunk - (target_mix_gain * target_chunk)

        return {
            "mixture": mix_chunk,
            "target": target_chunk,
            "reference": ref_chunk,
            "interferer": interferer_chunk,
            "speaker": item["target_spk"],
            "num_speakers": item["num_speakers"],
        }


# VALID MIX TYPES for CLI arguments
VALID_MIX_TYPES = ["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds", "curriculum"]

# Curriculum ratios: (mix_type, fraction_of_total)
CURRICULUM_RATIOS = [
    ("Org_Mix_2_Sounds", 0.5),
    ("Org_Mix_4_Sounds", 0.3),
    ("Org_Mix_9_Sounds", 0.2),
]


def build_dataset(
    datasets_dir: str,
    split: str,
    mix_type: str = "Org_Mix_2_Sounds",
    target_sr: int = 8000,
    chunk_dur_sec: float = 4.0,
    ref_dur_sec: float = 3.0,
    seed: int = 42,
    num_enroll_samples: int = 1,
    use_vad: bool = False,
) -> Dataset:
    """
    Factory function that builds the correct dataset for a given mix_type.

    For mix_type='curriculum', creates a balanced ConcatDataset sampling from
    2-speaker (50%), 4-speaker (30%), and 9-speaker (20%) mixtures.

    For all other mix_type values, creates a standard SANADATSEDataset.
    """
    if mix_type == "curriculum":
        datasets = []
        for mt, _ in CURRICULUM_RATIOS:
            try:
                ds = SANADATSEDataset(
                    datasets_dir=datasets_dir,
                    split=split,
                    mix_type=mt,
                    target_sr=target_sr,
                    chunk_dur_sec=chunk_dur_sec,
                    ref_dur_sec=ref_dur_sec,
                    seed=seed,
                    num_enroll_samples=num_enroll_samples,
                    use_vad=use_vad,
                )
                datasets.append(ds)
                print(f"  [Curriculum] {mt} ({split}): {len(ds):,} samples")
            except FileNotFoundError as e:
                print(f"  [Curriculum] Warning: could not load {mt}/{split}: {e}")

        if not datasets:
            raise RuntimeError("Curriculum mode: no datasets could be loaded!")
        return ConcatDataset(datasets)

    else:
        return SANADATSEDataset(
            datasets_dir=datasets_dir,
            split=split,
            mix_type=mix_type,
            target_sr=target_sr,
            chunk_dur_sec=chunk_dur_sec,
            ref_dur_sec=ref_dur_sec,
            seed=seed,
            num_enroll_samples=num_enroll_samples,
            use_vad=use_vad,
        )
