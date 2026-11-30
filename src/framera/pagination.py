"""Cursor pages. Iterate a page to walk every item across pages: each next page starts after the last
item's id (``starting_after``) until ``hasMore`` is false. ``page["data"]`` and ``page["hasMore"]``
read the raw ``{ object: 'list', data, hasMore }`` answer too."""

from __future__ import annotations

from typing import Any, AsyncIterator, Awaitable, Callable, Generator, Generic, Iterator, List, Mapping, Optional, TypeVar

__all__ = ["SyncPage", "AsyncPage", "AsyncPaginator"]

T = TypeVar("T")


def _has_more(payload: Mapping[str, Any]) -> bool:
    return bool(payload.get("hasMore", payload.get("has_more", False)))


class SyncPage(Generic[T]):
    """One page of a list. ``data`` holds this page; iterating walks every page."""

    def __init__(self, payload: Mapping[str, Any], fetch: Callable[[Optional[str]], Mapping[str, Any]]) -> None:
        self.data: List[T] = list(payload.get("data") or [])
        self.has_more: bool = _has_more(payload)
        self.object: str = str(payload.get("object") or "list")
        self._fetch = fetch

    def __getitem__(self, key: str) -> Any:
        return {"object": self.object, "data": self.data, "hasMore": self.has_more}[key]

    def next_page(self) -> Optional["SyncPage[T]"]:
        if not self.has_more or not self.data:
            return None
        return SyncPage(self._fetch(str(self.data[-1]["id"])), self._fetch)  # type: ignore[index]

    def iter_pages(self) -> Iterator["SyncPage[T]"]:
        page: Optional[SyncPage[T]] = self
        while page is not None:
            yield page
            page = page.next_page()

    def auto_paging_iter(self) -> Iterator[T]:
        for page in self.iter_pages():
            yield from page.data

    def __iter__(self) -> Iterator[T]:
        return self.auto_paging_iter()

    def __repr__(self) -> str:
        return f"SyncPage(items={len(self.data)}, has_more={self.has_more})"


class AsyncPage(Generic[T]):
    """One page of a list. ``data`` holds this page; ``async for`` walks every page."""

    def __init__(self, payload: Mapping[str, Any], fetch: Callable[[Optional[str]], Awaitable[Mapping[str, Any]]]) -> None:
        self.data: List[T] = list(payload.get("data") or [])
        self.has_more: bool = _has_more(payload)
        self.object: str = str(payload.get("object") or "list")
        self._fetch = fetch

    def __getitem__(self, key: str) -> Any:
        return {"object": self.object, "data": self.data, "hasMore": self.has_more}[key]

    async def next_page(self) -> Optional["AsyncPage[T]"]:
        if not self.has_more or not self.data:
            return None
        return AsyncPage(await self._fetch(str(self.data[-1]["id"])), self._fetch)  # type: ignore[index]

    async def iter_pages(self) -> AsyncIterator["AsyncPage[T]"]:
        page: Optional[AsyncPage[T]] = self
        while page is not None:
            yield page
            page = await page.next_page()

    async def auto_paging_iter(self) -> AsyncIterator[T]:
        async for page in self.iter_pages():
            for item in page.data:
                yield item

    def __aiter__(self) -> AsyncIterator[T]:
        return self.auto_paging_iter()

    def __repr__(self) -> str:
        return f"AsyncPage(items={len(self.data)}, has_more={self.has_more})"


class AsyncPaginator(Generic[T]):
    """What async ``list()`` returns: ``await`` it for the first page, or ``async for`` over it
    for every item."""

    def __init__(self, fetch: Callable[[Optional[str]], Awaitable[Mapping[str, Any]]], starting_after: Optional[str]) -> None:
        self._fetch = fetch
        self._starting_after = starting_after

    async def _first(self) -> AsyncPage[T]:
        return AsyncPage(await self._fetch(self._starting_after), self._fetch)

    def __await__(self) -> Generator[Any, None, AsyncPage[T]]:
        return self._first().__await__()

    async def _items(self) -> AsyncIterator[T]:
        page = await self._first()
        async for item in page:
            yield item

    def __aiter__(self) -> AsyncIterator[T]:
        return self._items()
