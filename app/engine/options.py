"""Per-tool options. Pure pydantic so the slim web image can validate them too."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Opts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CompressOptions(_Opts):
    mode: Literal["lossless", "high", "small", "target"] = "high"
    target_mb: float | None = Field(None, gt=0.01, le=1000)
    level: int = Field(1, ge=1, le=6)  # starting point for "target", from the size estimate

    @model_validator(mode="after")
    def _target_given(self) -> "CompressOptions":
        if self.mode == "target" and self.target_mb is None:
            raise ValueError("Choose a target size.")
        return self


class PageSpec(_Opts):
    page: int = Field(ge=0)  # 0-based index into the source PDF
    rotate: Literal[0, 90, 180, 270] = 0


class MergePageSpec(PageSpec):
    file: int = Field(ge=0)  # 0-based index in upload order


class MergeOptions(_Opts):
    pages: list[MergePageSpec] | None = Field(None, min_length=1, max_length=20000)

    @model_validator(mode="after")
    def _unique(self) -> "MergeOptions":
        if self.pages and len({(p.file, p.page) for p in self.pages}) != len(self.pages):
            raise ValueError("Each page can appear only once.")
        return self


class OrganizeOptions(_Opts):
    pages: list[PageSpec] = Field(min_length=1, max_length=5000)

    @model_validator(mode="after")
    def _unique(self) -> "OrganizeOptions":
        if len({p.page for p in self.pages}) != len(self.pages):
            raise ValueError("Each page can appear only once.")
        return self


class SplitOptions(_Opts):
    mode: Literal["ranges", "every"] = "every"
    ranges: str = Field("", max_length=1000)  # e.g. "1-3, 5, 8-10" (1-based, inclusive)
    every: int = Field(1, ge=1, le=1000)

    @model_validator(mode="after")
    def _ranges_given(self) -> "SplitOptions":
        if self.mode == "ranges" and not self.ranges.strip():
            raise ValueError("Enter the page ranges to extract.")
        return self


class ImagesToPdfOptions(_Opts):
    page_size: Literal["fit", "a4", "letter"] = "a4"
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    margin_mm: int = Field(10, ge=0, le=50)  # ignored for "fit"


class PdfToImagesOptions(_Opts):
    format: Literal["png", "jpeg", "webp"] = "png"
    dpi: Literal[72, 150, 300] = 150
    pages: str = Field("", max_length=1000)  # "" = all, else ranges like "1-3, 5"


class ConvertImagesOptions(_Opts):
    format: Literal["jpeg", "png", "webp", "avif"] = "jpeg"
    quality: int = Field(85, ge=30, le=100)  # ignored for PNG (always lossless)
    max_size: int = Field(0, ge=0, le=20000)  # longest edge in px; 0 = keep
    keep_metadata: bool = False  # False drops EXIF/GPS/XMP but keeps the colour profile


class ProtectOptions(_Opts):
    password: str = Field("", max_length=128)  # secret: never stored, see Tool.secret_fields
    allow_print: bool = True
    allow_copy: bool = True
    allow_edit: bool = True


class UnlockOptions(_Opts):
    password: str = Field("", max_length=128)  # secret; empty works for edit-restricted PDFs


class WatermarkOptions(_Opts):
    text: str = Field("CONFIDENTIAL", min_length=1, max_length=100)
    size: int = Field(60, ge=8, le=200)
    opacity: int = Field(20, ge=5, le=100)  # percent
    angle: int = Field(45, ge=-90, le=90)
    color: Literal["gray", "red", "blue"] = "gray"
    pages: str = Field("", max_length=1000)  # "" = all


class PageNumbersOptions(_Opts):
    position: Literal[
        "bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left"
    ] = "bottom-center"
    format: Literal["n", "n_of_total", "page_n_of_total", "halaman_n_dari_total"] = "n"
    start: int = Field(1, ge=0, le=100000)
    skip_first: bool = False
    size: int = Field(10, ge=6, le=36)
    margin_mm: int = Field(12, ge=3, le=50)


class OcrOptions(_Opts):
    mode: Literal["skip", "redo"] = "skip"  # skip pages with text, or replace an old text layer
    language: Literal["ind+eng", "ind", "eng"] = "ind+eng"
    deskew: bool = False  # re-encodes straightened pages, so it is opt-in
    max_pages: int = Field(300, ge=1, le=10000)  # set from policy by the worker, not the user

    @model_validator(mode="after")
    def _compatible(self) -> "OcrOptions":
        if self.mode == "redo" and self.deskew:
            raise ValueError("Straightening can't be combined with replacing existing text.")
        return self
