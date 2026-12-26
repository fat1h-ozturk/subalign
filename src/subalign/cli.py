import os
import sys
import warnings
import logging
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any
import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeElapsedColumn
from rich.markup import escape

# Suppress HuggingFace Hub unauthenticated warning and general logging noise
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
warnings.filterwarnings("ignore", message=".*unauthenticated requests to the HF Hub.*")
warnings.filterwarnings("ignore", category=UserWarning, module="huggingface_hub.*")
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)

from .subtitle import load_subtitles, save_srt
from .audio import (
    check_ffmpeg,
    extract_audio_wav,
    get_embedded_subtitles,
    extract_embedded_subtitle,
)
from .detector import SpeechDetector
from .matcher import SubtitleMatcher
from .snapper import SubtitleSnapper
from .validator import AlignmentValidator
from .models import SpeechSegment, AlignmentResult, SubtitleItem
from .batch import find_video_subtitle_pairs

app = typer.Typer(
    name="subalign",
    help="AI-powered, high-precision subtitle synchronization tool for movies and TV shows.",
    add_completion=False,
)
console = Console()


def _is_subtitle_file(path: Path) -> bool:
    return path.suffix.lower() in [".srt", ".vtt", ".ass", ".ssa", ".sub"]


def process_single_sync(
    reference: Path,
    target_sub: Path,
    output: Path,
    detector: Optional[SpeechDetector] = None,
    model: str = "base",
    device: str = "auto",
    no_snap: bool = False,
    use_embedded: bool = False,
    threads: int = 4,
    show_details: bool = True,
    progress_prefix: str = "",
    language: Optional[str] = None,
    vad_min_silence: int = 300,
) -> Tuple[bool, Optional[AlignmentResult], Optional[Dict[str, Any]], str]:
    """
    Executes synchronization for a single video/subtitle pair.
    Returns: (success, AlignmentResult, eval_metrics, error_message)
    """
    temp_files = []
    try:
        # 1. Load target subtitle
        try:
            target_items = load_subtitles(target_sub)
        except Exception as e:
            return False, None, None, f"Failed to read target subtitle: {e}"

        if not target_items:
            return False, None, None, "Target subtitle file is empty or invalid."

        if show_details:
            console.print(f"[green]✔[/green] Loaded target subtitle: [bold]{len(target_items)}[/bold] lines.")

        speech_segments = []

        # Scenario A: Reference is a subtitle file (Sub-to-Sub)
        if _is_subtitle_file(reference):
            if show_details:
                console.print("[yellow]ℹ[/yellow] Using reference subtitle (Sub-to-Sub).")
            ref_items = load_subtitles(reference)
            speech_segments = [
                SpeechSegment(start=item.start, end=item.end, text=item.text)
                for item in ref_items
            ]
        else:
            # Scenario B: Video or audio file
            if not check_ffmpeg():
                return False, None, None, "'ffmpeg' was not found on the system."

            # Check for embedded subtitles
            if use_embedded:
                embedded_subs = get_embedded_subtitles(reference)
                if embedded_subs:
                    ref_track = embedded_subs[0]['index']
                    if show_details:
                        console.print(f"[green]✔[/green] Extracting embedded subtitle #{ref_track} as reference...")
                    extracted_sub = reference.parent / f"{reference.stem}_temp_ref.srt"
                    temp_files.append(extracted_sub)
                    extract_embedded_subtitle(reference, ref_track, extracted_sub)
                    ref_items = load_subtitles(extracted_sub)
                    speech_segments = [
                        SpeechSegment(start=item.start, end=item.end, text=item.text)
                        for item in ref_items
                    ]

            # If no embedded subtitle was found or used, continue with ASR
            if not speech_segments:
                # 2. Extract audio: register wav_path in temp_files upfront so the
                # finally block cleans up temporary files even if FFmpeg fails.
                import tempfile as _tmpmod
                _tmp_wav = Path(_tmpmod.gettempdir()) / f"subalign_{reference.stem}.wav"
                temp_files.append(_tmp_wav)
                status_msg = f"{progress_prefix}Extracting 16kHz audio..." if progress_prefix else "Extracting 16kHz audio (FFmpeg)..."
                with console.status(f"[bold green]{status_msg}[/bold green]"):
                    wav_path = extract_audio_wav(reference, output_wav=_tmp_wav)

                # 3. Speech detection (Whisper + Silero VAD)
                if detector is None:
                    compute_device = "cuda" if device == "cuda" else "cpu"
                    detector = SpeechDetector(
                        model_size=model,
                        device=compute_device,
                        cpu_threads=threads,
                    )

                task_desc = f"[cyan]{progress_prefix}Audio & Speech Analysis ({model})...[/cyan]"
                with Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    BarColumn(),
                    TimeElapsedColumn(),
                    console=console,
                ) as progress:
                    task = progress.add_task(task_desc, total=100.0)

                    def update_progress(current_sec: float, total_sec: float):
                        if total_sec > 0:
                            pct = min(100.0, (current_sec / total_sec) * 100.0)
                            progress.update(task, completed=pct)

                    speech_segments = detector.detect_segments(
                        wav_path,
                        language=language,
                        vad_min_silence_ms=vad_min_silence,
                        progress_callback=update_progress,
                    )
                    progress.update(task, completed=100.0)

                if show_details:
                    console.print(f"[green]✔[/green] Detected [bold]{len(speech_segments)}[/bold] speech segments.")

        if not speech_segments:
            return False, None, None, "No speech detected in audio or reference subtitle is empty."

        # 4. Alignment engine (RANSAC & Rhythm Fingerprinting)
        with console.status("[bold green]Running RANSAC and speech rhythm matching...[/bold green]"):
            matcher = SubtitleMatcher()
            result = matcher.align(target_items, speech_segments)

        # 5. Snapping (millisecond-level speech boundary snapping)
        if not no_snap:
            with console.status("[bold green]Snapping to millisecond speech boundaries...[/bold green]"):
                snapper = SubtitleSnapper()
                final_subtitles = snapper.snap(target_items, speech_segments, result.segments)
        else:
            final_subtitles = []
            for sub in target_items:
                seg = result.segments[0]
                for s in result.segments:
                    if s.sub_start <= sub.start <= s.sub_end:
                        seg = s
                        break
                final_subtitles.append(
                    SubtitleItem(
                        index=sub.index,
                        start=seg.apply(sub.start),
                        end=seg.apply(sub.end),
                        text=sub.text,
                    )
                )

        # 6. Validation
        eval_metrics = AlignmentValidator.evaluate(final_subtitles, speech_segments, result)

        # 7. Save
        save_srt(final_subtitles, output)
        return True, result, eval_metrics, ""

    except Exception as e:
        return False, None, None, str(e)
    finally:
        for f in temp_files:
            try:
                if f.exists():
                    f.unlink()
            except Exception:
                pass


