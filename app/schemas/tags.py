"""Schemas for tags."""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field

from app.domain.tags import Tag
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import Name
from app.schemas.pagination import Page
from app.schemas.problems import ProblemBase


class TagRequest(RequestBody):
    """A tag, as a request to create or update one sends it."""

    name: Name = Field(
        description="The tag's name. Surrounding whitespace is trimmed, and it"
        " must then be 1 to 100 characters long, with no NUL character."
    )


class TagResponse(ApiModel):
    """A tag, as the API returns it."""

    id: UUID = Field(description="The tag's id.")
    name: str = Field(description="The tag's name.")

    @classmethod
    def from_tag(cls, tag: Tag) -> Self:
        """Build the response for a stored tag.

        Args:
            tag: The tag.

        Returns:
            The tag as the API returns it.
        """
        return cls(id=tag.id, name=tag.name)


class TagPage(Page[TagResponse]):
    """One page of a list of tags."""


# Tags are never archived, so unlike the other references this one doesn't
# extend `Reference`, which carries `archivedAt`.
class TagReference(ApiModel):
    """A tag, nested in another record or a problem."""

    id: UUID = Field(description="The tag's id.")
    name: str = Field(description="The tag's name.")

    @classmethod
    def from_tag(cls, tag: Tag) -> Self:
        """Build the reference to a stored tag.

        Args:
            tag: The tag.

        Returns:
            The tag as a nested reference.
        """
        return cls(id=tag.id, name=tag.name)


class TagNameConflictProblem(ProblemBase[Literal["/problems/name-conflict"]]):
    """A `/problems/name-conflict` problem for a tag's name."""

    existing: TagReference = Field(description="The tag that already has the name.")
