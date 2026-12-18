"""Per-tool options. Pure pydantic so the slim web image can validate them too."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Opts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CompressOptions(_Opts):
    mode: Literal["lossless", "high", "small"] = "high"


class MergeOptions(_Opts):
    pass


class PageSpec(_Opts):
    page: int = Field(ge=0)  # 0-based index into the source PDF
    rotate: Literal[0, 90, 180, 270] = 0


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