@app.command(name="sync")
def sync_command(
    reference: Path = typer.Argument(
        ...,
        help="Video file, audio file, or reference subtitle (.mkv, .mp4, .wav, .srt, etc.)",
        exists=True,
    ),
    target_sub: Path = typer.Argument(
        ...,
        help="Target subtitle file to synchronize (.srt, .vtt)",
        exists=True,
    ),
    output: Optional[Path] = typer.Option(
        None,
        "-o", "--output",
        help="Output subtitle file path. Default: <target>_synced.srt",
    ),
    model: str = typer.Option(
        "base",
        "-m", "--model",
        help="Whisper model size: tiny, base, small, medium (Default: base)",
    ),
    device: str = typer.Option(
        "auto",
        "-d", "--device",
        help="Compute device: cpu, cuda, or auto",
    ),
    no_snap: bool = typer.Option(
        False,
        "--no-snap",
        help="Disable millisecond-level speech start/end boundary snapping.",
    ),
    use_embedded: bool = typer.Option(
        False,
        "--use-embedded",
        help="Use embedded subtitle track as reference instead of audio if available.",
    ),
    threads: int = typer.Option(
        max(1, min(8, os.cpu_count() or 4)),
        "-t", "--threads",
        help="Number of CPU threads.",
    ),
    language: Optional[str] = typer.Option(
        None,
        "--lang",
        help="Source video audio language (e.g. en, tr, de). Auto-detected by Whisper if omitted.",
    ),
    vad_silence: int = typer.Option(
        300,
        "--vad-silence",
        help="VAD: minimum silence duration between speech segments (ms). Lower value = more segments.",
    ),
):
    """
    Synchronizes a single target subtitle with a video, audio, or reference subtitle file.
    """
    console.print(
        Panel.fit(
            "[bold cyan]subalign[/bold cyan] - [bold white]AI-Powered High-Precision Subtitle Synchronization[/bold white]",
            border_style="cyan",
        )
    )

    if output is None:
        output = target_sub.parent / f"{target_sub.stem}_synced.srt"

    success, result, eval_metrics, err = process_single_sync(
        reference=reference,
        target_sub=target_sub,
        output=output,
        model=model,
        device=device,
        no_snap=no_snap,
        use_embedded=use_embedded,
        threads=threads,
        show_details=True,
        language=language,
        vad_min_silence=vad_silence,
    )

    if not success:
        console.print(f"\n[bold red]Error:[/bold red] {escape(str(err))}")
        raise typer.Exit(code=1)

    console.print(f"[bold green]✔ Subtitle saved successfully:[/bold green] [underline]{escape(str(output))}[/underline]\n")

    # Summary table
    table = Table(title="Synchronization Report", show_header=True, header_style="bold magenta")
    table.add_column("Metric", style="dim", width=25)
    table.add_column("Value", style="bold")

    speed_pct = (result.detected_speed - 1.0) * 100.0
    speed_str = f"{result.detected_speed:.5f}x"
    if abs(speed_pct) > 0.01:
        speed_str += f" ({speed_pct:+.2f}% speed/FPS correction)"

    status_color = "green" if eval_metrics["status"] in ["EXCELLENT", "GOOD"] else "yellow"
    if eval_metrics["status"] == "UNCERTAIN":
        status_color = "red"

    table.add_row("Status", f"[{status_color}]{eval_metrics['status']}[/{status_color}]")
    table.add_row("Confidence Score", f"{eval_metrics['confidence_percentage']:.1f}%")
    table.add_row("Audio-Matched Lines", f"{eval_metrics['matched_count']} / {eval_metrics['total_subtitles']} ({eval_metrics['matched_ratio']*100:.1f}%)")
    table.add_row("Speed Multiplier", speed_str)
    table.add_row("Fixed Offset", f"{result.detected_offset:+.3f} seconds")
    table.add_row("Piecewise Cuts", "Yes" if result.is_piecewise else "No (Linear)")

    console.print(table)

    if result.warnings:
        console.print("\n[bold yellow]Warnings:[/bold yellow]")
        for w in result.warnings:
            console.print(f"  [yellow]![/yellow] {w}")


