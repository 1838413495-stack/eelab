"""文档解析与 OCR 适配层单元测试（issue #11）。"""

from __future__ import annotations

import io
import json
import struct
import urllib.error
import urllib.request
import zipfile
import zlib

import pytest

from app.core.config import Settings
from app.core.doc_parser import (
    BuiltinPdfExtractor,
    CompositeDocumentParser,
    DocxExtractor,
    HttpOcrEngine,
    ImageExtractor,
    NormalizedBBox,
    OcrResult,
    ParsedBlock,
    ParsingPermanentError,
    ParsingTransientError,
    PlainTextExtractor,
    inspect_image_size,
)
from app.modules.reports.parsing import section_plain_text


def _minimal_png(width: int = 32, height: int = 16) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_scanline = b"\x00" + (b"\x00\x00\x00" * width)
    idat = zlib.compress(raw_scanline * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _minimal_docx(*, with_image: bool = False) -> bytes:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>实验目的</w:t></w:r>
    </w:p>
    <w:p><w:r><w:t>掌握共射放大电路静态工作点的测量方法。</w:t></w:r></w:p>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>数据记录</w:t></w:r>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>实测值</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Uc</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>6.12 V</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
        if with_image:
            zf.writestr("word/media/waveform.png", _minimal_png(640, 480))
    return buf.getvalue()


def _minimal_pdf(text: str = "1. Purpose: Measure voltage gain") -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    compressed = zlib.compress(stream)
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
        + f"4 0 obj << /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
        + compressed
        + b"\nendstream\nendobj\n%%EOF\n"
    )


class _FakeOcr:
    name = "fake-ocr"

    def recognize(
        self, image_bytes: bytes, *, content_type: str | None = None
    ) -> tuple[OcrResult, ...]:
        return (
            OcrResult(
                text="Vpp = 2.40 V",
                kind="TEXT",
                bbox=NormalizedBBox(0.1, 0.2, 0.5, 0.15),
                confidence=0.96,
            ),
            OcrResult(
                text=r"A_u = -\beta \frac{R_L'}{r_{be}}",
                kind="FORMULA",
                bbox=NormalizedBBox(0.1, 0.5, 0.6, 0.2),
                confidence=0.91,
            ),
        )


def test_normalized_bbox_clamps_and_validates() -> None:
    box = NormalizedBBox.from_xyxy(-10, 50, 210, 150, width=200, height=200)
    assert box == NormalizedBBox(0.0, 0.25, 1.0, 0.5)
    assert box.to_dict() == {"x": 0.0, "y": 0.25, "w": 1.0, "h": 0.5}

    with pytest.raises(ValueError, match="归一化坐标"):
        NormalizedBBox(1.2, 0.0, 0.1, 0.1)


def test_docx_extractor_parses_headings_tables_and_media_ocr() -> None:
    data = _minimal_docx(with_image=True)
    doc = DocxExtractor(ocr_engine=_FakeOcr()).extract(
        data,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="report.docx",
    )

    assert doc.source_format == "docx"
    assert [b.kind for b in doc.blocks] == ["TEXT", "TEXT", "TEXT", "TABLE", "IMAGE"]
    assert doc.blocks[1].section_hint == "实验目的"
    assert doc.blocks[3].section_hint == "数据记录"
    assert doc.blocks[3].metadata["rows"] == [["项目", "实测值"], ["Uc", "6.12 V"]]
    assert doc.blocks[4].metadata["width"] == 640
    assert doc.blocks[4].metadata["height"] == 480
    assert "Vpp = 2.40 V" in doc.blocks[4].content

    with pytest.raises(ParsingPermanentError, match="损坏"):
        DocxExtractor().extract(
            b"not-a-zip",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )


def test_plaintext_extractor_splits_sections_code_formula_and_table() -> None:
    md = """# 实验原理
放大电路满足公式：
$$
A_u = -g_m R_L'
$$

# 数据记录
| Uce(V) | Ic(mA) |
| --- | --- |
| 5.0 | 2.10 |

```python
print("ok")
```
"""
    doc = PlainTextExtractor().extract(md.encode("utf-8"), content_type="text/markdown")

    assert [b.kind for b in doc.blocks] == ["TEXT", "TEXT", "FORMULA", "TEXT", "TABLE", "CODE"]
    assert doc.blocks[2].section_hint == "实验原理"
    assert doc.blocks[4].metadata["rows"] == [["Uce(V)", "Ic(mA)"], ["5.0", "2.10"]]
    assert doc.blocks[5].metadata["language"] == "python"


