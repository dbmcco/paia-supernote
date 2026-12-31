"""Fine-tune TrOCR on the line-level handwriting corpus and score it on held-out pages.

Usage:
  .venv-htr/bin/python scripts/train_line_htr.py --epochs 30 --batch-size 8 --lr 5e-5
"""

from __future__ import annotations

import argparse
import copy
import csv
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import torch
from PIL import Image
from transformers import TrOCRProcessor, VisionEncoderDecoderModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ocr_eval as oe

LINES_DIR = Path(__file__).resolve().parents[1] / "eval-corpus-2026-12" / "lines"
TRUTH_DIR = Path(__file__).resolve().parents[1] / "eval-corpus-2026-12" / "truth"


def load_rows(tsv: Path) -> list[dict]:
    rows = list(csv.DictReader(tsv.open(encoding="utf-8"), delimiter="\t"))
    for r in rows:
        r["image_path"] = tsv.parent / r["image"]
    return rows


def page_truth(page: str) -> str:
    return (TRUTH_DIR / (page + ".txt")).read_text(encoding="utf-8")


def eval_lines(model, processor, rows, device, max_new_tokens=64):
    model.eval()
    preds: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    with torch.no_grad():
        for r in rows:
            img = Image.open(r["image_path"]).convert("RGB")
            pv = processor(images=img, return_tensors="pt").pixel_values.to(device)
            out = model.generate(pv, max_new_tokens=max_new_tokens)
            text = processor.batch_decode(out, skip_special_tokens=True)[0].strip()
            preds[r["page"]].append((int(r["line"]), r["text"], text))
    return preds


def score(preds, eval_rows):
    cers = []
    for r in eval_rows:
        for line_no, ref, hyp in preds[r["page"]]:
            if int(r["line"]) == line_no:
                cers.append(oe.cer(ref, hyp))
                break
    per_page_wer = {}
    for page, items in preds.items():
        items.sort()
        joined = " ".join(h for _, _, h in items)
        per_page_wer[page] = oe.wer(page_truth(page), joined)
    return sum(cers) / max(1, len(cers)), per_page_wer


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", default=str(LINES_DIR / "lines.tsv"))
    ap.add_argument("--base-model", default="microsoft/trocr-base-handwritten")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--max-label-len", type=int, default=64)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device", default="mps" if torch.backends.mps.is_available() else "cpu")
    ap.add_argument("--out", default="/tmp/htr-line-model")
    ap.add_argument("--show-samples", action="store_true")
    args = ap.parse_args(argv)

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    rows = load_rows(Path(args.tsv))
    train = [r for r in rows if r["split"] == "train"]
    ev = [r for r in rows if r["split"] == "eval"]
    print(f"train {len(train)} lines, eval {len(ev)} lines, device {args.device}", flush=True)

    processor = TrOCRProcessor.from_pretrained(args.base_model)
    model = VisionEncoderDecoderModel.from_pretrained(args.base_model)
    model.config.decoder_start_token_id = processor.tokenizer.cls_token_id
    model.config.pad_token_id = processor.tokenizer.pad_token_id
    device = torch.device(args.device)
    model.to(device)

    # zero-shot baseline on eval lines
    preds = eval_lines(model, processor, ev, device)
    cer0, wer0 = score(preds, ev)
    print(f"epoch 0 (zero-shot): line CER {cer0*100:.2f}% | page WER {sum(wer0.values())/len(wer0)*100:.2f}%", flush=True)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
    best = {"cer": cer0, "state": copy.deepcopy(model.state_dict()), "epoch": 0, "wer": wer0}
    tsv_out = Path(args.out)
    tsv_out.mkdir(parents=True, exist_ok=True)

    for epoch in range(1, args.epochs + 1):
        random.shuffle(train)
        model.train()
        t0 = time.time()
        total_loss = 0.0
        for i in range(0, len(train), args.batch_size):
            batch = train[i:i + args.batch_size]
            imgs = [Image.open(r["image_path"]).convert("RGB") for r in batch]
            enc = processor(images=imgs, text=[r["text"] for r in batch], padding="max_length", return_tensors="pt")
            pv = enc["pixel_values"].to(device)
            labels = enc["labels"][:, : args.max_label_len].clone()
            labels[labels == processor.tokenizer.pad_token_id] = -100
            labels = labels.to(device)
            out = model(pixel_values=pv, labels=labels)
            loss = out.loss
            opt.zero_grad()
            loss.backward()
            opt.step()
            total_loss += float(loss.item())
        train_s = time.time() - t0
        preds = eval_lines(model, processor, ev, device)
        cer, wer = score(preds, ev)
        mean_wer = sum(wer.values()) / len(wer)
        if epoch == 1 and args.show_samples:
            first = sorted(preds.items())[0][1][0]
            print(f"  sample: ref {first[1]!r} hyp {first[2]!r}", flush=True)
        mark = ""
        if cer < best["cer"]:
            best = {"cer": cer, "state": copy.deepcopy(model.state_dict()), "epoch": epoch, "wer": wer}
            mark = " *best"
        print(f"epoch {epoch:2d}: loss {total_loss / max(1, len(train)):.3f} | line CER {cer*100:.2f}% | page WER {mean_wer*100:.2f}% | {train_s:.1f}s{mark}", flush=True)

    model.load_state_dict(best["state"])
    model.save_pretrained(tsv_out / "model")
    processor.save_pretrained(tsv_out / "model")
    print(f"best epoch {best['epoch']}: line CER {best['cer']*100:.2f}% | page WER {sum(best['wer'].values())/len(best['wer'])*100:.2f}%", flush=True)
    for page, w in sorted(best["wer"].items()):
        print(f"  {page}: page WER {w*100:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