@app.command(name="batch")
def batch_command(
    directory: Path = typer.Argument(
        Path("."),
        help="Directory containing video and subtitle files (Default: current working directory)",
        exists=True,
    ),
    model: str = typer.Option(
        "base",
        "-m", "--model",
        help="Whisper model size: tiny, base, small, medium (Default: base)",
    ),
    device: str = typer.Option(
        "auto",
        "-d", "--device",
        help="Compute device: cpu, cuda, or auto",
    ),
    no_snap: bool = typer.Option(
        False,
        "--no-snap",
        help="Disable millisecond-level speech boundary snapping.",
    ),
    use_embedded: bool = typer.Option(
        False,
        "--use-embedded",
        help="Use embedded subtitle tracks as reference instead of audio if available.",
    ),
    force: bool = typer.Option(
        False,
        "-f", "--force",
        help=r"Reprocess even if a synced .<lang>\[synced].srt file already exists.",
    ),
    recursive: bool = typer.Option(
        False,
        "-r", "--recursive",
        help="Scan subdirectories recursively.",
    ),
    threads: int = typer.Option(
        max(1, min(8, os.cpu_count() or 4)),
        "-t", "--threads",
        help="Number of CPU threads.",
    ),
    sub_lang: str = typer.Option(
        "en",
        "--sub-lang", "--sub",
        help="Subtitle language to synchronize (e.g. en, tr, de, or 'all' for any). Default: en",
    ),
    language: Optional[str] = typer.Option(
        None,
        "--lang",
        help="Source video audio language (e.g. en, tr, de). Auto-detected by Whisper if omitted.",
    ),
    vad_silence: int = typer.Option(
        300,
        "--vad-silence",
        help="VAD: minimum silence duration between speech segments (ms).",
    ),
):
    r"""
    Finds all videos and matching subtitles (.en.srt, .tr.srt, etc.) in a directory
    and synchronizes them in batch, saving outputs in .<lang>\[synced].srt format.
    """
    console.print(
        Panel.fit(
            "[bold cyan]subalign batch[/bold cyan] - [bold white]Batch TV Show / Movie Synchronization[/bold white]",
            border_style="cyan",
        )
    )

    directory = directory.resolve()
    pairs = find_video_subtitle_pairs(directory, sub_lang=sub_lang, recursive=recursive)

    if not pairs:
        console.print(
            f"[bold yellow]Warning:[/bold yellow] No matching video and subtitle files found in "
            f"[underline]{directory}[/underline] (looking for .{sub_lang}.srt / .srt)."
        )
        raise typer.Exit(code=0)

    console.print(f"[green]✔[/green] Found [bold]{len(pairs)}[/bold] video-subtitle pair(s):\n")

    # List discovered pairs
    pair_table = Table(show_header=True, header_style="bold cyan")
    pair_table.add_column("#", width=4)
    pair_table.add_column("Video File")
    pair_table.add_column(f"Source Subtitle (.{sub_lang}.srt)")
    pair_table.add_column(escape(f"Target Output (.{sub_lang}[synced].srt)"))
    pair_table.add_column("Status", width=15)

    to_process: List[Tuple[Path, Path, Path]] = []
    for idx, (vid, sub, out) in enumerate(pairs, start=1):
        if out.exists() and not force:
            status_str = "[dim yellow]Already Exists[/dim yellow]"
        else:
            status_str = "[bold green]Queued[/bold green]"
            to_process.append((vid, sub, out))

        pair_table.add_row(str(idx), escape(vid.name), escape(sub.name), escape(out.name), status_str)

    console.print(pair_table)

    if not to_process:
        console.print(
            f"\n[bold green]All files are already synchronized ({escape(f'.{sub_lang}[synced].srt')} exists).[/bold green] "
            "Use [bold]--force[/bold] to reprocess."
        )
        raise typer.Exit(code=0)

    console.print(f"\n[bold cyan]Processing {len(to_process)} file(s)...[/bold cyan]\n")

    # Load model once before the loop
    compute_device = "cuda" if device == "cuda" else "cpu"
    detector = SpeechDetector(
        model_size=model,
        device=compute_device,
        cpu_threads=threads,
    )

    results_summary = []

    for idx, (vid, sub, out) in enumerate(to_process, start=1):
        console.rule(f"[bold magenta]File {idx}/{len(to_process)}: {escape(vid.name)}[/bold magenta]")

        prefix = f"[{idx}/{len(to_process)}] "
        success, res, metrics, err = process_single_sync(
            reference=vid,
            target_sub=sub,
            output=out,
            detector=detector,
            model=model,
            device=device,
            no_snap=no_snap,
            use_embedded=use_embedded,
            threads=threads,
            show_details=False,
            progress_prefix=prefix,
            language=language,
            vad_min_silence=vad_silence,
        )

        if success:
            console.print(
                f"[bold green]✔ Done:[/bold green] {escape(out.name)} "
                f"[cyan](Confidence: {metrics['confidence_percentage']:.1f}% | Status: {metrics['status']})[/cyan]\n"
            )
            results_summary.append({
                "file": vid.name,
                "status": metrics["status"],
                "confidence": f"{metrics['confidence_percentage']:.1f}%",
                "offset": f"{res.detected_offset:+.2f}s",
                "output": out.name,
            })
        else:
            console.print(f"[bold red]✘ Error:[/bold red] {escape(str(err))}\n")
            results_summary.append({
                "file": vid.name,
                "status": "ERROR",
                "confidence": "-",
                "offset": "-",
                "output": escape(str(err)),
            })

    # Batch summary report
    summary_table = Table(title="Batch Synchronization Report", show_header=True, header_style="bold green")
    summary_table.add_column("Video")
    summary_table.add_column("Status")
    summary_table.add_column("Confidence")
    summary_table.add_column("Offset")
    summary_table.add_column("Output File")

    for r in results_summary:
        st = r["status"]
        color = "green" if st in ["EXCELLENT", "GOOD"] else "yellow" if st == "ACCEPTABLE" else "red"
        summary_table.add_row(
            escape(r["file"]),
            f"[{color}]{st}[/{color}]",
            r["confidence"],
            r["offset"],
            escape(r["output"]),
        )

    console.print(summary_table)


