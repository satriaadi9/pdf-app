"""Fails fast if the worker image is missing a binary, language pack or codec."""

import re
import shutil
import subprocess

import pytest


def run(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30).stdout


@pytest.mark.parametrize("binary", ["gs", "qpdf", "tesseract", "pngquant", "unpaper"])
def test_binary_present(binary: str) -> None:
    assert shutil.which(binary), f"{binary} not on PATH"


def test_ghostscript_is_v10_or_newer() -> None:
    assert int(run("gs", "--version").split(".")[0]) >= 10


def test_tesseract_has_indonesian_and_english() -> None:
    langs = set(run("tesseract", "--list-langs").split())
    assert {"ind", "eng"} <= langs


def test_python_engines_import() -> None:
    import img2pdf  # noqa: F401
    import magic
    import ocrmypdf  # noqa: F401
    import pikepdf
    import pypdfium2  # noqa: F401
    import reportlab  # noqa: F401

    assert magic.from_buffer(b"%PDF-1.7\n", mime=True) == "application/pdf"
    assert re.match(r"\d+\.", pikepdf.__libqpdf_version__)


def test_vips_codecs() -> None:
    import pyvips

    for loader in ("heifload", "webpload", "jpegload", "pngload"):
        assert pyvips.type_find("VipsForeignLoad", loader), f"vips cannot read via {loader}"
    for saver in ("heifsave", "webpsave", "jpegsave", "pngsave"):
        assert pyvips.type_find("VipsForeignSave", saver), f"vips cannot write via {saver}"


def test_vips_avif_roundtrip() -> None:
    import pyvips

    img = pyvips.Image.black(32, 32, bands=3) + 128
    data = img.heifsave_buffer(compression="av1", Q=60)
    back = pyvips.Image.new_from_buffer(data, "")
    assert (back.width, back.height) == (32, 32)
