"""项目目录与样本库。

<project>/
  project.json     名称/版本
  params.json      参数当前值（含来源）
  template/        模板 PDF/PNG + template.json（格子坐标清单）
  scans/           原始扫描/照片（副本）
  samples/         切出的样本（PNG 墨迹覆盖率图）+ samples.json
  calibration/     数学校准测量结果
  style/           风格拟合结果
  build/           字体文件
  outputs/         渲染结果
  logs/            参数变更、决策、Agent 会话日志
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np
from PIL import Image

from .params import ParamStore


@dataclass
class Sample:
    id: str
    char: str
    variant: int
    type: str                 # cjk / latin / calib
    file: str                 # 相对 project 的 PNG 路径
    em_box: list              # [x0, y0, x1, y1] 该图对应的 em 坐标范围
    em_px: float
    status: str = "ok"        # ok / rejected / empty
    flags: list = field(default_factory=list)
    notes: str = ""
    source: str = ""          # 来自哪张扫描图
    latex: str = ""
    parser: str = ""
    metrics: dict = field(default_factory=dict)

    def origin_px(self):
        """em 坐标原点(0,0)在样本图中的像素位置。"""
        return (-self.em_box[0] * self.em_px, self.em_box[3] * self.em_px)


class Project:
    def __init__(self, root):
        self.root = Path(root)
        self.params = ParamStore(self.root / "params.json")
        self._samples: dict[str, Sample] | None = None

    # ---------------------------------------------------------------- lifecycle
    @classmethod
    def init(cls, root, name="MyHand"):
        root = Path(root)
        for d in ("template", "scans", "samples", "calibration", "style", "build", "outputs", "logs", "fonts"):
            (root / d).mkdir(parents=True, exist_ok=True)
        meta = root / "project.json"
        if not meta.exists():
            meta.write_text(json.dumps({"name": name, "created": time.strftime("%Y-%m-%d %H:%M"),
                                        "handfont": "0.3"}, ensure_ascii=False, indent=1), encoding="utf-8")
        p = cls(root)
        if p.params.source("font.family") == "default":
            p.params.set("font.family", name, "user", "init")
            p.params.save()
        return p

    def path(self, *parts) -> Path:
        return self.root.joinpath(*parts)

    # ---------------------------------------------------------------- template
    def manifest(self) -> dict:
        f = self.path("template", "template.json")
        if not f.exists():
            raise FileNotFoundError("还没有生成模板：先运行 handfont template")
        return json.loads(f.read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- samples
    @property
    def samples(self) -> dict[str, Sample]:
        if self._samples is None:
            f = self.path("samples", "samples.json")
            self._samples = {}
            if f.exists():
                for d in json.loads(f.read_text(encoding="utf-8")):
                    s = Sample(**d)
                    self._samples[s.id] = s
        return self._samples

    def save_samples(self):
        f = self.path("samples", "samples.json")
        f.write_text(json.dumps([asdict(s) for s in self.samples.values()], ensure_ascii=False, indent=0),
                     encoding="utf-8")

    def add_sample(self, s: Sample, alpha: np.ndarray):
        Image.fromarray((np.clip(alpha, 0, 1) * 255).astype(np.uint8)).save(self.path(s.file))
        self.samples[s.id] = s

    def load_alpha(self, s: Sample) -> np.ndarray:
        return np.asarray(Image.open(self.path(s.file)), np.float32) / 255.0

    def save_alpha(self, s: Sample, alpha):
        Image.fromarray((np.clip(alpha, 0, 1) * 255).astype(np.uint8)).save(self.path(s.file))

    def good_samples(self, types=("cjk", "latin")) -> list[Sample]:
        return [s for s in self.samples.values() if s.status == "ok" and s.type in types]

    def by_char(self) -> dict[str, list[Sample]]:
        out: dict[str, list[Sample]] = {}
        for s in self.good_samples():
            out.setdefault(s.char, []).append(s)
        return out

    # ---------------------------------------------------------------- json helpers
    def read_json(self, *parts, default=None):
        f = self.path(*parts)
        if not f.exists():
            return default
        return json.loads(f.read_text(encoding="utf-8"))

    def write_json(self, data, *parts):
        f = self.path(*parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=_np_default), encoding="utf-8")
        return f

    def log(self, kind: str, rec: dict):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **rec}
        f = self.path("logs", f"{kind}.jsonl")
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=_np_default) + "\n")


def _np_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))
