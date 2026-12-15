# 随项目提供的字形和数据来源

以下路径从 HandFont 根目录起算。2026 年 12 月 15 日核对了项目数据、三份 TTF 的内嵌版本和上游许可。[原始网址与 SHA-256 校验值](sources.json)供复核。

| 项目文件 | 来源和用途 | 本地许可原文 |
|---|---|---|
| `handfont/data/hanzi_medians.json.gz` | [Make Me a Hanzi](https://github.com/skishore/makemeahanzi) 的 `graphics.txt`，源自文鼎 PL 简中楷及 UKai。项目提取 9,574 个字符的有序笔画中线，用于补字并按个人笔迹重绘。 | [上游说明](MakeMeAHanzi-COPYING.txt) · 文鼎公众授权书 [简体](APL/zh_CN.UTF-8/ARPHICPL.TXT) / [繁体](APL/zh_TW.UTF-8/ARPHICPL.TXT) / [英文](APL/english/ARPHICPL.TXT) |
| `handfont/data/hanzi_decomp.json.gz` | 同项目 `dictionary.txt`，上游包括 Unihan 和 CJKlib。项目筛选、重排并压缩 9,574 条部件、部首及笔画对应信息。 | [Unicode 声明与 LGPL 3](MakeMeAHanzi-LGPL.txt) · [GPL 3](GNU-GPL-3.0.txt)。上游允许选择 LGPL 3 或后续版本。 |
| `handfont/data/fonts/` 的三个 TTF | [DejaVu 2.37](https://github.com/dejavu-fonts/dejavu-fonts/tree/version_2_37)。Sans ExtraLight 和 Sans 提供部分拉丁字母、希腊字母及符号的骨架。Math TeX Gyre 用于数学排版校准及后备字形。 | [完整许可](DejaVu-2.37-LICENSE.txt)，含 Bitstream Vera、Arev、TeX Gyre DJV Math 和 AMSFonts 条款。 |
| `handfont/data/cjk_freq_gb2312.txt` | 按项目文档和 `charsets.py` 的记录，由 [jieba](https://github.com/fxsjy/jieba) 词频折算出 6,763 个 GB2312 汉字的排序。 | [MIT](jieba-MIT.txt)，Copyright © 2013 Sun Junyi。 |

## 分发前应核对的事项

- 个人照片和独立提取的手写样本单独管理。这份清单不授予他人使用个人笔迹的权利。
- 如果分发文鼎许可涵盖的修改物，请按第 1、2 条保留原样的 `ARPHICPL.TXT`，在每份修改文件中显著注明修改方式和时间，并按许可向第三方提供整个修改物。对含个人字形与补字的混合字体，应先核对整件作品的适用条款。
- 分发部件数据时要保留 Unicode 声明和修改说明，按 LGPL 履行对应源文件等义务。分发 DejaVu 字体或衍生字体时要核对版权声明、改名及单独销售限制。随附 jieba 的相关材料时请保留 MIT 声明。

## 核验范围

项目原有的 Make Me a Hanzi 来源说明与上游逐字节一致。三份字体的内嵌版本均为 2.37。项目未记录最初提取两份汉字数据和 jieba 字频所用的确切提交与日期，清单中的版本链接用于定位许可文本。运行时另装的 Python 包依各自许可使用。