@app.command(name="info")
def info_command(
    media_path: Path = typer.Argument(
        ...,
        help="Media file to inspect (.mkv, .mp4, .avi, etc.)",
        exists=True,
    )
):
    """Lists audio and embedded subtitle streams in a media file."""
    if not check_ffmpeg():
        console.print("[bold red]Error:[/bold red] 'ffmpeg' and 'ffprobe' were not found on the system.")
        raise typer.Exit(code=1)

    subs = get_embedded_subtitles(media_path)
    console.print(f"\nAnalysis for [bold cyan]{media_path.name}[/bold cyan]:")
    if not subs:
        console.print("[yellow]No embedded subtitle streams found.[/yellow]")
    else:
        console.print(f"[green]Found embedded subtitle stream(s) ({len(subs)}):[/green]")
        for s in subs:
            def_badge = " [bold green](default)[/bold green]" if s['default'] else ""
            console.print(f"  • Stream #{s['index']}: Language: [bold]{s['language']}[/bold] | Format: {s['codec']}{def_badge}")


def main():
    import sys
    # Ergonomic shortcut: if user runs `subalign .` or `subalign <dir>`,
    # automatically route to the `batch` command.
    if len(sys.argv) > 1:
        first_arg = sys.argv[1]
        if first_arg == "." or (
            not first_arg.startswith("-")
            and first_arg not in ["sync", "batch", "info"]
            and Path(first_arg).is_dir()
        ):
            sys.argv.insert(1, "batch")
    app()


if __name__ == "__main__":
    main()
