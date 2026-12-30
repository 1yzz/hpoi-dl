"""End-to-end export pipeline: fetch pages, download images concurrently, and process them in worker processes."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from hpoi_dl.download import FetchError, fetch_hobby, fetch_image, make_client
from hpoi_dl.parser import HobbyPage, safe_dirname
from hpoi_dl.process import EXTENSIONS, ExportOptions, ExportResult, export_image, init_worker

_MAX_WORKERS = 6


@dataclass(frozen=True)
class JobConfig:
    hobby_ids: tuple[int, ...]
    out_dir: str
    options: ExportOptions
    concurrency: int = 6
    skip_existing: bool = False


@dataclass(frozen=True)
class EntrySummary:
    hobby_id: int
    title: str
    out_dir: str
    total: int
    succeeded: int
    skipped: int
    failed: int
    total_bytes: int = 0
    error: str | None = None


@dataclass(frozen=True)
class JobSummary:
    entries: tuple[EntrySummary, ...]
    cancelled: bool
    elapsed_sec: float

    @property
    def total_images(self) -> int:
        return sum(e.total for e in self.entries)

    @property
    def succeeded(self) -> int:
        return sum(e.succeeded for e in self.entries)

    @property
    def skipped(self) -> int:
        return sum(e.skipped for e in self.entries)

    @property
    def failed(self) -> int:
        return sum(e.failed for e in self.entries)

    @property
    def total_bytes(self) -> int:
        return sum(e.total_bytes for e in self.entries)


@dataclass(frozen=True)
class PipelineEvent:
    kind: str
    hobby_id: int | None = None
    title: str = ""
    index: int = 0
    entry_total: int = 0
    done_count: int = 0
    total_count: int = 0
    url: str = ""
    path: str = ""
    message: str = ""
    result: ExportResult | None = None
    entry: EntrySummary | None = None
    summary: JobSummary | None = None


EventCallback = Callable[[PipelineEvent], None]


def _emit(callback: EventCallback | None, event: PipelineEvent) -> None:
    if callback is not None:
        callback(event)


def _format_filename(index: int, total: int, fmt: str) -> str:
    width = max(3, len(str(total)))
    return f"{index:0{width}d}{EXTENSIONS[fmt]}"


async def _await_cancellable(coro, cancel_event: threading.Event | None):
    """Run a coroutine and cancel it promptly if `cancel_event` becomes set."""
    if cancel_event is None:
        return await coro
    task = asyncio.create_task(coro)

    async def _watch() -> None:
        while not cancel_event.is_set():
            await asyncio.sleep(0.1)
        if not task.done():
            task.cancel()

    watcher = asyncio.create_task(_watch())
    try:
        return await task
    finally:
        if not watcher.done():
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass


async def preview_hobbies(
    hobby_ids: list[int] | tuple[int, ...],
    *,
    concurrency: int = 4,
    cancel_event: threading.Event | None = None,
    on_event: EventCallback | None = None,
) -> list[tuple[int, HobbyPage | None, str | None]]:
    """Fetch entry metadata and image counts without downloading image bytes."""
    results: list[tuple[int, HobbyPage | None, str | None]] = []
    async with make_client(max(1, concurrency)) as client:
        for hobby_id in hobby_ids:
            if cancel_event and cancel_event.is_set():
                _emit(on_event, PipelineEvent(kind="cancelled"))
                break
            _emit(on_event, PipelineEvent(kind="parsing", hobby_id=hobby_id))
            try:
                page = await _await_cancellable(fetch_hobby(client, hobby_id), cancel_event)
            except asyncio.CancelledError:
                _emit(on_event, PipelineEvent(kind="cancelled"))
                break
            except FetchError as exc:
                msg = str(exc)
                results.append((hobby_id, None, msg))
                _emit(on_event, PipelineEvent(kind="parse_error", hobby_id=hobby_id, message=msg))
            except Exception as exc:  # noqa: BLE001
                msg = f"解析失败（{type(exc).__name__}: {exc}）"
                results.append((hobby_id, None, msg))
                _emit(on_event, PipelineEvent(kind="parse_error", hobby_id=hobby_id, message=msg))
            else:
                results.append((hobby_id, page, None))
                _emit(
                    on_event,
                    PipelineEvent(
                        kind="parsed",
                        hobby_id=hobby_id,
                        title=page.title,
                        entry_total=len(page.images),
                    ),
                )
    return results


async def export_selected_images(
    image_sources: Sequence[str],
    out_dir: str,
    options: ExportOptions,
    *,
    concurrency: int = 6,
    cancel_event: threading.Event | None = None,
    on_event: EventCallback | None = None,
) -> list[ExportResult]:
    """Download remote URLs (or read local files) and export them concurrently in order.

    Used by the product publish workbench to produce the selected ~4 1:1 JPG detail images.
    """
    sources = [src.strip() for src in image_sources if src.strip()]
    if not sources:
        return []

    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    total = len(sources)
    done_count = 0
    ordered_results: list[ExportResult | None] = [None] * total
    worker_count = max(1, min(os.cpu_count() or 2, _MAX_WORKERS, total))
    loop = asyncio.get_running_loop()
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async with make_client(max(1, concurrency)) as client:
        with ProcessPoolExecutor(max_workers=worker_count, initializer=init_worker) as pool:

            async def _one(idx: int, src: str) -> None:
                nonlocal done_count
                if cancel_event and cancel_event.is_set():
                    return
                out_path = target_dir / _format_filename(idx, total, options.fmt)
                async with semaphore:
                    if cancel_event and cancel_event.is_set():
                        return
                    try:
                        if src.startswith(("http://", "https://")):
                            raw = await fetch_image(client, src)
                        else:
                            raw = Path(src).read_bytes()
                        if cancel_event and cancel_event.is_set():
                            return
                        res = await loop.run_in_executor(pool, export_image, raw, str(out_path), options)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        done_count += 1
                        _emit(
                            on_event,
                            PipelineEvent(
                                kind="image_error",
                                index=idx,
                                entry_total=total,
                                done_count=done_count,
                                total_count=total,
                                url=src,
                                path=str(out_path),
                                message=str(exc) or type(exc).__name__,
                            ),
                        )
                    else:
                        ordered_results[idx - 1] = res
                        done_count += 1
                        _emit(
                            on_event,
                            PipelineEvent(
                                kind="image_done",
                                index=idx,
                                entry_total=total,
                                done_count=done_count,
                                total_count=total,
                                url=src,
                                path=res.path,
                                result=res,
                            ),
                        )

            tasks = [asyncio.create_task(_one(idx, src)) for idx, src in enumerate(sources, start=1)]

            async def _watch() -> None:
                if cancel_event is None:
                    return
                while not cancel_event.is_set():
                    await asyncio.sleep(0.1)
                for task in tasks:
                    if not task.done():
                        task.cancel()

            watcher = asyncio.create_task(_watch()) if cancel_event is not None else None
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                if watcher is not None and not watcher.done():
                    watcher.cancel()
                    try:
                        await watcher
                    except asyncio.CancelledError:
                        pass

    return [res for res in ordered_results if res is not None]


async def run_job(
    config: JobConfig,
    *,
    cancel_event: threading.Event | None = None,
    on_event: EventCallback | None = None,
) -> JobSummary:
    """Fetch all requested entries and export every official/intelligence image."""
    started = time.monotonic()
    concurrency = max(1, config.concurrency)
    base_dir = Path(config.out_dir)

    parsed_pages: list[HobbyPage] = []
    entries: list[EntrySummary] = []
    cancelled = False

    async with make_client(concurrency) as client:
        # Phase 1: parse entry pages so we know the exact total image count.
        for hobby_id in config.hobby_ids:
            if cancel_event and cancel_event.is_set():
                cancelled = True
                break
            _emit(on_event, PipelineEvent(kind="parsing", hobby_id=hobby_id))
            try:
                page = await _await_cancellable(fetch_hobby(client, hobby_id), cancel_event)
            except asyncio.CancelledError:
                cancelled = True
                break
            except FetchError as exc:
                msg = str(exc)
                summary = EntrySummary(
                    hobby_id=hobby_id,
                    title=f"hobby_{hobby_id}",
                    out_dir="",
                    total=0,
                    succeeded=0,
                    skipped=0,
                    failed=0,
                    error=msg,
                )
                entries.append(summary)
                _emit(on_event, PipelineEvent(kind="parse_error", hobby_id=hobby_id, message=msg))
                _emit(on_event, PipelineEvent(kind="entry_done", hobby_id=hobby_id, entry=summary))
            except Exception as exc:  # noqa: BLE001
                msg = f"解析失败（{type(exc).__name__}: {exc}）"
                summary = EntrySummary(
                    hobby_id=hobby_id,
                    title=f"hobby_{hobby_id}",
                    out_dir="",
                    total=0,
                    succeeded=0,
                    skipped=0,
                    failed=0,
                    error=msg,
                )
                entries.append(summary)
                _emit(on_event, PipelineEvent(kind="parse_error", hobby_id=hobby_id, message=msg))
                _emit(on_event, PipelineEvent(kind="entry_done", hobby_id=hobby_id, entry=summary))
            else:
                parsed_pages.append(page)
                _emit(
                    on_event,
                    PipelineEvent(
                        kind="parsed",
                        hobby_id=hobby_id,
                        title=page.title,
                        entry_total=len(page.images),
                    ),
                )

        total_images = sum(len(p.images) for p in parsed_pages)
        done_count = 0

        if not cancelled and parsed_pages:
            worker_count = max(1, min(os.cpu_count() or 2, _MAX_WORKERS, max(1, total_images)))
            loop = asyncio.get_running_loop()
            semaphore = asyncio.Semaphore(concurrency)
            pool: ProcessPoolExecutor | None = (
                ProcessPoolExecutor(max_workers=worker_count, initializer=init_worker)
                if total_images > 0
                else None
            )
            try:
                for page in parsed_pages:
                    if cancel_event and cancel_event.is_set():
                        cancelled = True
                        break

                    entry_dir = base_dir / safe_dirname(page.title, page.hobby_id)
                    if not page.images:
                        summary = EntrySummary(
                            hobby_id=page.hobby_id,
                            title=page.title,
                            out_dir=str(entry_dir),
                            total=0,
                            succeeded=0,
                            skipped=0,
                            failed=0,
                            error="未找到官图或情报图片",
                        )
                        entries.append(summary)
                        _emit(on_event, PipelineEvent(kind="entry_done", hobby_id=page.hobby_id, entry=summary))
                        continue

                    entry_dir.mkdir(parents=True, exist_ok=True)
                    entry_total = len(page.images)
                    succeeded = 0
                    skipped = 0
                    failed = 0
                    entry_bytes = 0

                    async def _process_one(idx: int, url: str) -> None:
                        nonlocal done_count, succeeded, skipped, failed, entry_bytes
                        if cancel_event and cancel_event.is_set():
                            return

                        out_path = entry_dir / _format_filename(idx, entry_total, config.options.fmt)
                        if config.skip_existing and out_path.is_file() and out_path.stat().st_size > 0:
                            skipped += 1
                            done_count += 1
                            _emit(
                                on_event,
                                PipelineEvent(
                                    kind="image_skipped",
                                    hobby_id=page.hobby_id,
                                    title=page.title,
                                    index=idx,
                                    entry_total=entry_total,
                                    done_count=done_count,
                                    total_count=total_images,
                                    url=url,
                                    path=str(out_path),
                                ),
                            )
                            return

                        async with semaphore:
                            if cancel_event and cancel_event.is_set():
                                return
                            try:
                                raw = await fetch_image(client, url)
                                if cancel_event and cancel_event.is_set():
                                    return
                                assert pool is not None
                                result = await loop.run_in_executor(
                                    pool,
                                    export_image,
                                    raw,
                                    str(out_path),
                                    config.options,
                                )
                            except asyncio.CancelledError:
                                raise
                            except Exception as exc:  # noqa: BLE001
                                failed += 1
                                done_count += 1
                                _emit(
                                    on_event,
                                    PipelineEvent(
                                        kind="image_error",
                                        hobby_id=page.hobby_id,
                                        title=page.title,
                                        index=idx,
                                        entry_total=entry_total,
                                        done_count=done_count,
                                        total_count=total_images,
                                        url=url,
                                        path=str(out_path),
                                        message=str(exc) or type(exc).__name__,
                                    ),
                                )
                            else:
                                succeeded += 1
                                entry_bytes += result.size
                                done_count += 1
                                _emit(
                                    on_event,
                                    PipelineEvent(
                                        kind="image_done",
                                        hobby_id=page.hobby_id,
                                        title=page.title,
                                        index=idx,
                                        entry_total=entry_total,
                                        done_count=done_count,
                                        total_count=total_images,
                                        url=url,
                                        path=result.path,
                                        result=result,
                                    ),
                                )

                    tasks = [
                        asyncio.create_task(_process_one(idx, url))
                        for idx, url in enumerate(page.images, start=1)
                    ]

                    async def _watch_cancel() -> None:
                        if cancel_event is None:
                            return
                        while not cancel_event.is_set():
                            await asyncio.sleep(0.1)
                        for task in tasks:
                            if not task.done():
                                task.cancel()

                    watcher = asyncio.create_task(_watch_cancel()) if cancel_event is not None else None
                    try:
                        await asyncio.gather(*tasks, return_exceptions=True)
                    finally:
                        if watcher is not None and not watcher.done():
                            watcher.cancel()
                            try:
                                await watcher
                            except asyncio.CancelledError:
                                pass

                    if cancel_event and cancel_event.is_set():
                        cancelled = True

                    summary = EntrySummary(
                        hobby_id=page.hobby_id,
                        title=page.title,
                        out_dir=str(entry_dir),
                        total=entry_total,
                        succeeded=succeeded,
                        skipped=skipped,
                        failed=failed,
                        total_bytes=entry_bytes,
                    )
                    entries.append(summary)
                    _emit(on_event, PipelineEvent(kind="entry_done", hobby_id=page.hobby_id, entry=summary))
                    if cancelled:
                        break
            finally:
                if pool is not None:
                    pool.shutdown(wait=True, cancel_futures=True)

    job_summary = JobSummary(
        entries=tuple(entries),
        cancelled=cancelled,
        elapsed_sec=time.monotonic() - started,
    )
    if cancelled:
        _emit(on_event, PipelineEvent(kind="cancelled", summary=job_summary))
    _emit(on_event, PipelineEvent(kind="finished", summary=job_summary))
    return job_summary
