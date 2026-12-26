import torch

def sisnr(x, s, eps=1e-8):
    """
    calculate training loss
    input:
          x: separated signal, N x S tensor
          s: reference signal, N x S tensor
    Return:
          sisnr: N tensor
    """

    def l2norm(mat, keepdim=False):
        return torch.norm(mat, dim=-1, keepdim=keepdim)

    if x.shape != s.shape:
        raise RuntimeError(
            "Dimention mismatch when calculate si-snr, {} vs {}".format(
                x.shape, s.shape))
    x_zm = x - torch.mean(x, dim=-1, keepdim=True)
    s_zm = s - torch.mean(s, dim=-1, keepdim=True)
    t = torch.sum(
        x_zm * s_zm, dim=-1,
        keepdim=True) * s_zm / (l2norm(s_zm, keepdim=True)**2 + eps)
    return 20 * torch.log10(eps + l2norm(t) / (l2norm(x_zm - t) + eps))


def batchMean_sisnrLoss(est, clean, eps=1e-8):
    batch_sisnr = sisnr(est, clean, eps)
    return -torch.mean(batch_sisnr)


def batchSum_MSE(y1, y2, _idx=2):
    # y1, y2: [N, C, F, T] or [N, F, T]
    loss = (y1-y2) ** _idx
    loss = torch.mean(torch.sum(loss, -2))
    return loss


def batchSum_relativeMSE(y1, y2, RL_epsilon=0.1, index_=2.0):
    # y1, y2: [N, C, F, T] ot [N, F, T]
    relative_loss = torch.abs(y1-y2) / (torch.abs(y1) + torch.abs(y2) + RL_epsilon)
    loss = torch.pow(relative_loss, index_)
    loss = torch.mean(torch.sum(loss, -2))
    return loss


# ==============================================================================
# ENHANCEMENT 3: Scale-Invariant Signal-to-Distortion Ratio (SI-SDR)
# and Composite Multi-Resolution STFT Target Speech Loss Optimization
# ==============================================================================

def sisdr(x: torch.Tensor, s: torch.Tensor, zero_mean: bool = False, eps: float = 1e-8) -> torch.Tensor:
    """
    Computes Scale-Invariant Signal-to-Distortion Ratio (SI-SDR).
    
    Formula (Le Roux et al., 2019):
        alpha = <x, s> / (||s||^2 + eps)
        s_target = alpha * s
        e_noise = x - s_target
        SI-SDR = 10 * log10(||s_target||^2 / (||e_noise||^2 + eps))
    
    Args:
        x: Estimated time-domain signal, shape [..., L]
        s: Ground-truth target signal, shape [..., L]
        zero_mean: If True, centers signals to 0 mean (yielding SI-SNR).
                   If False (default), preserves energy offsets (true SI-SDR).
        eps: Numerical stability constant.
    Returns:
        SI-SDR in dB, shape [...]
    """
    if x.shape != s.shape:
        raise RuntimeError(f"Dimension mismatch in SI-SDR: {x.shape} vs {s.shape}")

    if zero_mean:
        x = x - torch.mean(x, dim=-1, keepdim=True)
        s = s - torch.mean(s, dim=-1, keepdim=True)

    dot = torch.sum(x * s, dim=-1, keepdim=True)
    s_norm_sq = torch.sum(s ** 2, dim=-1, keepdim=True) + eps
    alpha = dot / s_norm_sq

    s_target = alpha * s
    e_noise = x - s_target

    target_power = torch.sum(s_target ** 2, dim=-1) + eps
    noise_power = torch.sum(e_noise ** 2, dim=-1) + eps

    return 10.0 * torch.log10(target_power / noise_power)


def batchMean_sisdrLoss(est: torch.Tensor, clean: torch.Tensor, zero_mean: bool = False, eps: float = 1e-8) -> torch.Tensor:
    """Returns negative mean SI-SDR across the batch for minimization."""
    batch_sisdr = sisdr(est, clean, zero_mean=zero_mean, eps=eps)
    return -torch.mean(batch_sisdr)


class SingleResolutionSTFTLoss(torch.nn.Module):
    """
    Single-resolution STFT loss combining Spectral Convergence and Log-Magnitude L1.
    """
    def __init__(self, fft_size: int, hop_size: int, win_length: int):
        super().__init__()
        self.fft_size = fft_size
        self.hop_size = hop_size
        self.win_length = win_length
        self.register_buffer("window", torch.hann_window(win_length))

    def forward(self, x: torch.Tensor, y: torch.Tensor) -> torch.Tensor:
        # x, y: [B, L]
        if self.window.device != x.device:
            self.window = self.window.to(x.device)

        x_stft = torch.stft(
            x,
            n_fft=self.fft_size,
            hop_length=self.hop_size,
            win_length=self.win_length,
            window=self.window,
            return_complex=True
        )
        y_stft = torch.stft(
            y,
            n_fft=self.fft_size,
            hop_length=self.hop_size,
            win_length=self.win_length,
            window=self.window,
            return_complex=True
        )

        x_mag = torch.abs(x_stft) + 1e-7
        y_mag = torch.abs(y_stft) + 1e-7

        # Spectral Convergence Loss: Frobenius norm of error / Frobenius norm of target
        sc_loss = torch.norm(y_mag - x_mag, p="fro") / (torch.norm(y_mag, p="fro") + 1e-7)

        # Log Magnitude L1 Loss
        log_mag_loss = torch.nn.functional.l1_loss(torch.log(x_mag), torch.log(y_mag))

        return sc_loss + log_mag_loss


