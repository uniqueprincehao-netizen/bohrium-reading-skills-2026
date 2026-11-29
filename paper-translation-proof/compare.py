"""Generate a comparison plate from an original panel and an independently redrawn panel."""
import argparse
from pathlib import Path


def plate(original, redraw, output, labels):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    fig, axes = plt.subplots(1, 2, figsize=(8, 4), constrained_layout=True)
    for ax, path, title in zip(axes, (original, redraw), labels):
        with Image.open(path) as img:
            ax.imshow(img.convert("RGB"))
        ax.set_title(title)
        ax.axis("off")
    fig.savefig(output, dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("original", type=Path)
    p.add_argument("redraw", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--labels", nargs=2, default=["Original", "Reconstruction"])
    a = p.parse_args()
    plate(a.original, a.redraw, a.output, a.labels)
