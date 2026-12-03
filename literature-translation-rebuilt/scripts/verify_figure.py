"""Read parameters from a convolution caption and compare its window geometry."""
import argparse
from hashlib import sha256
import itertools
import json
from pathlib import Path
import re

from translate import save


def caption_at(page, label):
    blocks = [" ".join(block[4].split()) for block in page.get_text("blocks") if block[6] == 0]
    return next((block for block in blocks if re.match(re.escape(label) + r"\s*:", block, re.I)), None)


def geometry(caption):
    pairs = re.findall(r"\b([iksp])\s*=\s*(\d+)\b", caption)
    parameters = {key: int(value) for key, value in pairs}
    if len(pairs) != 4 or set(parameters) != set("iksp"):
        raise ValueError("The specified caption must give exactly one i, k, s and p.")
    i, k, s, p = (parameters[key] for key in "iksp")
    padded = i + 2 * p
    if not 1 <= k <= padded <= 32 or s < 1:
        raise ValueError("Unsupported kernel, input, padding or stride.")
    starts = list(range(0, padded-k+1, s))
    result = (padded-k)//s+1
    if result != len(starts):
        raise ValueError("Formula and enumerated placements disagree.")
    return parameters, result, list(itertools.product(starts, repeat=2))


def draw(clip, parameters, output_size, windows, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    matplotlib.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "font.size": 8,
    })
    i, k, _, pad = (parameters[key] for key in "iksp")
    size = i + 2 * pad
    count = len(windows)
    if count > 16:
        raise ValueError("Use a published figure with at most 16 reconstructed windows.")
    cols = min(4, count)
    rows = (count + cols - 1) // cols
    fig = plt.figure(figsize=(7.2, 2.0 + 1.45 * rows), layout="constrained")
    outer = fig.add_gridspec(2, 1, height_ratios=[1.55, rows])
    original = fig.add_subplot(outer[0])
    original.imshow(clip)
    original.set_title("a   Published diagram", loc="left", fontweight="bold")
    original.axis("off")
    grid = outer[1].subgridspec(rows, cols)
    for index, (r, c) in enumerate(windows):
        ax = fig.add_subplot(grid[index // cols, index % cols])
        ax.add_patch(Rectangle((0, 0), size, size, facecolor="#eff4f8", edgecolor="none"))
        if pad:
            ax.add_patch(Rectangle((pad, pad), i, i, facecolor="#dceaf4", edgecolor="#3c5364", linestyle="--"))
        ax.add_patch(Rectangle((c, r), k, k, facecolor="#4f9db1", edgecolor="none", alpha=0.8))
        for v in range(size+1):
            ax.plot([0,size],[v,v], color="#354957", lw=0.55)
            ax.plot([v,v],[0,size], color="#354957", lw=0.55)
        dest_r, dest_c = divmod(index, output_size)
        label = f"Output [{dest_r}, {dest_c}]"
        ax.set_title(("b   " if index == 0 else "") + label, fontsize=8, loc="left")
        ax.set(xlim=(0,size), ylim=(size,0), aspect="equal")
        ax.axis("off")
    fig.savefig(destination / "figure-comparison.svg", dpi=300)
    fig.savefig(destination / "figure-comparison.pdf", dpi=300)
    fig.savefig(destination / "figure-comparison.png", dpi=300)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", required=True, type=Path)
    parser.add_argument("--page", required=True, type=int, help="One-based physical PDF page")
    parser.add_argument("--figure", required=True)
    parser.add_argument("--clip", nargs=4, required=True, type=float, metavar=("X0", "Y0", "X1", "Y1"))
    parser.add_argument("--observed-output-size", required=True, type=int,
                        help="Number of output cells on one axis, counted on the published diagram")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    import pymupdf
    import numpy as np

    args.output.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(args.pdf) as doc:
        if not 1 <= args.page <= len(doc):
            parser.error("Physical page is outside the PDF")
        page = doc[args.page-1]
        caption = caption_at(page, args.figure)
        if caption is None:
            parser.error("The figure caption was not found on the specified page")
        parameters, size, windows = geometry(caption)
        area = pymupdf.Rect(*args.clip)
        if area.is_empty or not page.rect.contains(area):
            parser.error("Clip must be a nonempty rectangle inside that page")
        original = page.get_pixmap(matrix=pymupdf.Matrix(2.5,2.5), clip=area, alpha=False)
        original.save(args.output / "paper-original.png")
        rgb = np.frombuffer(original.samples, dtype=np.uint8).reshape(original.height, original.width, original.n)
    draw(rgb, parameters, size, windows, args.output)
    match = args.observed_output_size == size
    save(args.output / "figure-verification.json", {
        "source": args.pdf.name, "source_sha256": sha256(args.pdf.read_bytes()).hexdigest(),
        "figure": args.figure, "pdf_page": args.page, "clip": args.clip, "caption": caption,
        "parameters": parameters, "formula": "floor((i + 2*p - k)/s) + 1",
        "output_shape": [size,size], "window_origins": windows,
        "original_shape_by_visual_count": [args.observed_output_size]*2,
        "agreement": match, "comparison_scope": "Grid size and kernel placement; window coordinates are zero-based.",
        "artifacts": ["paper-original.png", "figure-comparison.png", "figure-comparison.pdf", "figure-comparison.svg"],
    })
    print(f"{args.figure}: {size} x {size}; original grid agrees: {match}")
    return 0 if match else 1


if __name__ == "__main__":
    raise SystemExit(main())
