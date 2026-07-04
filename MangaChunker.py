#!/usr/bin/env python3
"""Build PDF chunks from folders of images."""

from __future__ import annotations

import argparse
import itertools
import re
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from typing import Iterable

try:
    from PIL import Image, UnidentifiedImageError
    from rich import box
    from rich.align import Align
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.progress_bar import ProgressBar
    from rich.table import Table
    from rich.text import Text
except ModuleNotFoundError as exc:
    missing = exc.name or "a required package"
    print(f"Missing dependency: {missing}", file=sys.stderr)
    print("Install the CLI dependencies with:", file=sys.stderr)
    print("  python -m pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(1) from exc

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
APP_NAME = "MangaChunker"
APP_TAGLINE = "Build tidy PDF chunks from manga and comic image folders."
DEFAULT_WORKERS = 2
MAX_PATH_WIDTH = 74

STATUS_STYLES = {
    "queued": "dim",
    "running": "cyan",
    "writing": "yellow",
    "done": "green",
    "error": "red",
}


@dataclass
class ChunkJob:
    index: int
    total: int
    pdf_name: str
    output_pdf: Path
    image_paths: list[Path]
    first_folder: str
    last_folder: str


@dataclass
class ChunkState:
    job: ChunkJob
    status: str = "queued"
    pages_done: int = 0
    error: str = ""


def natural_key(path: Path) -> list[int | str]:
    """Sort names naturally, so page 2 comes before page 10."""
    def try_int(text: str) -> int | str:
        return int(text) if text.isdigit() else text.lower()

    return [try_int(part) for part in re.split(r"(\d+)", path.name)]


def chunks(items: Iterable[Path], size: int) -> Iterable[list[Path]]:
    iterator = iter(items)
    while True:
        group = list(itertools.islice(iterator, size))
        if not group:
            break
        yield group


def compact_left(text: str, width: int = MAX_PATH_WIDTH) -> str:
    if len(text) <= width:
        return text
    return f"...{text[-(width - 3):]}"


def collect_images(folders: list[Path]) -> list[Path]:
    images = []
    for folder in folders:
        images.extend(
            sorted(
                (
                    item for item in folder.rglob("*")
                    if item.suffix.lower() in IMAGE_EXTS
                ),
                key=natural_key,
            ),
        )
    return images


def collect_single_folder_images(root: Path) -> list[Path]:
    return sorted(
        (
            item for item in root.iterdir()
            if item.is_file() and item.suffix.lower() in IMAGE_EXTS
        ),
        key=natural_key,
    )


def build_folder_jobs(root: Path, output_folder: Path, group_size: int) -> list[ChunkJob]:
    root_name = root.name
    folders = sorted((item for item in root.iterdir() if item.is_dir()), key=natural_key)
    jobs = []

    for folder_group in chunks(folders, group_size):
        image_paths = collect_images(folder_group)
        if not image_paths:
            continue

        first_folder = folder_group[0].name
        last_folder = folder_group[-1].name
        pdf_name = f"{root_name}_{first_folder}-{last_folder}.pdf"
        jobs.append(
            ChunkJob(
                index=len(jobs) + 1,
                total=0,
                pdf_name=pdf_name,
                output_pdf=output_folder / pdf_name,
                image_paths=image_paths,
                first_folder=first_folder,
                last_folder=last_folder,
            ),
        )

    for job in jobs:
        job.total = len(jobs)

    return jobs


def build_single_folder_jobs(root: Path, output_folder: Path, grouping_size: int) -> list[ChunkJob]:
    root_name = root.name
    image_paths = collect_single_folder_images(root)
    jobs = []

    for image_group in chunks(image_paths, grouping_size):
        first_image = image_group[0].stem
        last_image = image_group[-1].stem
        pdf_name = f"{root_name}_{first_image}-{last_image}.pdf"
        jobs.append(
            ChunkJob(
                index=len(jobs) + 1,
                total=0,
                pdf_name=pdf_name,
                output_pdf=output_folder / pdf_name,
                image_paths=image_group,
                first_folder=first_image,
                last_folder=last_image,
            ),
        )

    for job in jobs:
        job.total = len(jobs)

    return jobs


def build_preview_jobs() -> list[ChunkJob]:
    samples = [
        ("A_001-003.pdf", 18, "001", "003"),
        ("Noir_Chapter 004-Chapter 006.pdf", 31, "Chapter 004", "Chapter 006"),
        (
            "This Is A Very Long Manga Name With Symbols (EN) ~ Deluxe Edition "
            "Chapter 007-Chapter 009.pdf",
            40,
            "Chapter 007",
            "Chapter 009",
        ),
        ("Z_999.pdf", 8, "999", "999"),
        (
            "VeryVeryVeryLongSingleTokenTitleWithoutAnySpacesToStressPathWrapping"
            "_Chapter 100-Chapter 105.pdf",
            52,
            "Chapter 100",
            "Chapter 105",
        ),
    ]
    jobs = []
    for index, (pdf_name, pages, first_folder, last_folder) in enumerate(samples, start=1):
        jobs.append(
            ChunkJob(
                index=index,
                total=len(samples),
                pdf_name=pdf_name,
                output_pdf=Path("Preview") / pdf_name,
                image_paths=[Path(f"page-{page:03d}.webp") for page in range(1, pages + 1)],
                first_folder=first_folder,
                last_folder=last_folder,
            ),
        )
    return jobs


def render_help() -> Panel:
    usage = Table.grid(padding=(0, 1))
    usage.add_column(style="bold cyan", no_wrap=True)
    usage.add_column()
    usage.add_row("Folder mode", "python MangaChunker.py ROOT_FOLDER GROUP_SIZE [options]")
    usage.add_row("Single-folder mode", "python MangaChunker.py ROOT_FOLDER -s COUNT [options]")
    usage.add_row("Preview", "python MangaChunker.py --preview")

    arguments = Table(
        title="Arguments",
        box=box.SIMPLE_HEAVY,
        expand=True,
        show_edge=False,
        header_style="bold",
        pad_edge=False,
    )
    arguments.add_column("Name", style="cyan", no_wrap=True)
    arguments.add_column("Required", justify="center", no_wrap=True)
    arguments.add_column("Description")
    arguments.add_row(
        "ROOT_FOLDER",
        "yes",
        "Input folder. In folder mode it contains chapter folders; in single-folder mode it contains images.",
    )
    arguments.add_row(
        "GROUP_SIZE",
        "folder mode",
        "Positive number of direct subfolders to merge into each output PDF chunk.",
    )

    options = Table(
        title="Options",
        box=box.SIMPLE_HEAVY,
        expand=True,
        show_edge=False,
        header_style="bold",
        pad_edge=False,
    )
    options.add_column("Flag", style="cyan", no_wrap=True)
    options.add_column("Value", no_wrap=True)
    options.add_column("Description")
    options.add_row("-o, --output-folder", "PATH", "Folder where PDFs are written. Default: ROOT_FOLDER.")
    options.add_row(
        "-s, --single-folder-grouping-size",
        "COUNT",
        "Treat ROOT_FOLDER as one flat image folder and put COUNT images in each PDF chunk.",
    )
    options.add_row("-w, --workers", "COUNT", f"PDF chunks to convert in parallel. Default: {DEFAULT_WORKERS}.")
    options.add_row("--preview", "-", "Run a simulated conversion dashboard without creating files.")
    options.add_row("--no-color", "-", "Disable terminal colors for plain output or redirected logs.")
    options.add_row("-h, --help", "-", "Show this help screen and exit.")

    examples = Group(
        Text('python MangaChunker.py "C:/Downloads/Goodnight Punpun" 3', style="bold"),
        Text("  Folder mode: build chunks of 3 chapter folders.", style="dim"),
        "",
        Text('python MangaChunker.py "D:/Manga/Berserk" 10 --output-folder "D:/PDF/Berserk" --workers 3', style="bold"),
        Text("  Write output PDFs elsewhere and use 3 parallel workers.", style="dim"),
        "",
        Text('python MangaChunker.py "C:/Scans/OneShot" -s 80', style="bold"),
        Text("  Single-folder mode: build chunks of 80 images.", style="dim"),
        "",
        Text("python MangaChunker.py --preview", style="bold"),
        Text("  Preview the Rich dashboard.", style="dim"),
    )

    body = Group(
        Align.left(Text(APP_NAME, style="bold cyan")),
        Text(APP_TAGLINE, style="dim"),
        "",
        usage,
        "",
        arguments,
        "",
        options,
        "",
        Text("Examples", style="bold"),
        examples,
        "",
        Text("Output files are written inside --output-folder, or ROOT_FOLDER when omitted:", style="dim"),
        Text("<root_name>_<first_folder>-<last_folder>.pdf", style="bold"),
    )
    return Panel(body, title=f"[bold]{APP_NAME}[/bold]", border_style="cyan", padding=(1, 2))


def render_dashboard(
    states: dict[int, ChunkState],
    *,
    workers: int,
    started_at: float,
):
    total = len(states)
    done = sum(1 for state in states.values() if state.status in {"done", "error"})
    elapsed = time.time() - started_at
    active = sum(1 for state in states.values() if state.status in {"running", "writing"})

    title = Text(APP_NAME, style="bold cyan")
    subtitle = Text(APP_TAGLINE, style="dim")

    summary = Table.grid(expand=True)
    summary.add_column(ratio=3)
    summary.add_column(justify="right", ratio=2)
    summary.add_row(
        ProgressBar(total=max(total, 1), completed=done, width=None),
        Text(f"{done}/{total} chunks", style="bold"),
    )
    summary.add_row(
        Text(f"{active}/{workers} workers active", style="cyan"),
        Text(f"elapsed {elapsed:0.1f}s", style="dim"),
    )

    table = Table(
        box=box.SIMPLE_HEAVY,
        expand=True,
        show_edge=False,
        header_style="bold",
        pad_edge=False,
    )
    table.add_column("#", justify="right", no_wrap=True, style="dim")
    table.add_column("Range", min_width=18, overflow="fold")
    table.add_column("Pages", justify="right", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Output", overflow="fold")

    for state in states.values():
        job = state.job
        output = compact_left(str(job.output_pdf))
        page_count = len(job.image_paths)
        page_text = f"{state.pages_done}/{page_count}"
        chunk_range = f"{job.first_folder} -> {job.last_folder}"
        status = Text(state.status, style=STATUS_STYLES.get(state.status, ""))
        table.add_row(
            f"{job.index}/{job.total}",
            compact_left(chunk_range, 34),
            page_text,
            status,
            output,
        )

    body = Group(
        Align.left(title),
        Align.left(subtitle),
        "",
        summary,
        "",
        Text("Chunks", style="bold"),
        table,
    )
    return Panel(body, border_style="cyan", padding=(1, 2))


def dashboard_loop(
    states: dict[int, ChunkState],
    events: Queue,
    stop_event: threading.Event,
    *,
    workers: int,
    console: Console,
) -> None:
    started_at = time.time()
    with console.status("Preparing dashboard...", spinner="dots"):
        time.sleep(0.05)

    with Live(
        render_dashboard(states, workers=workers, started_at=started_at),
        console=console,
        refresh_per_second=10,
        transient=False,
    ) as live:
        while not stop_event.is_set():
            apply_events(states, events)
            live.update(render_dashboard(states, workers=workers, started_at=started_at))
            time.sleep(0.1)

        apply_events(states, events)
        live.update(render_dashboard(states, workers=workers, started_at=started_at))


def apply_events(states: dict[int, ChunkState], events: Queue) -> None:
    while True:
        try:
            event_type, job_index, value = events.get_nowait()
        except Empty:
            break

        state = states[job_index]
        if event_type == "status":
            state.status = value
        elif event_type == "page":
            state.pages_done = value
        elif event_type == "done":
            state.status = "done"
            state.pages_done = len(state.job.image_paths)
        elif event_type == "error":
            state.status = "error"
            state.error = str(value)


def convert_job(job: ChunkJob, events: Queue) -> None:
    pages = []
    events.put(("status", job.index, "running"))

    for page_number, image_path in enumerate(job.image_paths, start=1):
        try:
            pages.append(Image.open(image_path).convert("RGB"))
        except (OSError, UnidentifiedImageError):
            continue
        events.put(("page", job.index, page_number))

    if pages:
        events.put(("status", job.index, "writing"))
        pages[0].save(
            job.output_pdf,
            "PDF",
            resolution=100.0,
            save_all=True,
            append_images=pages[1:],
        )

    events.put(("done", job.index, None))


def preview_job(job: ChunkJob, events: Queue) -> None:
    events.put(("status", job.index, "running"))
    for page_number, _ in enumerate(job.image_paths, start=1):
        time.sleep(0.03)
        events.put(("page", job.index, page_number))
    events.put(("status", job.index, "writing"))
    time.sleep(0.2)
    events.put(("done", job.index, None))


def run_jobs(jobs: list[ChunkJob], *, workers: int, preview: bool, console: Console) -> None:
    if not jobs:
        console.print("[yellow]No supported images found.[/yellow]")
        return

    worker_count = max(1, min(workers, len(jobs)))
    states = {job.index: ChunkState(job=job) for job in jobs}
    events: Queue = Queue()
    stop_event = threading.Event()
    renderer = threading.Thread(
        target=dashboard_loop,
        args=(states, events, stop_event),
        kwargs={"workers": worker_count, "console": console},
        daemon=True,
    )
    runner = preview_job if preview else convert_job

    renderer.start()
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(runner, job, events) for job in jobs]
        pending = set(futures)
        while pending:
            done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for future in done:
                if future.exception() is not None:
                    failed_index = futures.index(future) + 1
                    events.put(("error", failed_index, future.exception()))

    stop_event.set()
    renderer.join()


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def setup_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description=APP_TAGLINE,
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "root_folder",
        nargs="?",
        metavar="ROOT_FOLDER",
        type=Path,
        help="Folder containing the chapter/image subfolders.",
    )
    parser.add_argument(
        "group_size",
        nargs="?",
        metavar="GROUP_SIZE",
        type=positive_int,
        help="Number of direct subfolders to include in each PDF.",
    )
    parser.add_argument(
        "-w",
        "--workers",
        metavar="COUNT",
        type=positive_int,
        default=DEFAULT_WORKERS,
        help="Number of PDF chunks to convert in parallel.",
    )
    parser.add_argument(
        "-o",
        "--output-folder",
        metavar="PATH",
        type=Path,
        help="Folder where PDFs are written. Defaults to ROOT_FOLDER.",
    )
    parser.add_argument(
        "-s",
        "--single-folder-grouping-size",
        metavar="COUNT",
        type=positive_int,
        help="Treat ROOT_FOLDER as a flat image folder and put COUNT images in each PDF chunk.",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Show a simulated conversion dashboard without creating files.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors.",
    )
    return parser