def test_builtin_pdf_extractor_handles_flate_stream_and_rejects_broken_or_encrypted() -> None:
    doc = BuiltinPdfExtractor().extract(
        _minimal_pdf("Measured gain is 45.2"), content_type="application/pdf"
    )
    assert doc.source_format == "pdf"
    assert doc.page_count == 1
    assert any("Measured gain is 45.2" in b.content for b in doc.blocks)

    with pytest.raises(ParsingPermanentError, match="加密"):
        BuiltinPdfExtractor().extract(b"%PDF-1.4\n/Encrypt 5 0 R", content_type="application/pdf")

    with pytest.raises(ParsingPermanentError, match="PDF"):
        BuiltinPdfExtractor().extract(b"not a pdf", content_type="application/pdf")


def test_image_extractor_reads_png_dimensions_and_runs_ocr() -> None:
    png = _minimal_png(320, 240)
    assert inspect_image_size(png) == (320, 240)

    doc = ImageExtractor(ocr_engine=_FakeOcr()).extract(
        png, content_type="image/png", filename="scope.png"
    )
    assert doc.source_format == "image"
    assert doc.blocks[0].kind == "IMAGE"
    assert doc.blocks[0].metadata["width"] == 320
    assert doc.blocks[1].kind == "TEXT"
    assert doc.blocks[1].bbox == NormalizedBBox(0.1, 0.2, 0.5, 0.15)
    assert doc.blocks[2].kind == "FORMULA"

    with pytest.raises(ParsingPermanentError):
        ImageExtractor().extract(b"corrupt", content_type="image/png")


def test_http_ocr_engine_maps_results_and_transient_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Resp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    payload = json.dumps(
        {
            "items": [
                {
                    "text": "f = 1.00 kHz",
                    "kind": "TEXT",
                    "bbox": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.1},
                    "confidence": 0.98,
                }
            ]
        }
    ).encode("utf-8")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _Resp(payload))

    res = HttpOcrEngine(endpoint="http://ocr.local:8090").recognize(_minimal_png())
    assert len(res) == 1
    assert res[0].text == "f = 1.00 kHz"
    assert res[0].bbox == NormalizedBBox(0.1, 0.1, 0.3, 0.1)

    def raise_503(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 503, "unavailable", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", raise_503)
    with pytest.raises(ParsingTransientError):
        HttpOcrEngine(endpoint="http://ocr.local:8090").recognize(_minimal_png())

    def raise_400(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "bad image", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", raise_400)
    with pytest.raises(ParsingPermanentError):
        HttpOcrEngine(endpoint="http://ocr.local:8090").recognize(_minimal_png())


def test_composite_parser_routes_from_settings() -> None:
    parser = CompositeDocumentParser.from_settings(
        Settings(_env_file=None, parsing_doc_backend="builtin", parsing_ocr_backend="none")
    )
    doc = parser.extract(
        _minimal_docx(), content_type="application/octet-stream", filename="a.docx"
    )
    assert doc.source_format == "docx"

    with pytest.raises(ParsingPermanentError, match="不支持"):
        parser.extract(b"\x00\x01\x02", content_type="application/octet-stream", filename="a.bin")


def test_section_plain_text_preserves_unicode_codepoint_offsets() -> None:
    # 含 emoji（UTF-16 占 2 个码元，Python 字符串按 1 个 Unicode 码点计）
    blocks_section = {
        "blocks": [
            ParsedBlock(block_id="b1", kind="TEXT", content="结果✅正确").to_dict(),
            ParsedBlock(block_id="b2", kind="TEXT", content="误差 2.1%").to_dict(),
        ]
    }
    plain = section_plain_text(blocks_section)
    assert plain == "结果✅正确\n误差 2.1%"
    assert plain[3:5] == "正确"

    tiptap_section = {
        "type": "doc",
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "第一行"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "第二行"}]},
        ],
    }
    assert section_plain_text(tiptap_section) == "第一行\n第二行"
