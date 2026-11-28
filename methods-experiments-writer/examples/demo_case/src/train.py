"""示意用训练脚本（合成数据，无真实结果）。"""
import argparse
import torch

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="configs/train.yaml")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--batch_size", type=int, default=16)
    p.add_argument("--device", default="cuda:0")
    a = p.parse_args()
    torch.manual_seed(a.seed)
    dtype = torch.bfloat16
    print(a)

if __name__ == "__main__":
    main()
