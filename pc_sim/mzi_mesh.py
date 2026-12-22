"""Differentiable 8x8 Clements Mach-Zehnder Interferometer (MZI) mesh in pure PyTorch.

Models:
  - 28 MZIs arranged in 8 alternating Clements layers (4 even + 4 odd layers = 56 phase shifters)
  - Non-linear cos^2(phi) electro-optic/thermo-optic drive quantization via Straight-Through Estimator (STE)
  - Injectable Gaussian thermal phase drift and nearest-neighbor thermal crosstalk
  - Runtime static drift and SPSA calibration bias offsets for Week 3/4 HIL integration
"""

from __future__ import annotations

import math
from typing import Optional, Tuple

import torch
import torch.nn as nn


class Cos2PhaseQuantizerSTE(torch.autograd.Function):
    """Quantizes a phase parameter through a non-linear cos^2 transfer curve using STE.

    In a physical MZI modulator, uniformly quantizing the digital drive level u in [0, 1]
    to `num_bits` levels yields non-uniform effective phase steps via:
        u = cos^2(theta / 2)
        u_q = round(u * (L - 1)) / (L - 1)
        theta_q = 2 * arccos(sqrt(u_q))
    The ForgeFPGA BRAM inverse-cosine LUT cancels this non-linearity in hardware.
    """

    @staticmethod
    def forward(ctx, phase: torch.Tensor, num_bits: int, phase_max: float) -> torch.Tensor:
        if num_bits <= 0:
            return phase

        levels = float((1 << num_bits) - 1)
        # Normalize phase to [0, pi] for the monotonic cos^2(x / 2) branch
        norm = torch.clamp(phase / phase_max, 0.0, 1.0)
        u = torch.cos(0.5 * math.pi * norm).pow(2)
        u_q = torch.round(u * levels) / levels
        u_q = torch.clamp(u_q, 1e-7, 1.0 - 1e-7)
        norm_q = (2.0 / math.pi) * torch.acos(torch.sqrt(u_q))
        return norm_q * phase_max

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor) -> Tuple[torch.Tensor, None, None]:
        return grad_output, None, None


class UniformQuantizerSTE(torch.autograd.Function):
    """Symmetric per-tensor INT8 quantizer with Straight-Through Estimator."""

    @staticmethod
    def forward(ctx, x: torch.Tensor, num_bits: int = 8) -> torch.Tensor:
        qmax = float((1 << (num_bits - 1)) - 1)
        scale = x.detach().abs().max().clamp(min=1e-6) / qmax
        x_q = torch.clamp(torch.round(x / scale), -qmax, qmax) * scale
        return x_q

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor) -> Tuple[torch.Tensor, None]:
        return grad_output, None


def quantize_phase_cos2(phase: torch.Tensor, num_bits: int, phase_max: float) -> torch.Tensor:
    """Applies non-linear cos^2 phase quantization with STE."""
    return Cos2PhaseQuantizerSTE.apply(phase, num_bits, phase_max)


def quantize_int8_symmetric(x: torch.Tensor) -> torch.Tensor:
    """Applies symmetric INT8 quantization with STE."""
    return UniformQuantizerSTE.apply(x, 8)


