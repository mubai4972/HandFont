"""扫描/照片 → 样本（机械层 + 少量参数）。

1. ArUco 标记检测 → 单应矩阵 → 校正到模板坐标（透视、倾斜一并处理）
2. 背景光照估计（形态学闭运算）→ 除法归一化（去阴影/去色偏）
3. 滤色通道（默认红通道，浅红辅助线消失，蓝/黑墨迹保留）→ 软阈值得到墨迹覆盖率
4. 逐格：沿格框做局部对齐微调 → 内缩裁切 → 去噪点 → 质量标记（空/出框/碎片多）
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage

from .project import Project, Sample
from .template import ARUCO_DICT


class ScanError(RuntimeError):
    pass


def imread(path) -> np.ndarray:
    data = np.fromfile(str(path), np.uint8)          # 兼容中文路径
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ScanError(f"无法读取图片 {path}")
    return img


def imwrite(path, img, quality=95):
    ext = Path(path).suffix or ".png"
    ok, buf = cv2.imencode(ext, img, [cv2.IMWRITE_JPEG_QUALITY, quality] if ext.lower() in (".jpg", ".jpeg") else [])
    if ok:
        buf.tofile(str(path))


def detect_markers(img_bgr) -> dict[int, np.ndarray]:
    dic = cv2.aruco.getPredefinedDictionary(ARUCO_DICT)
    prm = cv2.aruco.DetectorParameters()
    prm.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    det = cv2.aruco.ArucoDetector(dic, prm)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    found: dict[int, np.ndarray] = {}
    tries = [gray, cv2.createCLAHE(3.0, (8, 8)).apply(gray)]
    if max(gray.shape) > 3000:
        tries.append(cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
    for g in tries:
        corners, ids, _ = det.detectMarkers(g)
        if ids is None:
            continue
        sc = gray.shape[1] / g.shape[1]
        for c, i in zip(corners, ids.ravel()):
            if int(i) not in found:
                found[int(i)] = c.reshape(4, 2) * sc
        if sum(1 for k in found if k < 4) >= 4:
            break
    return found


def page_homography(found: dict, manifest: dict, page_hint: int | None = None):
    base = manifest["page_id_base"]
    page_ids = [k - base for k in found if k >= base]
    pi = page_hint if page_hint is not None else (page_ids[0] if page_ids else None)
    if pi is None:
        if len(manifest["pages"]) == 1:
            pi = 0
        else:
            raise ScanError("没找到页码标记：请确认页眉左上的小方块入镜，或用 --page 指定页序（从 1 开始）")
    if not (0 <= pi < len(manifest["pages"])):
        raise ScanError(f"页码 {pi + 1} 不在当前模板里（模板共 {len(manifest['pages'])} 页）")
    page = manifest["pages"][pi]
    src, dst = [], []
    for mid, pts in page["markers"].items():
        mid = int(mid)
        if mid in found:
            src.append(found[mid])
            dst.append(np.array(pts, float))
    if len(src) < 2:
        raise ScanError(f"只检测到 {len(src)} 个定位标记，至少需要 2 个（建议 4 个角都入镜）")
    src = np.vstack(src).astype(np.float32)
    dst = np.vstack(dst).astype(np.float32)
    Hm, inl = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    if Hm is None:
        raise ScanError("单应矩阵估计失败")
    proj = cv2.perspectiveTransform(src[None], Hm)[0]
    err = float(np.sqrt(np.mean(np.sum((proj - dst) ** 2, 1))))
    return Hm, pi, {"markers_used": len(src) // 4, "reproj_err_px": round(err, 2)}


def background(chan: np.ndarray, k_px: int) -> np.ndarray:
    """亮背景估计：缩小后闭运算（抹掉比核细的深色笔画）再模糊。"""
    f = 4
    small = cv2.resize(chan, (max(8, chan.shape[1] // f), max(8, chan.shape[0] // f)), interpolation=cv2.INTER_AREA)
    ks = max(3, (k_px // f) | 1)
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks)))
    bg = cv2.GaussianBlur(bg, (0, 0), ks / 2)
    return cv2.resize(bg, (chan.shape[1], chan.shape[0]), interpolation=cv2.INTER_LINEAR)


def dropout_channel(img_bgr, mode: str, guide_hex: str) -> np.ndarray:
    if mode == "auto":
        g = guide_hex.lstrip("#")
        r, gg, b = (int(g[i:i + 2], 16) for i in (0, 2, 4))
        mode = "red" if r > gg + 40 and r > b + 40 else "gray"
    if mode == "red":
        return img_bgr[:, :, 2].astype(np.float32) / 255.0
    return cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0


def ink_alpha_map(img_bgr, params, em_px) -> np.ndarray:
    chan = dropout_channel(img_bgr, params["preprocess.dropout"], params["capture.guide_color"])
    k = int(params["preprocess.illum_kernel"] * em_px)
    bg = background(chan, k)
    norm = np.clip(chan / np.maximum(bg, 1e-3), 0, 1.3)
    thr = params["preprocess.ink_threshold"]
    band = 0.12
    return np.clip((thr + band - norm) / (2 * band), 0, 1).astype(np.float32)


def guide_darkness(img_bgr) -> np.ndarray:
    """辅助线在绿通道里偏暗（浅红色），用于沿格框做局部对齐。"""
    g = img_bgr[:, :, 1].astype(np.float32) / 255.0
    bg = background(g, 61)
    return np.clip(1 - g / np.maximum(bg, 1e-3), 0, 1)


def refine_box(dark, box, search=14):
    x, y, w, h = box
    H, W = dark.shape
    x0, y0, x1, y1 = int(x), int(y), int(x + w), int(y + h)

    def best(profile, expect, lo):
        a = max(0, expect - search - lo)
        b = min(len(profile), expect + search - lo + 1)
        if b - a < 3:
            return None
        seg = profile[a:b]
        j = int(np.argmax(seg))
        if seg[j] < 3 * (np.median(profile) + 1e-3) or seg[j] < 0.08:
            return None
        return lo + a + j

    ys = slice(max(0, y0 + int(h * 0.15)), min(H, y1 - int(h * 0.15)))
    xs = slice(max(0, x0 + int(w * 0.15)), min(W, x1 - int(w * 0.15)))
    lo_x = max(0, x0 - search - 2)
    prof_x = dark[ys, lo_x:min(W, x1 + search + 3)].mean(0)
    lo_y = max(0, y0 - search - 2)
    prof_y = dark[lo_y:min(H, y1 + search + 3), xs].mean(1)
    L = best(prof_x, x0, lo_x)
    R = best(prof_x, x1, lo_x)
    T = best(prof_y, y0, lo_y)
    B = best(prof_y, y1, lo_y)
    dx = np.mean([v - e for v, e in ((L, x0), (R, x1)) if v is not None]) if (L or R) else 0.0
    dy = np.mean([v - e for v, e in ((T, y0), (B, y1)) if v is not None]) if (T or B) else 0.0
    return [x + float(dx), y + float(dy), w, h], (float(dx), float(dy))


def clean_cell(alpha, em_px, min_speck_em2):
    lab, n = ndimage.label(alpha > 0.5)
    if n == 0:
        return alpha, 0
    areas = ndimage.sum(np.ones_like(alpha), lab, range(1, n + 1))
    keep = np.zeros(n + 1, bool)
    keep[1:] = areas >= min_speck_em2 * em_px * em_px
    mask = keep[lab]
    # 软边保留：只抹掉被删除连通域附近
    dil = ndimage.binary_dilation(mask, iterations=2)
    return alpha * dil, int(keep.sum())


def cell_metrics(alpha, em_px, em_box, typ):
    m = alpha > 0.5
    area = float(m.sum()) / em_px ** 2
    if area == 0:
        return {"ink_area": 0.0}
    ys, xs = np.nonzero(m)
    ox, oy = -em_box[0] * em_px, em_box[3] * em_px
    bb = [float((xs.min() - ox) / em_px), float((oy - ys.max()) / em_px), float((xs.max() - ox) / em_px),
          float((oy - ys.min()) / em_px)]
    h, w = m.shape
    edge = 2
    touches = bool(m[:edge].any() or m[-edge:].any() or m[:, :edge].any() or m[:, -edge:].any())
    return {"ink_area": round(area, 5), "bbox_em": [round(v, 4) for v in bb], "touches_border": touches}


def scan_image(project: Project, image_path, page_hint: int | None = None, save_debug=True) -> dict:
    params = project.params
    manifest = project.manifest()
    img = imread(image_path)
    found = detect_markers(img)
    Hm, pi, info = page_homography(found, manifest, page_hint)
    W, H = manifest["page_px"]
    page = cv2.warpPerspective(img, Hm, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    em_px = manifest["em_px"]
    alpha = ink_alpha_map(page, params, em_px)
    dark = guide_darkness(page)
    inset = params["preprocess.box_inset"] * em_px
    min_speck = params["preprocess.min_speck"]
    rep = {"image": str(image_path), "page": pi + 1, **info, "cells": 0, "empty": 0, "flagged": []}
    src_name = Path(image_path).name
    shifts = []
    for c in manifest["pages"][pi]["cells"]:
        box, sh = refine_box(dark, c["box"])
        shifts.append(sh)
        x, y, w, h = box
        xi, yi = int(round(x)), int(round(y))
        wi, hi = int(round(w)), int(round(h))
        cell = np.zeros((hi, wi), np.float32)
        a0, b0 = int(np.ceil(inset)), int(np.ceil(inset))
        ys0, ys1 = max(0, yi + b0), min(H, yi + hi - b0)
        xs0, xs1 = max(0, xi + a0), min(W, xi + wi - a0)
        if ys1 > ys0 and xs1 > xs0:
            cell[ys0 - yi:ys1 - yi, xs0 - xi:xs1 - xi] = alpha[ys0:ys1, xs0:xs1]
        cell, ncomp = clean_cell(cell, em_px, min_speck)
        met = cell_metrics(cell, em_px, c["em_box"], c["type"])
        met["components"] = ncomp
        flags = []
        status = "ok"
        if met["ink_area"] < 0.0015:
            status = "empty"
        else:
            if met.get("touches_border"):
                flags.append("touches_border")
            if c["type"] == "cjk" and ncomp > 30 or c["type"] == "latin" and ncomp > 6:
                flags.append("fragmented")
        s = Sample(id=c["id"], char=c["char"], variant=c["variant"], type=c["type"],
                   file=f"samples/{c['id']}.png", em_box=c["em_box"], em_px=em_px, status=status, flags=flags,
                   source=src_name, latex=c.get("latex", ""), parser=c.get("parser", ""), metrics=met)
        old = project.samples.get(s.id)
        if old is not None and old.status == "ok" and status == "empty":
            continue                      # 重复扫描时空格子不覆盖已有样本
        project.add_sample(s, cell)
        rep["cells"] += 1
        rep["empty"] += status == "empty"
        if flags:
            rep["flagged"].append({"id": s.id, "char": s.char, "flags": flags})
    project.save_samples()
    sx = [s[0] for s in shifts]
    sy = [s[1] for s in shifts]
    rep["box_shift_px_median"] = [round(float(np.median(sx)), 2), round(float(np.median(sy)), 2)]
    if save_debug:
        dbg = project.path("outputs", f"scan_page{pi + 1}_rectified.jpg")
        imwrite(dbg, page, 85)
        rep["rectified"] = str(dbg)
    project.log("scans", rep)
    return rep
