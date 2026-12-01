from typing import Literal, Optional

from pydantic import BaseModel


class PushRequest(BaseModel):
    do_reset: Optional[int] = 0


class SearchRequest(BaseModel):
    text: str
    limit: Optional[int] = 5


class RetrievalRequest(SearchRequest):
    mode: Literal["dense", "hybrid"] = "dense"
