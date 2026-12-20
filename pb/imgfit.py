# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""聊天图片的压缩和预览图（PB-105-14、PBD-36-6）。要 Pillow；由守护进程在独立进程里调用，免得卡住同步。

python -m pb.imgfit fit  <原图> <输出> [上限字节]   → 压到上限以内，输出 WebP（动图是 WebP 动图）
python -m pb.imgfit thumb <原图> <输出>             → 256 像素以内的 WebP 预览图
结果以一行 JSON 打到标准输出。
"""

from __future__ import annotations

import io
import json
import math
import sys

LIMIT = 50 * 1024 * 1024
THUMB_MAX = 64 * 1024
FRAME_BUDGET = 1_500_000_000        # 动图缩放后全部帧最多占多少内存
WEBP_SIDE = 16383


def _rgb(fr, Image):
    if fr.mode in ("RGBA", "RGB"):
        return fr
    return fr.convert("RGBA" if fr.mode in ("P", "LA", "PA", "La") or "transparency" in fr.info else "RGB")


def _static(im, Image, limit):
    im = _rgb(im, Image)
    w, h = im.size
    scale = min(1.0, WEBP_SIDE / max(w, h))
    out = b""
    for q in (90, 82, 75, 75, 75, 75, 75, 75):
        sw, sh = max(1, int(w * scale)), max(1, int(h * scale))
        frame = im if (sw, sh) == (w, h) else im.resize((sw, sh), Image.LANCZOS)
        buf = io.BytesIO()
        frame.save(buf, "WEBP", quality=q, method=4)
        out = buf.getvalue()
        if len(out) <= limit:
            return out, (sw, sh), 1
        if q == 75:
            scale *= math.sqrt(limit / len(out)) * 0.92
    raise ValueError("too_big_after_compress")


def _animated(im, Image, limit):
    from PIL import ImageSequence
    w, h = im.size
    n = getattr(im, "n_frames", 1)
    scale, step = min(1.0, WEBP_SIDE / max(w, h)), 1
    for _ in range(8):
        sw, sh = max(1, int(w * scale)), max(1, int(h * scale))
        while n / step * sw * sh * 4 > FRAME_BUDGET:
            step += 1
        frames, durs = [], []
        for i, fr in enumerate(ImageSequence.Iterator(im)):
            d = fr.info.get("duration", 100) or 100
            if i % step == 0:
                f = fr.convert("RGBA")
                frames.append(f if (sw, sh) == (w, h) else f.resize((sw, sh), Image.LANCZOS))
                durs.append(d)
            else:
                durs[-1] += d                         # 抽掉的帧把时间并给前一帧，快慢不变
        buf = io.BytesIO()
        frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:], duration=durs, loop=im.info.get("loop", 0),
                       quality=75, method=4)
        out = buf.getvalue()
        if len(out) <= limit:
            return out, (sw, sh), len(frames)
        r = math.sqrt(limit / len(out)) * 0.9
        if scale * r < 0.25 and len(frames) > 2:      # 已经缩得很小：改为抽帧
            step *= 2
        else:
            scale *= r
    raise ValueError("too_big_after_compress")


def fit(src: str, dst: str, limit: int = LIMIT) -> dict:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 1_000_000_000            # 操作员自己的文件，允许超大图
    with Image.open(src) as im:
        moving = getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1
        out, size, frames = (_animated if moving else _static)(im, Image, limit)
    with open(dst, "wb") as f:
        f.write(out)
    return {"ok": True, "bytes": len(out), "size": list(size), "frames": frames}


def thumb(src: str, dst: str) -> dict:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 1_000_000_000
    with Image.open(src) as im:
        im.draft("RGB", (512, 512))
        fr = _rgb(im, Image)
        for side, q in ((256, 70), (192, 60), (128, 50)):
            t = fr.copy()
            t.thumbnail((side, side), Image.LANCZOS)
            buf = io.BytesIO()
            t.save(buf, "WEBP", quality=q)
            if buf.tell() <= THUMB_MAX:
                with open(dst, "wb") as f:
                    f.write(buf.getvalue())
                return {"ok": True, "bytes": buf.tell()}
    return {"ok": False, "error": "thumb"}


def main(argv) -> int:
    try:
        import PIL  # noqa: F401
    except ImportError:
        print(json.dumps({"ok": False, "error": "image_tool_missing"}))
        return 2
    try:
        r = fit(argv[1], argv[2], int(argv[3]) if len(argv) > 3 else LIMIT) if argv[0] == "fit" else thumb(argv[1], argv[2])
    except Exception as e:
        r = {"ok": False, "error": str(e) if str(e) == "too_big_after_compress" else "cannot_open", "detail": type(e).__name__}
    print(json.dumps(r))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