class ClementsMZIMesh(nn.Module):
    """Differentiable N x N Clements rectangular MZI mesh (default N=8, 28 MZIs, 56 phases).

    Each MZI applies a 2x2 unitary Givens-like optical transfer matrix on adjacent ports (p, p+1):
        [ exp(i * phi) * cos(theta / 2)   -sin(theta / 2) ]
        [ exp(i * phi) * sin(theta / 2)    cos(theta / 2) ]

    Attributes:
        n_ports: Number of optical input/output waveguides (must be even; default 8).
        num_mzis: Total number of 2x2 MZIs, equal to N * (N - 1) // 2 (28 for N=8).
        theta_raw: Unconstrained trainable parameter mapped to internal phase theta in [0, pi].
        phi_raw: Unconstrained trainable parameter mapped to external phase phi in [0, 2*pi].
    """

    def __init__(
        self,
        n_ports: int = 8,
        phase_bits: int = 6,
        use_cos2_quant: bool = True,
        drift_std: float = 0.0,
        crosstalk_alpha: float = 0.0,
    ) -> None:
        super().__init__()
        if n_ports < 2 or n_ports % 2 != 0:
            raise ValueError(f"n_ports must be an even integer >= 2, got {n_ports}")

        self.n_ports = n_ports
        self.phase_bits = phase_bits
        self.use_cos2_quant = use_cos2_quant
        self.drift_std = float(drift_std)
        self.crosstalk_alpha = float(crosstalk_alpha)

        # Build the N alternating layers of adjacent waveguide pairs
        self.layer_pairs = []
        total_mzis = 0
        for layer_idx in range(n_ports):
            start = 0 if (layer_idx % 2 == 0) else 1
            pairs = [(p, p + 1) for p in range(start, n_ports - 1, 2)]
            self.layer_pairs.append(pairs)
            total_mzis += len(pairs)

        self.num_mzis = total_mzis  # 28 for N=8

        # Unconstrained parameters mapped via sigmoid to [0, pi] and [0, 2*pi]
        self.theta_raw = nn.Parameter(torch.empty(self.num_mzis).uniform_(-1.5, 1.5))
        self.phi_raw = nn.Parameter(torch.empty(self.num_mzis).uniform_(-1.5, 1.5))

        # Buffers for Week 3/4 closed-loop SPSA HIL calibration
        self.register_buffer("static_theta_drift", torch.zeros(self.num_mzis))
        self.register_buffer("static_phi_drift", torch.zeros(self.num_mzis))
        self.register_buffer("bias_theta_offset", torch.zeros(self.num_mzis))
        self.register_buffer("bias_phi_offset", torch.zeros(self.num_mzis))

    def get_nominal_phases(self) -> Tuple[torch.Tensor, torch.Tensor]:
        """Returns nominal (un-drifted) physical phases theta in [0, pi], phi in [0, 2*pi]."""
        theta = torch.sigmoid(self.theta_raw) * math.pi
        phi = torch.sigmoid(self.phi_raw) * (2.0 * math.pi)
        return theta, phi

    @torch.no_grad()
    def set_static_drift(
        self,
        theta_drift: Optional[torch.Tensor] = None,
        phi_drift: Optional[torch.Tensor] = None,
    ) -> None:
        """Sets a persistent thermal drift profile (used for closed-loop SPSA tests)."""
        if theta_drift is not None:
            self.static_theta_drift.copy_(theta_drift.to(self.static_theta_drift.device))
        if phi_drift is not None:
            self.static_phi_drift.copy_(phi_drift.to(self.static_phi_drift.device))

    @torch.no_grad()
    def set_calibration_bias(
        self,
        theta_offset: Optional[torch.Tensor] = None,
        phi_offset: Optional[torch.Tensor] = None,
    ) -> None:
        """Applies corrective phase-bias offsets from the ESP32-S3 SPSA controller."""
        if theta_offset is not None:
            self.bias_theta_offset.copy_(theta_offset.to(self.bias_theta_offset.device))
        if phi_offset is not None:
            self.bias_phi_offset.copy_(phi_offset.to(self.bias_phi_offset.device))

    @torch.no_grad()
    def clear_hil_offsets(self) -> None:
        """Resets static drift and calibration bias buffers to zero."""
        self.static_theta_drift.zero_()
        self.static_phi_drift.zero_()
        self.bias_theta_offset.zero_()
        self.bias_phi_offset.zero_()

    def _apply_crosstalk(self, phases: torch.Tensor, alpha: float) -> torch.Tensor:
        """Injects nearest-neighbor thermal crosstalk: delta_theta_i = alpha * (theta_{i-1} + theta_{i+1})."""
        if alpha <= 0.0:
            return phases
        left = torch.nn.functional.pad(phases[:-1], (1, 0), value=0.0)
        right = torch.nn.functional.pad(phases[1:], (0, 1), value=0.0)
        return phases + alpha * (left + right)

    def get_effective_phases(
        self,
        drift_std: Optional[float] = None,
        crosstalk_alpha: Optional[float] = None,
        quantize: bool = True,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """Computes effective (quantized + crosstalk + drifted + calibrated) phases."""
        eff_drift_std = self.drift_std if drift_std is None else float(drift_std)
        eff_alpha = self.crosstalk_alpha if crosstalk_alpha is None else float(crosstalk_alpha)

        theta, phi = self.get_nominal_phases()

        if quantize and self.use_cos2_quant and self.phase_bits > 0:
            theta = quantize_phase_cos2(theta, self.phase_bits, math.pi)
            phi = quantize_phase_cos2(phi, self.phase_bits, 2.0 * math.pi)

        # Apply neighbor thermal crosstalk
        theta = self._apply_crosstalk(theta, eff_alpha)
        phi = self._apply_crosstalk(phi, eff_alpha)

        # Add persistent drift and SPSA calibration offsets
        theta = theta + self.static_theta_drift + self.bias_theta_offset
        phi = phi + self.static_phi_drift + self.bias_phi_offset

        # Inject stochastic Gaussian thermal phase noise
        if eff_drift_std > 0.0:
            theta = theta + torch.randn_like(theta) * eff_drift_std
            phi = phi + torch.randn_like(phi) * eff_drift_std

        return theta, phi

    def forward(
        self,
        x: torch.Tensor,
        drift_std: Optional[float] = None,
        crosstalk_alpha: Optional[float] = None,
    ) -> torch.Tensor:
        """Propagates batch of real-valued inputs x of shape (B, n_ports) through the MZI mesh.

        Returns balanced photodetector real-field readout of shape (B, n_ports).
        """
        if x.shape[-1] != self.n_ports:
            raise ValueError(f"Expected input width {self.n_ports}, got {x.shape[-1]}")

        theta, phi = self.get_effective_phases(
            drift_std=drift_std,
            crosstalk_alpha=crosstalk_alpha,
            quantize=True,
        )

        # Convert real optical amplitude input into complex waveguide field
        field = torch.complex(x, torch.zeros_like(x))

        mzi_idx = 0
        for pairs in self.layer_pairs:
            # Build updated waveguide outputs without in-place autograd overwrites
            out_cols = [field[:, c] for c in range(self.n_ports)]
            for p0, p1 in pairs:
                th = theta[mzi_idx]
                ph = phi[mzi_idx]
                mzi_idx += 1

                c = torch.cos(0.5 * th)
                s = torch.sin(0.5 * th)
                exp_iphi = torch.complex(torch.cos(ph), torch.sin(ph))

                a0 = out_cols[p0]
                a1 = out_cols[p1]

                out_cols[p0] = exp_iphi * c * a0 - s * a1
                out_cols[p1] = exp_iphi * s * a0 + c * a1

            field = torch.stack(out_cols, dim=-1)

        return field.real


class HardwareReLUQuant(nn.Module):
    """Models the ForgeFPGA SLG47910V single-cycle ReLU comparator + INT8 output quantization."""

    def __init__(self, quantize_int8: bool = True) -> None:
        super().__init__()
        self.quantize_int8 = quantize_int8

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = torch.relu(x)
        if self.quantize_int8:
            y = quantize_int8_symmetric(y)
        return y


class QuantizedReadoutLinear(nn.Module):
    """INT8-quantized dense readout layer targeting the Arduino Nano ESP32-S3."""

    def __init__(self, in_features: int, num_classes: int) -> None:
        super().__init__()
        self.linear = nn.Linear(in_features, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w_q = quantize_int8_symmetric(self.linear.weight)
        return torch.nn.functional.linear(x, w_q, self.linear.bias)


class HybridPhotonicNet(nn.Module):
    """End-to-end 3-device electro-optical hybrid network.

    Pipeline:
      1. Optical Front-End (PC Simulator): Clements 8x8 MZI mesh (6-bit cos^2 QAT + drift)
      2. Hardware Activation (ForgeFPGA SLG47910V): Single-cycle ReLU + INT8 quantization
      3. Edge Readout (Arduino Nano ESP32-S3): INT8 linear classifier
    """

    def __init__(
        self,
        n_ports: int = 8,
        num_classes: int = 4,
        phase_bits: int = 6,
        use_cos2_quant: bool = True,
        drift_std: float = 0.0,
        crosstalk_alpha: float = 0.0,
    ) -> None:
        super().__init__()
        self.n_ports = n_ports
        self.num_classes = num_classes
        self.mzi_mesh = ClementsMZIMesh(
            n_ports=n_ports,
            phase_bits=phase_bits,
            use_cos2_quant=use_cos2_quant,
            drift_std=drift_std,
            crosstalk_alpha=crosstalk_alpha,
        )
        self.fpga_relu = HardwareReLUQuant(quantize_int8=True)
        self.esp32_readout = QuantizedReadoutLinear(n_ports, num_classes)

    def forward(
        self,
        x: torch.Tensor,
        drift_std: Optional[float] = None,
        crosstalk_alpha: Optional[float] = None,
    ) -> torch.Tensor:
        optical_out = self.mzi_mesh(x, drift_std=drift_std, crosstalk_alpha=crosstalk_alpha)
        fpga_out = self.fpga_relu(optical_out)
        logits = self.esp32_readout(fpga_out)
        return logits


if __name__ == "__main__":
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = HybridPhotonicNet(n_ports=8, num_classes=4, phase_bits=6).to(device)
    dummy_x = torch.randn(16, 8, device=device)

    out_clean = model(dummy_x, drift_std=0.0, crosstalk_alpha=0.0)
    out_drifted = model(dummy_x, drift_std=0.35, crosstalk_alpha=0.02)

    loss = out_clean.pow(2).mean()
    loss.backward()

    print(f"Device: {device}")
    print(f"MZIs: {model.mzi_mesh.num_mzis} ({model.mzi_mesh.num_mzis * 2} phase shifters)")
    print(f"Clean output shape: {tuple(out_clean.shape)}")
    print(f"Mean abs shift under 0.35 rad drift: {(out_clean - out_drifted).abs().mean().item():.4f}")
    print(f"Theta grad norm: {model.mzi_mesh.theta_raw.grad.norm().item():.4f}")
