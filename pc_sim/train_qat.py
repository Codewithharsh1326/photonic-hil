import os
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
from torchvision import datasets, transforms
import numpy as np
import matplotlib.pyplot as plt
from mzi_mesh import HybridPhotonicNet


def load_mnist_8d(data_dir="../data"):
    """Load MNIST and project 28x28 -> 8 PCA features for the 8x8 MZI mesh."""
    tfm = transforms.Compose([transforms.ToTensor()])
    train_ds = datasets.MNIST(root=data_dir, train=True, download=True, transform=tfm)
    test_ds = datasets.MNIST(root=data_dir, train=False, download=True, transform=tfm)

    X_train = train_ds.data.float().view(-1, 784) / 255.0
    y_train = train_ds.targets
    X_test = test_ds.data.float().view(-1, 784) / 255.0
    y_test = test_ds.targets

    # Compute 8-component PCA on training set
    mean = X_train.mean(dim=0, keepdim=True)
    Xc = X_train - mean
    _, _, V = torch.pca_lowrank(Xc, q=8)
    X_train_8 = (X_train - mean) @ V
    X_test_8 = (X_test - mean) @ V

    # Normalize to unit scale for optical input
    scale = X_train_8.std()
    return (X_train_8 / scale, y_train), (X_test_8 / scale, y_test)


def evaluate(model, loader, device):
    model.eval()
    correct, total = 0, 0
    with torch.no_grad():
        for xb, yb in loader:
            xb, yb = xb.to(device), yb.to(device)
            preds = model(xb, quantize=True).argmax(dim=1)
            correct += (preds == yb).sum().item()
            total += yb.size(0)
    return 100.0 * correct / total


def main():
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[Train] Using device: {device}")

    (X_tr, y_tr), (X_te, y_te) = load_mnist_8d()
    train_loader = DataLoader(TensorDataset(X_tr, y_tr), batch_size=256, shuffle=True)
    test_loader = DataLoader(TensorDataset(X_te, y_te), batch_size=512, shuffle=False)

    model = HybridPhotonicNet(n_modes=8, num_classes=10, quant_bits=6).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=2e-2)
    loss_fn = nn.CrossEntropyLoss()

    for epoch in range(1, 21):
        model.train()
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            opt.zero_grad()
            loss = loss_fn(model(xb, quantize=True), yb)
            loss.backward()
            opt.step()
        if epoch % 5 == 0 or epoch == 1:
            acc = evaluate(model, test_loader, device)
            print(f"Epoch {epoch:02d} | Clean 6-bit QAT Test Acc: {acc:.2f}%")

    os.makedirs("../hardware_exports", exist_ok=True)
    torch.save(model.state_dict(), "../hardware_exports/trained_model.pt")
    print("[Train] Saved ../hardware_exports/trained_model.pt")

    # Thermal drift sweep
    drifts = np.linspace(0.0, 0.5, 11)
    accs = []
    for d in drifts:
        model.mzi.set_thermal_drift(drift_std=float(d), seed=42)
        acc = evaluate(model, test_loader, device)
        accs.append(acc)
        print(f"Drift std = {d:.2f} rad -> Accuracy: {acc:.2f}%")

    plt.figure(figsize=(7, 4))
    plt.plot(drifts, accs, marker="o", linewidth=2)
    plt.title("8x8 Photonic MZI Mesh: Accuracy vs. Thermal Phase Drift")
    plt.xlabel("Thermal Phase Drift Std (rad)")
    plt.ylabel("Classification Accuracy (%)")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig("../hardware_exports/drift_curve.png", dpi=150)
    print("[Train] Saved ../hardware_exports/drift_curve.png")


if __name__ == "__main__":
    main()