class MultiResolutionSTFTLoss(torch.nn.Module):
    """
    Multi-Resolution STFT Loss across multiple analysis window sizes.
    Optimized for 8 kHz speech (pitch, formant, and envelope tracking).
    """
    def __init__(
        self,
        fft_sizes=(256, 512, 1024),
        hop_sizes=(64, 128, 256),
        win_lengths=(256, 512, 1024),
    ):
        super().__init__()
        assert len(fft_sizes) == len(hop_sizes) == len(win_lengths)
        self.stft_losses = torch.nn.ModuleList([
            SingleResolutionSTFTLoss(fs, hs, wl)
            for fs, hs, wl in zip(fft_sizes, hop_sizes, win_lengths)
        ])

    def forward(self, x: torch.Tensor, y: torch.Tensor) -> torch.Tensor:
        total_loss = 0.0
        for loss_fn in self.stft_losses:
            total_loss = total_loss + loss_fn(x, y)
        return total_loss / len(self.stft_losses)


def interferer_leakage_loss(est: torch.Tensor, interferer: torch.Tensor, eps: float = 1e-8) -> torch.Tensor:
    """
    Penalizes normalized cross-talk leakage between the extracted target and known interferer(s).
    Supports:
      - 2D composite interferer: [B, L]
      - 3D multi-interferer tensor: [B, K, L] for K = N-1 interfering speakers
    Returns normalized cross-correlation energy (in range [0, 1]).
    """
    min_len = min(est.shape[-1], interferer.shape[-1])
    est = est[..., :min_len]
    interferer = interferer[..., :min_len]

    if interferer.ndim == 3:
        # est: [B, L] -> [B, 1, L]
        # interferer: [B, K, L]
        est_exp = est.unsqueeze(1)
        dot = torch.sum(est_exp * interferer, dim=-1)             # [B, K]
        est_energy = torch.sum(est_exp ** 2, dim=-1) + eps        # [B, 1]
        int_energy = torch.sum(interferer ** 2, dim=-1) + eps     # [B, K]
        leakage = (dot ** 2) / (est_energy * int_energy)          # [B, K]
        return torch.mean(leakage)
    else:
        # est: [B, L], interferer: [B, L]
        dot = torch.sum(est * interferer, dim=-1)
        est_energy = torch.sum(est ** 2, dim=-1) + eps
        int_energy = torch.sum(interferer ** 2, dim=-1) + eps
        leakage = (dot ** 2) / (est_energy * int_energy)
        return torch.mean(leakage)


class CompositeTSELoss(torch.nn.Module):
    """
    Composite Target Speaker Extraction Loss:
        Loss = -alpha * SI-SDR(est, target) + beta * MR-STFT(est, target) + gamma * Leakage(est, interferer)
    """
    def __init__(
        self,
        loss_type: str = "composite",
        alpha_sdr: float = 1.0,
        beta_stft: float = 0.5,
        gamma_leakage: float = 0.1,
    ):
        super().__init__()
        self.loss_type = loss_type
        self.alpha_sdr = alpha_sdr
        self.beta_stft = beta_stft
        self.gamma_leakage = gamma_leakage
        self.mr_stft = MultiResolutionSTFTLoss()

    def forward(
        self,
        est: torch.Tensor,
        target: torch.Tensor,
        interferer: torch.Tensor = None
    ) -> dict:
        min_len = min(est.shape[-1], target.shape[-1])
        est = est[..., :min_len]
        target = target[..., :min_len]

        if self.loss_type == "sisnr":
            sdr_val = sisnr(est, target)
            primary_loss = -torch.mean(sdr_val)
            return {
                "loss": primary_loss,
                "sisdr_db": torch.mean(sdr_val).item(),
                "stft_loss": 0.0,
                "leakage_loss": 0.0,
            }

        elif self.loss_type == "sisdr":
            sdr_val = sisdr(est, target, zero_mean=False)
            primary_loss = -torch.mean(sdr_val)
            return {
                "loss": primary_loss,
                "sisdr_db": torch.mean(sdr_val).item(),
                "stft_loss": 0.0,
                "leakage_loss": 0.0,
            }

        else:  # "composite"
            sdr_val = sisdr(est, target, zero_mean=False)
            primary_loss = -torch.mean(sdr_val)
            stft_val = self.mr_stft(est, target)
            total = self.alpha_sdr * primary_loss + self.beta_stft * stft_val

            leak_val = 0.0
            if interferer is not None and self.gamma_leakage > 0.0:
                leak_val = interferer_leakage_loss(est, interferer)
                total = total + self.gamma_leakage * leak_val

            return {
                "loss": total,
                "sisdr_db": torch.mean(sdr_val).item(),
                "stft_loss": stft_val.item() if isinstance(stft_val, torch.Tensor) else stft_val,
                "leakage_loss": leak_val.item() if isinstance(leak_val, torch.Tensor) else leak_val,
            }


def build_loss_fn(
    loss_type: str = "sisnr",
    stft_weight: float = 0.5,
    leakage_weight: float = 0.0
) -> CompositeTSELoss:
    """Factory helper to construct the desired target speaker extraction loss."""
    return CompositeTSELoss(
        loss_type=loss_type,
        alpha_sdr=1.0,
        beta_stft=stft_weight,
        gamma_leakage=leakage_weight
    )
