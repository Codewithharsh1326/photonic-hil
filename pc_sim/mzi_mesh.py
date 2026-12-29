import math
import torch
import torch.nn as nn


class PhaseQuantizerSTE(torch.autograd.Function):
    """6-bit non-uniform cos^2(phi) phase quantizer with Straight-Through Estimator."""
    @staticmethod
    def forward(ctx, phi, bits=6):
        levels = (1 << bits) - 1
        # Map phase into [0, pi] intensity domain via cos^2(phi/2)
        phi_mod = torch.remainder(phi, 2 * math.pi)
        intensity = torch.cos(phi_mod / 2.0) ** 2
        q_int = torch.round(intensity * levels) / levels
        q_int = torch.clamp(q_int, 0.0, 1.0)
        # Recover quantized phase
        q_phi = 2.0 * torch.acos(torch.sqrt(q_int))
        return q_phi

    @staticmethod
    def backward(ctx, grad_output):
        return grad_output, None


class ClementsMZIMesh(nn.Module):
    """Differentiable 8x8 Clements Mach-Zehnder Interferometer (MZI) Mesh.

    - 8 modes -> 28 MZIs arranged in 8 alternating even/odd layers.
    - Supports 6-bit phase quantization, Gaussian thermal drift, and neighbor crosstalk.
    """
    def __init__(self, n_modes=8, quant_bits=6, crosstalk_alpha=0.05):
        super().__init__()
        assert n_modes % 2 == 0, "n_modes must be even"
        self.n_modes = n_modes
        self.quant_bits = quant_bits
        self.crosstalk_alpha = crosstalk_alpha

        # Build layer pair indices for Clements mesh
        self.layer_pairs = []
        for layer in range(n_modes):
            if layer % 2 == 0:
                pairs = [(i, i + 1) for i in range(0, n_modes - 1, 2)]
            else:
                pairs = [(i, i + 1) for i in range(1, n_modes - 1, 2)]
            self.layer_pairs.append(pairs)

        self.num_mzis = sum(len(p) for p in self.layer_pairs)
        self.theta = nn.Parameter(torch.rand(self.num_mzis) * math.pi)
        self.phi = nn.Parameter(torch.rand(self.num_mzis) * 2 * math.pi)

        # Calibration bias offsets (updated externally by ESP32-S3 SPSA loop)
        self.register_buffer("bias_theta", torch.zeros(self.num_mzis))
        self.register_buffer("drift_theta", torch.zeros(self.num_mzis))

    def set_thermal_drift(self, drift_std=0.0, seed=None):
        """Inject static + crosstalk thermal phase drift (radians)."""
        if seed is not None:
            g = torch.Generator(device=self.theta.device).manual_seed(seed)
            noise = torch.randn(self.num_mzis, generator=g, device=self.theta.device) * drift_std
        else:
            noise = torch.randn(self.num_mzis, device=self.theta.device) * drift_std

        # Add nearest-neighbor thermal crosstalk
        crosstalk = torch.zeros_like(noise)
        crosstalk[1:] += self.crosstalk_alpha * self.theta.detach()[:-1]
        crosstalk[:-1] += self.crosstalk_alpha * self.theta.detach()[1:]
        self.drift_theta.copy_(noise + (crosstalk * (1.0 if drift_std > 0 else 0.0)))

    def apply_calibration_bias(self, bias_vec):
        self.bias_theta.copy_(bias_vec.to(self.theta.device))

    def forward(self, x, quantize=True):
        # x: [batch, n_modes] real-valued optical field amplitudes
        eff_theta = self.theta + self.drift_theta + self.bias_theta
        if quantize:
            eff_theta = PhaseQuantizerSTE.apply(eff_theta, self.quant_bits)

        out = x
        mzi_idx = 0
        for pairs in self.layer_pairs:
            new_out = out.clone()
            for (i, j) in pairs:
                t = eff_theta[mzi_idx]
                c = torch.cos(t)
                s = torch.sin(t)
                xi = out[:, i]
                xj = out[:, j]
                new_out[:, i] = c * xi - s * xj
                new_out[:, j] = s * xi + c * xj
                mzi_idx += 1
            out = new_out

        # Photodetector intensity + hardware ReLU/thresholding
        return torch.relu(out)


class HybridPhotonicNet(nn.Module):
    """8x8 Photonic MZI Mesh + Quantizable Linear Readout (runs on ESP32-S3)."""
    def __init__(self, n_modes=8, num_classes=10, quant_bits=6):
        super().__init__()
        self.mzi = ClementsMZIMesh(n_modes=n_modes, quant_bits=quant_bits)
        self.readout = nn.Linear(n_modes, num_classes)

    def forward(self, x, quantize=True):
        h = self.mzi(x, quantize=quantize)
        return self.readout(h)


if __name__ == "__main__":
    device = "cuda" if torch.cuda.is_available() else "cpu"
    net = HybridPhotonicNet().to(device)
    x = torch.randn(4, 8, device=device)
    y = net(x)
    print(f"Device: {device} | MZIs: {net.mzi.num_mzis} | Output shape: {y.shape}")