def main() -> None:
    console = Console(no_color=True if "--no-color" in sys.argv else None, highlight=False)
    help_args = [arg for arg in sys.argv[1:] if arg != "--no-color"]
    if not help_args or "-h" in help_args or "--help" in help_args:
        console.print(render_help())
        return

    parser = setup_parser()
    args = parser.parse_args()
    console = Console(no_color=True if args.no_color else None, highlight=False)

    if args.preview:
        run_jobs(build_preview_jobs(), workers=args.workers, preview=True, console=console)
        return

    if args.root_folder is None or args.group_size is None:
        if args.root_folder is None:
            parser.error("ROOT_FOLDER is required unless --preview is used")
        if args.single_folder_grouping_size is None:
            parser.error("GROUP_SIZE is required in folder mode unless --preview is used")

    if args.group_size is not None and args.single_folder_grouping_size is not None:
        parser.error("GROUP_SIZE cannot be used with --single-folder-grouping-size")

    root = args.root_folder.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"{root} is not a valid directory")

    output_folder = (
        args.output_folder.expanduser().resolve()
        if args.output_folder is not None
        else root
    )
    output_folder.mkdir(parents=True, exist_ok=True)

    if args.single_folder_grouping_size is not None:
        jobs = build_single_folder_jobs(root, output_folder, args.single_folder_grouping_size)
    else:
        jobs = build_folder_jobs(root, output_folder, args.group_size)

    run_jobs(jobs, workers=args.workers, preview=False, console=console)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
