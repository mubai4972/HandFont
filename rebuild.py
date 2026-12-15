"""用临时合成工程生成可双击的离线试写台。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from handfont.demo import run_demo
from studio.pack import pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("dist/HandFont.html"))
    parser.add_argument("--charset", default="common-1000",
                        choices=["sample-only", "common-1000", "common-3500", "gb2312-1", "gb2312"])
    args = parser.parse_args()
    with TemporaryDirectory(prefix="handfont-demo-") as temp:
        run_demo(temp, cjk=80, charset=args.charset, paper="none")
        pack(temp, args.out, synthetic=True)


if __name__ == "__main__":
    main()
