"""Week 1: Photonic-aware Quantization-Aware Training (QAT) and thermal drift benchmark.

Trains the 8x8 Clements MZI hybrid model on PCA-reduced MNIST, Fashion-MNIST, or a
synthetic offline benchmark, then sweeps thermal phase drift from 0.0 to 0.5 rad to
establish the pre-calibration failure curve.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
from tqdm import tqdm

from mzi_mesh import HybridPhotonicNet


def fit_pca_torch(
    x_train: torch.Tensor,
    x_test: torch.Tensor,
    n_components: int = 8,
) -> Tuple[torch.Tensor, torch.Tensor, Dict[str, torch.Tensor]]:
    """Computes PCA projection purely in PyTorch (no scikit-learn dependency)."""
    mean = x_train.mean(dim=0, keepdim=True)
    x_centered = x_train - mean

    # Economy SVD on centered training matrix
    _, _, vh = torch.linalg.svd(x_centered, full_matrices=False)
    components = vh[:n_components].T  # (D, n_components)

    z_train = x_centered @ components
    z_test = (x_test - mean) @ components

    # Standardize projected features so optical port amplitudes stay balanced
    feat_std = z_train.std(dim=0, keepdim=True).clamp(min=1e-6)
    z_train = z_train / feat_std
    z_test = z_test / feat_std

    stats = {
        "pca_mean": mean.squeeze(0),
        "pca_components": components,
        "pca_feat_std": feat_std.squeeze(0),
    }
    return z_train, z_test, stats


def load_dataset(
    name: str,
    classes: List[int],
    n_ports: int = 8,
    data_dir: Path = Path("data"),
    seed: int = 42,
) -> Tuple[TensorDataset, TensorDataset, Dict[str, torch.Tensor]]:
    """Loads and projects dataset to `n_ports` features matching the 8x8 MZI mesh."""
    if name == "synthetic":
        gen = torch.Generator().manual_seed(seed)
        num_classes = len(classes)
        n_train, n_test = 2400, 600
        centers = torch.randn(num_classes, n_ports, generator=gen) * 1.8

        y_train = torch.randint(0, num_classes, (n_train,), generator=gen)
        x_train = centers[y_train] + torch.randn(n_train, n_ports, generator=gen) * 0.45

        y_test = torch.randint(0, num_classes, (n_test,), generator=gen)
        x_test = centers[y_test] + torch.randn(n_test, n_ports, generator=gen) * 0.45

        stats = {
            "pca_mean": torch.zeros(n_ports),
            "pca_components": torch.eye(n_ports),
            "pca_feat_std": torch.ones(n_ports),
        }
        return TensorDataset(x_train, y_train), TensorDataset(x_test, y_test), stats

    from torchvision import datasets

    ds_cls = datasets.MNIST if name == "mnist" else datasets.FashionMNIST
    train_raw = ds_cls(root=str(data_dir), train=True, download=True)
    test_raw = ds_cls(root=str(data_dir), train=False, download=True)

    x_tr = train_raw.data.float().view(-1, 28 * 28) / 255.0
    y_tr = train_raw.targets.long()
    x_te = test_raw.data.float().view(-1, 28 * 28) / 255.0
    y_te = test_raw.targets.long()

    # Filter to selected classes and remap labels to 0..C-1
    class_map = {c: idx for idx, c in enumerate(classes)}
    tr_mask = torch.isin(y_tr, torch.tensor(classes, dtype=torch.long))
    te_mask = torch.isin(y_te, torch.tensor(classes, dtype=torch.long))

    x_tr, y_tr = x_tr[tr_mask], y_tr[tr_mask]
    x_te, y_te = x_te[te_mask], y_te[te_mask]

    y_tr = torch.tensor([class_map[int(v)] for v in y_tr], dtype=torch.long)
    y_te = torch.tensor([class_map[int(v)] for v in y_te], dtype=torch.long)

    z_tr, z_te, stats = fit_pca_torch(x_tr, x_te, n_components=n_ports)
    return TensorDataset(z_tr, y_tr), TensorDataset(z_te, y_te), stats


@torch.no_grad()
def evaluate(
    model: HybridPhotonicNet,
    loader: DataLoader,
    device: torch.device,
    drift_std: float = 0.0,
    crosstalk_alpha: float = 0.0,
) -> float:
    """Evaluates classification accuracy (%) at a given drift and crosstalk setting."""
    model.eval()
    correct = 0
    total = 0
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        logits = model(x, drift_std=drift_std, crosstalk_alpha=crosstalk_alpha)
        preds = logits.argmax(dim=-1)
        correct += (preds == y).sum().item()
        total += y.numel()
    return 100.0 * correct / max(total, 1)


def run_drift_sweep(
    model: HybridPhotonicNet,
    test_loader: DataLoader,
    device: torch.device,
    drift_values: np.ndarray,
    trials: int = 10,
    crosstalk_alpha: float = 0.02,
) -> List[Dict[str, float]]:
    """Sweeps Gaussian thermal phase drift with and without neighbor crosstalk."""
    rows: List[Dict[str, float]] = []
    for sigma in tqdm(drift_values, desc="Thermal drift sweep"):
        acc_no_xtalk = []
        acc_with_xtalk = []
        n_runs = 1 if sigma == 0.0 else trials
        for _ in range(n_runs):
            acc_no_xtalk.append(
                evaluate(model, test_loader, device, drift_std=float(sigma), crosstalk_alpha=0.0)
            )
            acc_with_xtalk.append(
                evaluate(
                    model,
                    test_loader,
                    device,
                    drift_std=float(sigma),
                    crosstalk_alpha=crosstalk_alpha,
                )
            )
        rows.append(
            {
                "drift_std_rad": float(sigma),
                "acc_no_xtalk_mean": float(np.mean(acc_no_xtalk)),
                "acc_no_xtalk_std": float(np.std(acc_no_xtalk)),
                "acc_xtalk_mean": float(np.mean(acc_with_xtalk)),
                "acc_xtalk_std": float(np.std(acc_with_xtalk)),
            }
        )
    return rows


def save_drift_artifacts(
    rows: List[Dict[str, float]],
    out_dir: Path,
    crosstalk_alpha: float,
    dataset_label: str,
) -> None:
    """Writes drift sweep CSV and saves the baseline failure curve figure."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "drift_sweep.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    sigmas = [r["drift_std_rad"] for r in rows]
    m0 = np.array([r["acc_no_xtalk_mean"] for r in rows])
    s0 = np.array([r["acc_no_xtalk_std"] for r in rows])
    m1 = np.array([r["acc_xtalk_mean"] for r in rows])
    s1 = np.array([r["acc_xtalk_std"] for r in rows])

    plt.figure(figsize=(7.5, 4.6), dpi=160)
    plt.plot(sigmas, m0, "o-", linewidth=2.0, color="#1f77b4", label="Phase drift only (alpha=0)")
    plt.fill_between(sigmas, m0 - s0, m0 + s0, color="#1f77b4", alpha=0.18)

    plt.plot(
        sigmas,
        m1,
        "s--",
        linewidth=2.0,
        color="#d62728",
        label=f"Phase drift + neighbor crosstalk (alpha={crosstalk_alpha:.2f})",
    )
    plt.fill_between(sigmas, m1 - s1, m1 + s1, color="#d62728", alpha=0.18)

    plt.title(f"8x8 Clements MZI Pre-Calibration Thermal Drift Curve ({dataset_label})")
    plt.xlabel("Injected Thermal Phase Drift Std (rad)")
    plt.ylabel("Classification Accuracy (%)")
    plt.ylim(0, 102)
    plt.grid(True, linestyle=":", alpha=0.6)
    plt.legend(loc="lower left")
    plt.tight_layout()
    plt.savefig(out_dir / "thermal_drift_curve.png")
    plt.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Week 1 Photonic QAT + Thermal Drift Benchmark")
    parser.add_argument(
        "--dataset",
        type=str,
        default="mnist",
        choices=["mnist", "fashion", "synthetic"],
        help="Dataset to project into 8 PCA features (default: mnist).",
    )
    parser.add_argument(
        "--classes",
        type=int,
        nargs="+",
        default=[0, 1, 2, 3],
        help="Class indices to include (default: 0 1 2 3 for 90-96%% clean baseline).",
    )
    parser.add_argument("--epochs", type=int, default=25, help="QAT training epochs.")
    parser.add_argument("--batch-size", type=int, default=128, help="Mini-batch size.")
    parser.add_argument("--lr", type=float, default=1.5e-2, help="Adam learning rate.")
    parser.add_argument("--phase-bits", type=int, default=6, help="MZI drive quantization bits.")
    parser.add_argument("--crosstalk", type=float, default=0.02, help="Neighbor crosstalk alpha.")
    parser.add_argument("--trials", type=int, default=10, help="Monte Carlo trials per drift step.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("results"),
        help="Directory for checkpoints, CSVs, and plots.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Running on device: {device}" + (f" ({torch.cuda.get_device_name(0)})" if device.type == "cuda" else ""))

    train_ds, test_ds, pca_stats = load_dataset(
        name=args.dataset,
        classes=args.classes,
        n_ports=8,
        seed=args.seed,
    )
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True)
    test_loader = DataLoader(test_ds, batch_size=256, shuffle=False)

    model = HybridPhotonicNet(
        n_ports=8,
        num_classes=len(args.classes),
        phase_bits=args.phase_bits,
        use_cos2_quant=True,
        drift_std=0.0,
        crosstalk_alpha=0.0,
    ).to(device)

    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    criterion = nn.CrossEntropyLoss()

    for epoch in range(1, args.epochs + 1):
        model.train()
        running_loss = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            logits = model(x, drift_std=0.0, crosstalk_alpha=0.0)
            loss = criterion(logits, y)
            loss.backward()
            optimizer.step()
            running_loss += loss.item() * y.numel()

        if epoch == 1 or epoch % 5 == 0 or epoch == args.epochs:
            val_acc = evaluate(model, test_loader, device, drift_std=0.0, crosstalk_alpha=0.0)
            avg_loss = running_loss / len(train_ds)
            print(f"Epoch {epoch:02d}/{args.epochs} | loss={avg_loss:.4f} | clean_acc={val_acc:.2f}%")

    # Thermal drift sweep: 0.0 to 0.5 rad
    drift_values = np.linspace(0.0, 0.5, 11)
    sweep_rows = run_drift_sweep(
        model=model,
        test_loader=test_loader,
        device=device,
        drift_values=drift_values,
        trials=args.trials,
        crosstalk_alpha=args.crosstalk,
    )

    dataset_label = f"{args.dataset.upper()} ({len(args.classes)} classes)"
    save_drift_artifacts(sweep_rows, args.out_dir, args.crosstalk, dataset_label)

    # Save checkpoint + 100-sample subset for bit-exact hardware verification
    x_sample = test_ds.tensors[0][:100].clone()
    y_sample = test_ds.tensors[1][:100].clone()
    ckpt_path = args.out_dir / "photonic_qat_ckpt.pt"
    torch.save(
        {
            "model_state_dict": model.state_dict(),
            "n_ports": 8,
            "num_classes": len(args.classes),
            "classes": args.classes,
            "phase_bits": args.phase_bits,
            "dataset": args.dataset,
            "pca_stats": pca_stats,
            "sample_x": x_sample,
            "sample_y": y_sample,
            "clean_acc": sweep_rows[0]["acc_no_xtalk_mean"],
            "drift_0p5_acc": sweep_rows[-1]["acc_xtalk_mean"],
        },
        ckpt_path,
    )

    print(f"\nSaved checkpoint to: {ckpt_path}")
    print(f"Clean accuracy (0.0 rad): {sweep_rows[0]['acc_no_xtalk_mean']:.2f}%")
    print(f"Drifted accuracy (0.5 rad + crosstalk): {sweep_rows[-1]['acc_xtalk_mean']:.2f}%")
    print(f"Plot saved to: {args.out_dir / 'thermal_drift_curve.png'}")


if __name__ == "__main__":
    main()
