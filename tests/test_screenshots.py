"""Tests of the screenshot bot: blueprint/screenshots.py, which decides when the bot
renders, compares the pictures that scripts/screenshots.sh rendered by their pixels
and turns those that look different into commits of the release app."""

from __future__ import annotations

import base64
import io
import itertools
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageSequence
from shared import load_yaml

from blueprint.cli import main
from blueprint.screenshots import (
    ARROW,
    AVERAGE,
    COMPARED_FILES,
    JOB_MINUTES,
    LARGEST,
    MOST_MARKS,
    MOST_MINUTES,
    MOST_REGIONS,
    RED,
    REPORT,
    SHOWN,
    STRIP,
    TOLERANCE,
    Correction,
    Kept,
    Measured,
    Most,
    Page,
    Picture,
    Settings,
    below_sight,
    changed_share,
    collect,
    commit_request,
    compared,
    comparison,
    comparison_path,
    corrected_pages,
    corrections,
    diff_path,
    difference,
    differences,
    drawing,
    drawn_differences,
    due,
    fit_page,
    fits_beside,
    fitted_size,
    frames,
    is_picture,
    joined_box,
    keep,
    kept,
    listing,
    looks_like_its_kind,
    marks,
    most_changed,
    overtaken,
    pages_of_folder,
    parts,
    pathspec,
    patterns,
    picture_size,
    plan,
    regions,
    report,
    repository_of,
    resized,
    same_pixels,
    settings,
    shown_picture,
    shown_share,
    side_by_side,
    span,
    summary,
    touching,
    written,
)
from blueprint.screenshots import (
    changes as measured_changes,
)

GIT = shutil.which("git")
ROOT = Path(__file__).resolve().parents[1]
RUN = "https://github.com/o/r/actions/runs/1"
SHA = "a" * 40
EN_DIFFERENCE = "diff/docs/images/en/a.png"
EN_COMPARISON = "comparison/docs/images/en/a.png"


def png(
    size: tuple[int, int] = (4, 1),
    color: tuple[int, int, int, int] = (82, 108, 254, 255),
    changed: int = 0,
    level: int = 6,
) -> bytes:
    """A PNG of one color, whose first pixels, as many as changed, are white."""
    image = Image.new("RGBA", size, color)
    for x in range(changed):
        image.putpixel((x, 0), (255, 255, 255, 255))
    out = io.BytesIO()
    image.save(out, "PNG", compress_level=level)
    return out.getvalue()


def gif(colors: list[tuple[int, int, int]], durations: list[int]) -> bytes:
    """An animated GIF with a frame of each color, shown for its duration."""
    pictures = [Image.new("RGB", (2, 2), color) for color in colors]
    out = io.BytesIO()
    pictures[0].save(
        out,
        "GIF",
        save_all=True,
        append_images=pictures[1:],
        duration=durations,
        loop=0,
        optimize=False,
        disposal=1,
    )
    return out.getvalue()


def apng(colors: list[tuple[int, int, int]]) -> bytes:
    """An animated PNG with a frame of each color, one that repeats the frame before
    it as well, as a recorder writes it; Pillow leaves such a frame out since 13.1."""
    numbers = itertools.count()
    chunks = [
        (b"IHDR", struct.pack(">2I5B", 2, 2, 8, 2, 0, 0, 0)),
        (b"acTL", struct.pack(">2I", len(colors), 0)),
    ]
    for index, color in enumerate(colors):
        place = struct.pack(">5I2H2B", next(numbers), 2, 2, 0, 0, 1, 10, 0, 0)
        pixels = zlib.compress((b"\0" + bytes(color) * 2) * 2)
        chunks.append((b"fcTL", place))
        # The first frame is the picture of a reader that knows no animation.
        chunks.append(
            (b"fdAT", struct.pack(">I", next(numbers)) + pixels)
            if index
            else (b"IDAT", pixels)
        )
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
        for kind, data in [*chunks, (b"IEND", b"")]
    )


def near(color: Any, other: tuple[int, int, int]) -> bool:
    """Whether two colors are the same but for the last step of a channel, which the
    rounding of Pillow decides when it blends two pictures: 13.1 changed it."""
    return all(abs(a - b) <= 1 for a, b in zip(color, other, strict=True))


def git_in(root: Path, *arguments: str) -> str:
    assert GIT
    return subprocess.run(
        [GIT, "-c", "user.name=T", "-c", "user.email=t@example.com", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout.strip()


def repository(root: Path, files: dict[str, bytes]) -> Path:
    """A git repository whose one commit has these files."""
    root.mkdir(parents=True, exist_ok=True)
    git_in(root, "init", "--quiet", str(root))
    git_in(root, "config", "core.autocrlf", "false")
    write(root, files)
    git_in(root, "add", "--all")
    git_in(root, "commit", "--quiet", "--allow-empty", "-m", "First")
    return root


def write(root: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)


def commit(root: Path, files: dict[str, bytes], message: str = "Change") -> str:
    write(root, files)
    git_in(root, "add", "--all")
    git_in(root, "commit", "--quiet", "--allow-empty", "-m", message)
    return git_in(root, "rev-parse", "HEAD")


# Which files the bot takes


@pytest.mark.parametrize(
    ("path", "taken"),
    [
        ("docs/images/home.png", True),
        ("docs/images/home.dark.PNG", True),
        ("screenshots/01-search.jpg", True),
        ("img/photo.jpeg", True),
        ("docs/images/copier-copy.gif", True),
        ("docs/images/hero.webp", True),
        # The video that the website plays in place of a GIF.
        ("docs/images/copier-copy.mp4", True),
        (".github/social-preview.png", True),
        ("docs/images/diagrams/steps.svg", False),
        ("docs/index.md", False),
        ("README.md", False),
        (".git/objects/pack.png", False),
        (".github/workflows/shot.png", False),
        ("docs/../../outside.png", False),
        ("docs/with space.png", False),
        ("-rf.png", False),
        ("docs//home.png", False),
    ],
)
def test_the_bot_takes_only_pictures_by_plain_paths(path: str, taken: bool) -> None:
    assert is_picture(path) is taken


def test_a_picture_starts_as_its_kind_does() -> None:
    assert looks_like_its_kind("a.png", png())
    assert looks_like_its_kind("a.gif", gif([(0, 0, 0)], [100]))
    assert looks_like_its_kind("a.JPG", b"\xff\xd8\xff\xe0rest")
    assert looks_like_its_kind("a.webp", b"RIFF\0\0\0\0WEBPVP8 ")
    assert not looks_like_its_kind("a.webp", b"RIFF\0\0\0\0WAVEfmt ")
    assert looks_like_its_kind("a.mp4", b"\0\0\0\x20ftypisom\0\0\x02\0")
    assert not looks_like_its_kind("a.mp4", b"\0\0\0\x20moov")
    assert not looks_like_its_kind("a.mp4", png())
    assert not looks_like_its_kind("a.png", b"<svg>")
    assert not looks_like_its_kind("a.gif", png())


# When the bot renders


def test_the_list_names_the_files_whose_change_can_change_the_pictures(
    tmp_path: Path,
) -> None:
    # The script, the list and the settings, whose shards, files and hosts a render
    # tries out, count on their own.
    assert patterns(tmp_path) == [
        "scripts/screenshots.sh",
        ".github/screenshots-paths.txt",
        ".github/screenshots.toml",
    ]
    listed = tmp_path / ".github/screenshots-paths.txt"
    listed.parent.mkdir()
    listed.write_text(
        "# The pages of the website\n\ndocs/**\n  !docs/changelog.md  \n",
        encoding="utf-8",
    )
    assert patterns(tmp_path) == [
        "scripts/screenshots.sh",
        ".github/screenshots-paths.txt",
        ".github/screenshots.toml",
        "docs/**",
        "!docs/changelog.md",
    ]
    assert patterns(
        tmp_path, Path("other.txt"), Path("draw.sh"), Path("other.toml")
    ) == ["draw.sh", "other.txt", "other.toml"]


def test_a_change_of_the_settings_renders_anew(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository", {"scripts/screenshots.sh": b"#!/usr/bin/env bash\n"}
    )
    first = git_in(root, "rev-parse", "HEAD")
    commit(root, {".github/screenshots.toml": b'hosts = ["ghcr.io:443"]\n'})
    ready, reason = due(root, first)
    assert ready
    assert "`.github/screenshots.toml`" in reason


def test_a_pattern_is_a_pathspec_of_git() -> None:
    assert pathspec("src/**/*.ts") == ":(glob)src/**/*.ts"
    assert pathspec("!docs/changelog.md") == ":(glob,exclude)docs/changelog.md"


def test_the_bot_is_off_without_the_script(tmp_path: Path) -> None:
    ready, reason = due(repository(tmp_path, {"README.md": b"# Demo\n"}))
    assert not ready
    assert "no `scripts/screenshots.sh`" in reason
    assert "adding the script turns it on" in reason


def test_the_bot_renders_after_a_change_of_a_listed_file(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            "scripts/screenshots.sh": b"#!/usr/bin/env bash\n",
            ".github/screenshots-paths.txt": b"src/**\n!src/notes.md\n",
            "src/app.ts": b"one\n",
        },
    )
    first = git_in(root, "rev-parse", "HEAD")
    # A release, the weekly run and a start by hand render without a change.
    assert due(root) == (
        True,
        "The bot renders the pictures with `scripts/screenshots.sh`.",
    )

    commit(root, {"README.md": b"# Demo\n", "src/notes.md": b"left out\n"})
    ready, reason = due(root, first)
    assert not ready
    assert "touches no file of the list `.github/screenshots-paths.txt`" in reason

    second = git_in(root, "rev-parse", "HEAD")
    commit(root, {"src/app.ts": b"two\n"})
    assert due(root, second) == (
        True,
        "The change touches `src/app.ts`, so the bot renders the pictures.",
    )
    # The script itself and the list count too.
    third = git_in(root, "rev-parse", "HEAD")
    commit(root, {"scripts/screenshots.sh": b"#!/usr/bin/env bash\necho\n"})
    assert due(root, third)[0]


def test_the_reason_names_five_files_at_most(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {"scripts/screenshots.sh": b"", ".github/screenshots-paths.txt": b"src/\n"},
    )
    first = git_in(root, "rev-parse", "HEAD")
    commit(root, {f"src/{number}.ts": b"x\n" for number in range(7)})
    ready, reason = due(root, first)
    assert ready
    assert reason.endswith("and 2 more, so the bot renders the pictures.")
    assert reason.count("`") == 10


def test_the_reason_names_a_file_with_spaces_and_letters_of_its_own(
    tmp_path: Path,
) -> None:
    root = repository(
        tmp_path,
        {"scripts/screenshots.sh": b"", ".github/screenshots-paths.txt": b"src/\n"},
    )
    first = git_in(root, "rev-parse", "HEAD")
    commit(root, {"src/\u00fcber uns.ts": b"x\n"})
    assert due(root, first) == (
        True,
        "The change touches `src/\u00fcber uns.ts`, so the bot renders the pictures.",
    )


def test_another_script_and_list_decide_for_themselves(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            "scripts/docs-pictures.sh": b"",
            ".github/docs-pictures/paths.txt": b"copier.yml\ntemplate/**\n",
        },
    )
    first = git_in(root, "rev-parse", "HEAD")
    release = commit(root, {"template/README.md.jinja": b"# {= name =}\n"})
    script, paths = (
        Path("scripts/docs-pictures.sh"),
        Path(".github/docs-pictures/paths.txt"),
    )
    assert not due(root, first, release, paths=paths)[0]
    assert due(root, first, release, paths=paths, script=script)[0]
    later = commit(root, {"docs/guide.md": b"# Guide\n"})
    assert not due(root, release, later, paths=paths, script=script)[0]


# How the bot compares


def test_a_frame_that_repeats_the_one_before_counts_once() -> None:
    blue, white = (82, 108, 254), (255, 255, 255)
    # A recording that waited a moment longer, or whose encoder merged the frames.
    assert frames(gif([blue, blue, white], [100, 100, 100])) == frames(
        gif([blue, white], [700, 40])
    )
    assert len(frames(gif([blue, white, blue], [100, 100, 100]))) == 3
    repeated = apng([blue, blue, white])
    with Image.open(io.BytesIO(repeated)) as image:
        assert sum(1 for _ in ImageSequence.Iterator(image)) == 3
    assert frames(repeated) == frames(gif([blue, white], [100, 100]))
    assert frames(gif([blue, white], [100, 100])) != frames(
        gif([white, blue], [100, 100])
    )


def test_a_transparent_pixel_has_no_color() -> None:
    assert frames(png(color=(1, 2, 3, 0))) == frames(png(color=(200, 100, 50, 0)))
    assert frames(png(color=(1, 2, 3, 128))) != frames(png(color=(200, 100, 50, 128)))


def test_the_same_pixels_in_another_file_look_the_same() -> None:
    assert png(level=0) != png(level=9)
    assert same_pixels(png(level=0), png(level=9))
    assert same_pixels(png(), png())
    assert not same_pixels(png(), png(changed=1))
    assert not same_pixels(png(), png(size=(4, 2)))
    # A file that Pillow can't read differs from every other.
    assert not same_pixels(b"\x89PNG\r\n\x1a\nbroken", png())
    assert same_pixels(b"same bytes", b"same bytes")


def test_the_share_of_the_changed_pixels() -> None:
    assert changed_share(png(), png(level=0)) == 0
    assert changed_share(png(), png(changed=1)) == 0.25
    assert changed_share(png(), png(changed=4)) == 1
    assert changed_share(png(), png(size=(2, 2))) is None
    blue, white = (82, 108, 254), (255, 255, 255)
    two = gif([blue, white], [100, 100])
    assert changed_share(two, gif([blue], [100])) is None
    # The second of two frames changed in all its pixels: half of all.
    assert changed_share(two, gif([blue, (0, 0, 0)], [100, 100])) == 0.5


@pytest.mark.parametrize(
    ("share", "shown"),
    [
        (None, "another size or frames"),
        (1.0, "100 %"),
        (0.00001, "< 0.01 %"),
        (0.0, "< 0.01 %"),
        (0.25, "25.00 %"),
        (0.0001, "0.01 %"),
    ],
)
def test_the_share_as_the_pull_request_shows_it(
    share: float | None, shown: str
) -> None:
    assert shown_share(share) == shown


# The pictures of the differences

BLUE = (82, 108, 254, 255)
# The blue of the pictures above in a difference: in its own color, behind a veil of
# its own average color, which is this blue again.
VEILED_BLUE = BLUE[:3]


def picture(
    size: tuple[int, int],
    changed: tuple[tuple[int, int], ...] = (),
    kind: str = "PNG",
    color: tuple[int, int, int, int] = BLUE,
) -> bytes:
    """A picture of one color, of the kind that Pillow saves, whose changed pixels
    are white. A WebP is lossless, so that its pixels stay."""
    image = Image.new("RGBA", size, color)
    for spot in changed:
        image.putpixel(spot, (255, 255, 255, 255))
    out = io.BytesIO()
    image.save(out, kind, lossless=kind == "WEBP")
    return out.getvalue()


def animation(changed: list[int]) -> bytes:
    """An animated GIF of 20 x 10 pixels with a frame of its own gray for each
    number, whose first pixels of the top row, as many as the number, are white."""
    shown = []
    for index, count in enumerate(changed):
        image = Image.new("RGB", (20, 10), (40 * index,) * 3)
        for x in range(count):
            image.putpixel((x, 0), (255, 255, 255))
        shown.append(image)
    out = io.BytesIO()
    shown[0].save(
        out,
        "GIF",
        save_all=True,
        append_images=shown[1:],
        duration=100,
        loop=0,
        optimize=False,
        disposal=1,
    )
    return out.getvalue()


def compared_picture(
    path: str,
    share: float,
    before: tuple[int, int] | None = None,
    frame: int = 1,
    frames: int = 1,
    pixels: int = 1,
    box: tuple[int, int, int, int] = (0, 0, 1, 1),
    all_over: bool = False,
) -> Picture:
    """A changed picture as keep names it with the picture of its difference and its
    comparison, of the frame numbered frame of frames, with pixels changed pixels,
    by default the first of the top row, inside box, and all over the picture or
    not. A picture of four pixels with one changed changed all over: its frame would
    cover all of it."""
    return Picture(
        path,
        "changed",
        share,
        before,
        diff=diff_path(path),
        comparison=comparison_path(path),
        frame=frame,
        frames=frames,
        pixels=pixels,
        box=box,
        seen=True,
        all_over=all_over,
    )


def looked_at(data: bytes | None) -> Image.Image:
    """A picture of a difference as RGB, to look at its pixels."""
    assert data is not None
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "PNG"
        return image.convert("RGB")


def red_of(image: Image.Image) -> set[tuple[int, int]]:
    """The pixels of a picture in the red of the changes."""
    return {
        (x, y)
        for x in range(image.width)
        for y in range(image.height)
        if image.getpixel((x, y)) == RED
    }


def outline(left: int, top: int, right: int, bottom: int) -> set[tuple[int, int]]:
    """The pixels of a frame one pixel wide from one corner to the other, both in."""
    return {
        (x, y)
        for x in range(left, right + 1)
        for y in range(top, bottom + 1)
        if x in (left, right) or y in (top, bottom)
    }


@pytest.mark.parametrize(
    ("path", "drawn"),
    [
        ("docs/images/a.png", "diff/docs/images/a.png"),
        ("docs/images/b.webp", "diff/docs/images/b.webp.png"),
        ("docs/images/c.gif", "diff/docs/images/c.gif.png"),
        ("docs/images/d.jpg", "diff/docs/images/d.jpg.png"),
        ("docs/images/e.dark.PNG", "diff/docs/images/e.dark.PNG"),
        (".github/social-preview.png", "diff/.github/social-preview.png"),
    ],
)
def test_the_difference_of_a_picture_is_a_png_under_diff(path: str, drawn: str) -> None:
    assert diff_path(path) == drawn


@pytest.mark.parametrize("kind", ["PNG", "WEBP", "GIF"])
def test_a_difference_shows_each_changed_pixel_in_red_in_a_frame(kind: str) -> None:
    before = picture((200, 100), kind=kind)
    after = picture((200, 100), ((100, 50), (101, 50)), kind=kind)
    drawn = looked_at(difference(before, after))

    assert drawn.size == (200, 100)
    # A picture 200 pixels long gets a frame one pixel wide, two pixels away from
    # its changes.
    assert red_of(drawn) == {(100, 50), (101, 50)} | outline(97, 47, 104, 53)
    assert drawn.getpixel((0, 0)) == VEILED_BLUE
    assert drawn.getpixel((99, 50)) == VEILED_BLUE


def test_a_transparent_pixel_is_white_in_a_difference() -> None:
    clear = (0, 0, 0, 0)
    drawn = looked_at(
        difference(
            picture((200, 100), color=clear),
            picture((200, 100), ((5, 5),), color=clear),
        )
    )
    assert drawn.getpixel((5, 5)) == RED
    assert drawn.getpixel((150, 80)) == (255, 255, 255)


def test_the_difference_of_an_animation_is_that_of_its_frame_with_the_most_changes() -> (
    None
):
    drawn = looked_at(difference(animation([0, 0, 0, 0]), animation([0, 1, 3, 2])))

    assert drawn.size == (20, 10)
    # The third frame, whose gray is 80, changed in three pixels, more than the
    # others; its frame lies in part outside the picture.
    assert red_of(drawn) == {(0, 0), (1, 0), (2, 0)} | {
        spot for spot in outline(-2, -2, 4, 2) if spot[0] >= 0 and spot[1] >= 0
    }
    assert near(drawn.getpixel((10, 5)), (80, 80, 80))


def test_a_difference_needs_the_same_size_and_frames_and_a_change() -> None:
    blue, white = (82, 108, 254), (255, 255, 255)
    assert difference(png(), png(level=0)) is None
    assert difference(png(), png(size=(2, 2))) is None
    assert difference(gif([blue, white], [100, 100]), gif([blue], [100])) is None


def reddest(image: Image.Image) -> int:
    """How far the reddest pixel of a picture is from gray, as red less green."""
    from PIL import ImageChops

    red, green, _ = image.split()
    counts = ImageChops.subtract(red, green).histogram()
    return max(value for value, count in enumerate(counts) if count)


@pytest.mark.parametrize("size", [(3000, 1500), (1200, 2400)])
def test_a_change_of_a_single_pixel_shows_on_a_phone(size: tuple[int, int]) -> None:
    middle = (size[0] // 2, size[1] // 2)
    drawn = looked_at(difference(picture(size), picture(size, (middle,))))
    # As a phone or Telegram shows the picture: SHOWN pixels at its longer side.
    small = tuple(length * SHOWN // max(size) for length in size)
    ways = (Image.Resampling.LANCZOS, Image.Resampling.BICUBIC, Image.Resampling.BOX)
    for way in ways:
        assert reddest(drawn.resize(small, way)) > 150
    # The one red pixel alone fades into the gray.
    alone = Image.new("RGB", size, VEILED_BLUE)
    alone.putpixel(middle, RED)
    assert reddest(alone.resize(small, Image.Resampling.LANCZOS)) < 60


def test_changes_near_each_other_share_a_frame() -> None:
    mask = Image.new("L", (100, 100))
    for spot in ((10, 10), (12, 14), (21, 21), (90, 90), (50, 95)):
        mask.putpixel(spot, 255)
    # In squares of 10 pixels: the first three touch, the third at a corner.
    assert regions(mask, 10) == [
        (10, 10, 22, 22),
        (50, 95, 51, 96),
        (90, 90, 91, 91),
    ]
    assert regions(Image.new("L", (100, 100)), 10) == []


@pytest.mark.parametrize(
    ("page", "writing", "veiled"),
    [
        # A dark page stays dark, and its light text stays light.
        ((28, 28, 28), (230, 230, 230), ((28, 28, 28), (190, 190, 190))),
        # A light page stays light, and its dark text stays dark.
        ((250, 250, 250), (20, 20, 20), ((249, 249, 249), (65, 65, 65))),
    ],
)
def test_a_difference_keeps_the_picture_recognizable(
    page: tuple[int, int, int],
    writing: tuple[int, int, int],
    veiled: tuple[tuple[int, int, int], tuple[int, int, int]],
) -> None:
    # homedarts-for-autodarts#716: a dark page in a pale gray left nothing to
    # recognize, and a veil of white still made it a medium gray. The veil of the
    # picture's own average color keeps its background and the contrast of its text.
    before = Image.new("RGBA", (200, 100), (*page, 255))
    for x in range(20, 60):
        for y in range(15, 25):
            before.putpixel((x, y), (*writing, 255))
    after = before.copy()
    after.putpixel((100, 50), (*writing, 255))
    drawn = looked_at(difference(saved(before), saved(after)))

    background, text = drawn.getpixel((150, 90)), drawn.getpixel((30, 20))
    assert near(background, veiled[0])
    assert near(text, veiled[1])
    assert max(abs(a - b) for a, b in zip(veiled[0], page, strict=True)) <= 6
    assert drawn.getpixel((100, 50)) == RED


# The comparisons

STEPS = [(37, 99, 235), (22, 163, 74), (245, 158, 11), (147, 51, 234), (15, 23, 42)]


def saved(image: Image.Image) -> bytes:
    """A picture as a PNG."""
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def steps(changed: dict[int, tuple[int, int, int, int]]) -> bytes:
    """A lossless animated WebP of 300 x 400 pixels with a step of its own color in
    each frame, as the animations of a quick start show them, and a white box where
    changed names one for the number of a frame, from 1."""
    shown = []
    for number, color in enumerate(STEPS, 1):
        image = Image.new("RGB", (300, 400), color)
        if number in changed:
            left, top, right, bottom = changed[number]
            image.paste((255, 255, 255), (left, top, right, bottom))
        shown.append(image)
    out = io.BytesIO()
    shown[0].save(
        out,
        "WEBP",
        save_all=True,
        append_images=shown[1:],
        duration=500,
        lossless=True,
    )
    return out.getvalue()


def test_the_comparison_of_an_animation_is_of_its_frame_with_the_most_changes() -> None:
    # homedarts-for-autodarts#716: the difference showed step 4, the pictures before
    # and after beside it step 1. The comparison shows step 4 on both sides, a small
    # change in a later frame, and says which frame it is.
    before = steps({})
    after = steps({2: (10, 10, 11, 11), 4: (150, 300, 156, 304)})
    compared_of = comparison(before, after)
    assert compared_of is not None
    assert (compared_of.frame, compared_of.frames) == (4, 5)
    drawn = looked_at(compared_of.picture)

    # Cut to the change, with room around it and at least 144 pixels of each side, a
    # square, which a phone shows larger one above the other: before above, a strip
    # with an arrow, after below.
    assert drawn.size == (144, 297)
    top, bottom = drawn.crop((0, 0, 144, 144)), drawn.crop((0, 153, 144, 297))
    # The real pictures, in their own colors, of the same frame on both sides.
    assert top.getpixel((0, 0)) == STEPS[3]
    assert bottom.getpixel((0, 0)) == STEPS[3]
    assert top.getpixel((69, 71)) == STEPS[3]
    assert bottom.getpixel((69, 71)) == (255, 255, 255)
    # The same red frame around the change on both sides, and only there.
    assert red_of(top) == red_of(bottom)
    assert (65, 72) in red_of(top)
    assert not red_of(top) & {(x, y) for x in range(69, 75) for y in range(70, 74)}
    assert drawn.getpixel((10, 148)) == STRIP
    assert drawn.getpixel((72, 148)) == ARROW
    # The difference shows the same frame.
    assert looked_at(difference(before, after)).getpixel((0, 0)) == STEPS[3]


def gradient(size: tuple[int, int], changed: tuple[tuple[int, int], ...] = ()) -> bytes:
    """A PNG whose pixels tell where they are, and whose changed pixels are white."""
    width, height = size
    image = Image.frombytes(
        "RGB",
        size,
        bytes(
            value
            for y in range(height)
            for x in range(width)
            for value in (x % 256, y % 256, 128)
        ),
    )
    for spot in changed:
        image.putpixel(spot, (255, 255, 255))
    return saved(image)


def test_the_comparison_of_a_few_pixels_in_a_large_picture_is_cut_to_them() -> None:
    size = (1500, 1000)
    spots = ((1450, 50), (1451, 50), (1452, 51))
    compared_of = comparison(gradient(size), gradient(size, spots))
    assert compared_of is not None
    assert (compared_of.frame, compared_of.frames) == (1, 1)
    drawn = looked_at(compared_of.picture)

    # In pixels of the picture: 90 of room, and at least 540 of each side, moved
    # inside the picture at its corner, at their size, so that a text stays readable.
    assert drawn.size == (540, 540 + 540 + 31)
    top, bottom = drawn.crop((0, 0, 540, 540)), drawn.crop((0, 571, 540, 1111))
    assert top.getpixel((0, 0)) == (960 % 256, 0, 128)
    assert bottom.getpixel((539, 539)) == (1499 % 256, 539 % 256, 128)
    assert bottom.getpixel((1450 - 960, 50)) == (255, 255, 255)
    assert top.getpixel((1450 - 960, 50)) == (1450 % 256, 50, 128)
    assert red_of(top) == red_of(bottom) != set()


@pytest.mark.parametrize(
    ("box", "size"),
    [
        # A wide place, such as a line of text: one above the other.
        ((100, 500, 900, 510), (920, 360 + 360 + 26)),
        # A tall place, such as a column: side by side.
        ((500, 100, 510, 900), (360 + 360 + 26, 920)),
    ],
)
def test_a_wide_place_stands_above_the_other_and_a_tall_one_beside(
    box: tuple[int, int, int, int], size: tuple[int, int]
) -> None:
    before = Image.new("RGB", (1000, 1000), (240, 240, 240))
    after = before.copy()
    after.paste((0, 0, 0), box)
    compared_of = comparison(saved(before), saved(after))
    assert compared_of is not None
    assert looked_at(compared_of.picture).size == size


def test_a_phone_shows_a_tall_place_larger_beside_and_a_square_one_above() -> None:
    assert fits_beside(100, 400)
    assert not fits_beside(100, 100)
    assert not fits_beside(400, 100)


@pytest.mark.parametrize(
    ("low", "high", "length", "cut"),
    [
        # Room around the changes, at least the least part.
        (50, 60, 200, (5, 105)),
        (40, 180, 200, (30, 190)),
        # Moved inside the picture at its ends.
        (0, 2, 200, (0, 100)),
        (198, 200, 200, (100, 200)),
        # Never longer than the picture.
        (10, 20, 50, (0, 50)),
    ],
)
def test_a_comparison_shows_a_part_of_each_side_around_the_changes(
    low: int, high: int, length: int, cut: tuple[int, int]
) -> None:
    assert span(low, high, length, 10, 100) == cut


def test_a_comparison_needs_the_same_size_and_frames_and_a_change() -> None:
    blue, white = (82, 108, 254), (255, 255, 255)
    assert comparison(png(), png(level=0)) is None
    assert comparison(png(), png(size=(2, 2))) is None
    assert comparison(gif([blue, white], [100, 100]), gif([blue], [100])) is None


# The threshold of sight

SIGHT = Path(__file__).parent / "data" / "sight"


def real_pair(name: str) -> tuple[bytes, bytes]:
    """A real pair of tests/data/sight: a part of a picture of the visual check of
    paperless-sync#511, as committed and as rendered with the new images of Nextcloud
    of that pull request."""
    return (
        (SIGHT / f"{name}-before.png").read_bytes(),
        (SIGHT / f"{name}-after.png").read_bytes(),
    )


def measured_of(before: bytes, after: bytes) -> Measured:
    pairs = compared(before, after)
    assert pairs is not None
    return measured_changes(pairs)


def test_the_shades_of_a_palette_and_the_edges_of_letters_are_no_change() -> None:
    # paperless-sync#511: in frame 6 of archive-dark.gif, which the pager sent with
    # 0.65 % of its pixels changed, the GIF took other colors of its palette for the
    # same page, by up to 13 of 255, and other shades at the edges of letters, by up to
    # 38: in this part, 706 pixels differ and nobody sees a change.
    before, after = real_pair("palette")
    pairs = compared(before, after)
    assert pairs is not None
    strongest_change = max(
        value for value, count in enumerate(differences(*pairs[0]).histogram()) if count
    )
    # So a threshold on the colors alone would still count the edges of letters.
    assert strongest_change > TOLERANCE
    found = measured_of(before, after)
    assert (found.differing, found.pixels, found.share, found.most) == (706, 0, 0, None)
    assert found.spread == (0, 0, 320, 160)
    assert difference(before, after) is None
    assert comparison(before, after) is None


def test_a_new_icon_is_a_change_with_a_frame_around_it_alone() -> None:
    # The same pull request brought a new icon of the button that shows and hides
    # the navigation of Nextcloud in every picture: a real change. 210 pixels differ
    # in 18 by 14, and 140 of them in 17 by 14 lie above the threshold of sight.
    before, after = real_pair("icon")
    most = most_changed(before, after)
    assert most is not None
    assert most.mask.getbbox() == (45, 28, 62, 42)
    assert marks(most) == [(45, 28, 62, 42)]
    drawn = looked_at(difference(before, after))
    # A picture 160 pixels long: a frame one pixel wide, two pixels away from the
    # icon, around the icon alone.
    frame = outline(43, 26, 63, 43)
    assert frame <= red_of(drawn)
    assert all(43 <= x <= 63 and 26 <= y <= 43 for x, y in red_of(drawn))


def test_a_toolbar_laid_out_anew_is_a_change() -> None:
    # The new viewer of PDF files of the same images moved the buttons of its toolbar.
    before, after = real_pair("toolbar")
    found = measured_of(before, after)
    assert found.pixels > 1000
    assert found.most is not None
    assert found.most.mask.getbbox() == (7, 12, 752, 40)


def page_of(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


def written_line(words: str, offset: int = 0) -> bytes:
    """A line of dark text on white, drawn four times as large and scaled down, so
    that its letters have soft edges, offset quarters of a pixel to the right."""
    from PIL import ImageDraw, ImageFont

    large = Image.new("RGB", (800, 120), (255, 255, 255))
    ImageDraw.Draw(large).text(
        (20 + offset, 20),
        words,
        fill=(34, 34, 34),
        font=ImageFont.load_default(size=56),
    )
    return saved(large.resize((200, 30), Image.Resampling.BOX))


@pytest.mark.parametrize("offset", [1, 2, 4])
def test_letters_drawn_a_little_further_are_no_change(offset: int) -> None:
    # A new browser draws the edges of the letters in other shades, or a pixel
    # further: a quarter, a half and a whole pixel.
    before, after = (
        written_line("Mirror of Paperless"),
        written_line("Mirror of Paperless", offset),
    )
    assert measured_of(before, after).differing > 300
    assert changed_share(before, after) == 0


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Mirror of Paperless", "Mirror of Paperwork"),
        ("Updated 5 minutes ago", "Updated 6 minutes ago"),
        ("Version 1.2.1", "Version 1.2.7"),
        # A single letter that changes little: o for c.
        ("Paperless docs", "Paperless dccs"),
        # A space more, which moves the words after it.
        ("Mirror of Paperless", "Mirror  of Paperless"),
    ],
)
def test_another_text_is_a_change(before: str, after: str) -> None:
    assert changed_share(written_line(before), written_line(after)) != 0


def changed_page(change: str) -> bytes:
    """The real picture of the icon with the button New moved, with another word or
    in another color."""
    from PIL import ImageDraw, ImageFont

    page = page_of(real_pair("icon")[1])
    button = page.crop((76, 16, 157, 54))
    blue = page.getpixel((90, 22))
    if change.startswith("moved"):
        page.paste((255, 255, 255), (76, 16, 157, 54))
        page.paste(button, (76 + int(change.split()[1]), 16))
    elif change == "text":
        draw = ImageDraw.Draw(page)
        draw.rectangle((110, 26, 148, 44), fill=blue)
        draw.text(
            (112, 27), "Neu", fill=(255, 255, 255), font=ImageFont.load_default(size=14)
        )
    else:
        lighter = int(change.split()[1])
        page.paste(button.point(lambda value: min(255, value + lighter)), (76, 16))
    return saved(page)


@pytest.mark.parametrize(
    ("change", "seen"),
    [
        ("moved 4", True),
        ("moved 2", True),
        # A pixel further is an edge that moved, as the edges of letters do.
        ("moved 1", False),
        ("text", True),
        ("color 25", True),
        ("color 40", True),
        # Lighter by TOLERANCE, which nobody tells apart.
        (f"color {TOLERANCE}", False),
    ],
)
def test_a_moved_button_another_word_and_another_color_are_changes(
    change: str, seen: bool
) -> None:
    before = real_pair("icon")[1]
    assert (changed_share(before, changed_page(change)) != 0) is seen


@pytest.mark.parametrize(("shade", "seen"), [(170, False), (160, True)])
def test_a_thin_line_that_changes_its_shade_little_is_no_change(
    shade: int, seen: bool
) -> None:
    # A known blind spot of the threshold (decision 0169): a line one pixel wide
    # beside white is an edge, and a shade of it within the edge is no change.
    from PIL import ImageDraw

    def bordered(gray: int) -> bytes:
        page = Image.new("RGB", (200, 100), (255, 255, 255))
        ImageDraw.Draw(page).rectangle((20, 20, 179, 79), outline=(gray,) * 3)
        return saved(page)

    assert (measured_of(bordered(200), bordered(shade)).pixels != 0) is seen


@pytest.mark.parametrize("size", [12, 14, 16])
def test_an_i_that_becomes_an_l_is_no_change(size: int) -> None:
    # The other known blind spot: a stroke one pixel wide that grows by a pixel
    # beside a stroke as dark, as an I that becomes an l in a small font.
    from PIL import ImageDraw, ImageFont

    def written(words: str) -> bytes:
        page = Image.new("RGB", (120, 40), (255, 255, 255))
        ImageDraw.Draw(page).text(
            (10, 10), words, fill=(0, 0, 0), font=ImageFont.load_default(size=size)
        )
        return saved(page)

    found = measured_of(written("I"), written("l"))
    assert found.differing > 0
    assert found.pixels == 0


def test_a_single_pixel_counts_when_it_shows() -> None:
    blue = Image.new("RGB", (200, 100), BLUE[:3])
    dot = blue.copy()
    dot.putpixel((100, 50), (255, 255, 255))
    assert measured_of(saved(blue), saved(dot)).pixels == 1
    faint = blue.copy()
    faint.putpixel((100, 50), (160, 160, 255))
    # Its average of nine pixels changed by less than AVERAGE.
    assert (160 - BLUE[0]) // 9 < AVERAGE
    assert measured_of(saved(blue), saved(faint)).pixels == 0


def test_frames_join_only_when_they_would_touch() -> None:
    assert touching([(0, 0, 10, 10), (14, 0, 20, 10), (40, 40, 50, 50)], 5) == [
        (0, 0, 20, 10),
        (40, 40, 50, 50),
    ]
    assert touching([(0, 0, 10, 10), (15, 0, 20, 10)], 5) == [
        (0, 0, 10, 10),
        (15, 0, 20, 10),
    ]
    # Joined boxes join the next one too.
    assert touching([(0, 0, 4, 4), (6, 0, 10, 4), (12, 0, 16, 4)], 3) == [(0, 0, 16, 4)]


def spots_changed(spots: list[tuple[int, int, int, int]], size: int = 1000) -> Most:
    before = Image.new("RGB", (size, size), (240, 240, 240))
    after = before.copy()
    for box in spots:
        after.paste((0, 0, 0), box)
    most = most_changed(saved(before), saved(after))
    assert most is not None
    return most


def test_a_picture_that_changed_in_a_few_places_gets_a_frame_around_each() -> None:
    # Changes 16 pixels apart share a frame, changes far apart don't.
    most = spots_changed(
        [(100, 100, 110, 110), (126, 100, 136, 110), (700, 700, 720, 710)]
    )
    assert marks(most) == [(100, 100, 136, 110), (700, 700, 720, 710)]


def test_many_small_changes_close_together_get_one_frame_around_them_all() -> None:
    # A column of counters that each changed a little, too many frames to follow,
    # in a small part of the picture: one frame points at them all.
    spots = [(100, 50 + 50 * row, 108, 60 + 50 * row) for row in range(MOST_MARKS + 2)]
    most = spots_changed(spots)
    assert marks(most) == [joined_box(spots)]
    drawn = page_of(drawing(most))
    left, top, right, bottom = joined_box(spots)
    changed = {
        (x, y)
        for spot in spots
        for x in range(spot[0], spot[2])
        for y in range(spot[1], spot[3])
    }
    # A frame besides the changed pixels, within its margin of them.
    assert red_of(drawn) - changed
    assert all(
        left - 10 <= x < right + 10 and top - 10 <= y < bottom + 10
        for x, y in red_of(drawn)
    )


@pytest.mark.parametrize(
    "spots",
    [
        # One large place, a quarter of the picture.
        [(0, 0, 500, 500)],
        # More places than a person follows, over the whole picture: the one frame
        # around them all would cover more than a fifth of it.
        [
            (250 * x, 250 * y, 250 * x + 4, 250 * y + 4)
            for x in range(4)
            for y in range(4)
        ],
        # So many places that their frames aren't even joined.
        [
            (90 * x, 90 * y, 90 * x + 4, 90 * y + 4)
            for x in range(MOST_REGIONS // 10 + 1)
            for y in range(11)
        ],
    ],
)
def test_a_picture_that_changed_all_over_gets_no_frame(
    spots: list[tuple[int, int, int, int]],
) -> None:
    most = spots_changed(spots)
    assert marks(most) is None
    drawn = page_of(drawing(most))
    # Only the changed pixels are red, with no frame around them.
    assert red_of(drawn) == {
        (x, y)
        for left, top, right, bottom in spots
        for x in range(left, right)
        for y in range(top, bottom)
    }
    compared_of = page_of(side_by_side(most))
    assert not red_of(compared_of)


def test_keep_measures_each_change_and_names_what_nobody_sees(tmp_path: Path) -> None:
    before_palette, after_palette = real_pair("palette")
    before_icon, after_icon = real_pair("icon")
    big = Image.new("RGB", (400, 300), (240, 240, 240))
    changed_all_over = big.copy()
    changed_all_over.paste((0, 0, 0), (0, 0, 300, 200))
    root = repository(
        tmp_path / "repository",
        {
            "docs/images/palette.png": before_palette,
            "docs/images/icon.png": before_icon,
            "docs/images/all.png": saved(big),
        },
    )
    write(
        root,
        {
            "docs/images/palette.png": after_palette,
            "docs/images/icon.png": after_icon,
            "docs/images/all.png": saved(changed_all_over),
        },
    )
    folder = tmp_path / "kept"
    found = keep(root, folder)

    assert found.pictures == (
        compared_picture(
            "docs/images/all.png",
            0.5,
            pixels=60_000,
            box=(0, 0, 300, 200),
            all_over=True,
        ),
        compared_picture(
            "docs/images/icon.png", 140 / 12_800, pixels=140, box=(45, 28, 62, 42)
        ),
    )
    assert found.unseen == (
        Picture(
            "docs/images/palette.png",
            "changed",
            706 / 51_200,
            pixels=706,
            box=(0, 0, 320, 160),
            seen=False,
        ),
    )
    assert (root / "docs/images/palette.png").read_bytes() == before_palette
    assert kept(folder) == found
    text = summary(found)
    assert "| `docs/images/all.png` | changed all over | 50.00 % |" in text
    assert "| `docs/images/icon.png` | changed | 1.09 % |" in text
    assert below_sight(found) in text
    assert below_sight(found) == (
        "These pictures differ only below the threshold of sight, such as in the "
        "shades of a palette or at the edges of letters, so they keep their files: "
        "`docs/images/palette.png` (706 pixels).\n"
    )
    assert below_sight(found) in report(folder, SHA, RUN)


def test_the_sentence_of_what_nobody_sees_names_ten() -> None:
    unseen = tuple(
        Picture(f"docs/{number}.png", "changed", 0.1, pixels=3, seen=False)
        for number in range(12)
    )
    assert below_sight(Kept((), unseen=unseen)).endswith(
        "`docs/9.png` (3 pixels) and 2 more.\n"
    )
    assert below_sight(Kept(())) == ""
    one = Picture("docs/a.png", "changed", 0.1, pixels=1, seen=False)
    assert "`docs/a.png` (1 pixel).\n" in below_sight(Kept((), unseen=(one,)))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("box", [0, 0, 0, 1], r"\[0, 0, 0, 1\] is no box"),
        ("box", [1, 2, 3], r"is no box"),
        ("box", [-1, 0, 1, 1], r"is no box"),
        ("box", [0, 0, 1, 1.5], r"1\.5 is no whole number"),
        ("pixels", "1", r"'1' is no whole number"),
        ("seen", "yes", r"'yes' is no true or false"),
        ("all_over", 1, r"1 is no true or false"),
    ],
)
def test_the_bot_needs_readable_measures_in_the_report(
    tmp_path: Path, field: str, value: object, message: str
) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [compared_picture("docs/a.png", 0.25)],
        drawn={"diff/docs/a.png": png(), "comparison/docs/a.png": png()},
    )
    assert kept(folder).pictures[0].box == (0, 0, 1, 1)
    data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    data["pictures"][0][field] = value
    (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        kept(folder)


@pytest.mark.parametrize(
    ("unseen", "message"),
    [
        (
            Picture("docs/a.png", "changed", 0.1, pixels=1, seen=False),
            r"names docs/a\.png below the threshold of sight, which is no picture "
            r"that kept its file",
        ),
        (
            Picture("README.md", "changed", 0.1, pixels=1, seen=False),
            r"names README\.md below the threshold",
        ),
    ],
)
def test_the_bot_takes_only_pictures_below_the_threshold_that_kept_their_files(
    tmp_path: Path, unseen: Picture, message: str
) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [Picture("docs/a.png", "new")],
        unseen=(unseen,),
    )
    with pytest.raises(ValueError, match=message):
        kept(folder)


# What the bot keeps


def rendered(tmp_path: Path) -> Path:
    """A repository after scripts/screenshots.sh rendered its pictures anew: one in
    another file with the same pixels, one with other pixels, a new one, a deleted
    one, an animation that waited longer, one in a shade that nobody sees, and a page
    of Markdown."""
    blue, white = (82, 108, 254), (255, 255, 255)
    root = repository(
        tmp_path / "repository",
        {
            "README.md": b"# Demo\n",
            "docs/images/same.png": png(level=9),
            "docs/images/other.png": png(),
            "docs/images/gone.png": png(),
            "docs/images/recording.gif": gif([blue, white], [100, 100]),
            "docs/images/untouched.png": png(changed=2),
            "docs/images/faint.png": png(),
        },
    )
    write(
        root,
        {
            "README.md": b"# Demo, rendered\n",
            # Another shade of the blue, by 8 of 255, which nobody sees.
            "docs/images/faint.png": png(color=(90, 112, 250, 255)),
            "docs/images/same.png": png(level=0),
            "docs/images/other.png": png(changed=1),
            "docs/images/new.png": png(size=(2, 2)),
            "docs/images/recording.gif": gif([blue, blue, white], [100, 300, 100]),
        },
    )
    (root / "docs/images/gone.png").unlink()
    return root


def test_keep_takes_only_the_pictures_that_look_different(tmp_path: Path) -> None:
    root = rendered(tmp_path)
    folder = tmp_path / "kept"
    found = keep(root, folder)

    assert found == Kept(
        (
            Picture("docs/images/gone.png", "deleted"),
            Picture("docs/images/new.png", "new"),
            compared_picture("docs/images/other.png", 0.25, all_over=True),
        ),
        ("README.md",),
        (
            Picture(
                "docs/images/faint.png",
                "changed",
                1.0,
                pixels=4,
                box=(0, 0, 4, 1),
                seen=False,
            ),
        ),
    )
    # The pictures that look the same have their committed files back.
    assert git_in(root, "status", "--porcelain", "--", "docs/images/same.png") == ""
    assert (
        git_in(root, "status", "--porcelain", "--", "docs/images/recording.gif") == ""
    )
    # So does one whose pixels changed below the threshold of sight.
    assert git_in(root, "status", "--porcelain", "--", "docs/images/faint.png") == ""
    files = sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.is_file()
    )
    assert files == [
        "comparison/docs/images/other.png",
        "deleted.txt",
        "diff/docs/images/other.png",
        "files/docs/images/new.png",
        "files/docs/images/other.png",
        REPORT,
    ]
    assert (folder / "files/docs/images/other.png").read_bytes() == png(changed=1)
    assert (folder / "diff/docs/images/other.png").read_bytes() == difference(
        png(), png(changed=1)
    )
    compared_of = comparison(png(), png(changed=1))
    assert compared_of is not None
    assert (
        folder / "comparison/docs/images/other.png"
    ).read_bytes() == compared_of.picture
    assert (folder / "deleted.txt").read_text(
        encoding="utf-8"
    ) == "docs/images/gone.png\n"
    assert json.loads((folder / REPORT).read_text(encoding="utf-8")) == {
        "pictures": [
            {
                "path": "docs/images/gone.png",
                "status": "deleted",
                "share": None,
                "before": None,
                "diff": None,
                "comparison": None,
                "frame": None,
                "frames": None,
                "pixels": None,
                "box": None,
                "seen": None,
                "all_over": False,
            },
            {
                "path": "docs/images/new.png",
                "status": "new",
                "share": None,
                "before": None,
                "diff": None,
                "comparison": None,
                "frame": None,
                "frames": None,
                "pixels": None,
                "box": None,
                "seen": None,
                "all_over": False,
            },
            {
                "path": "docs/images/other.png",
                "status": "changed",
                "share": 0.25,
                "before": None,
                "diff": "diff/docs/images/other.png",
                "comparison": "comparison/docs/images/other.png",
                "frame": 1,
                "frames": 1,
                "pixels": 1,
                "box": [0, 0, 1, 1],
                "seen": True,
                "all_over": True,
            },
        ],
        "ignored": ["README.md"],
        "unseen": [
            {
                "path": "docs/images/faint.png",
                "share": 1.0,
                "pixels": 4,
                "box": [0, 0, 4, 1],
                "seen": False,
            }
        ],
    }
    # What it kept passes the checks of the job that commits it.
    assert kept(folder) == found


def test_restore_changes_only_the_work_tree(tmp_path: Path) -> None:
    root = rendered(tmp_path)
    found = keep(root)
    assert [picture.path for picture in found.pictures] == [
        "docs/images/gone.png",
        "docs/images/new.png",
        "docs/images/other.png",
    ]
    # Without a folder, keep draws no difference.
    assert [picture.diff for picture in found.pictures] == [None, None, None]
    assert git_in(root, "status", "--porcelain", "--", "docs/images/same.png") == ""


def test_keep_leaves_the_folder_away_when_every_picture_looks_the_same(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path / "repository", {"docs/images/a.png": png(level=9)})
    write(root, {"docs/images/a.png": png(level=1)})
    found = keep(root, tmp_path / "kept")
    assert found == Kept(())
    assert not (tmp_path / "kept").exists()
    assert git_in(root, "status", "--porcelain") == ""


def test_keep_keeps_a_deletion_alone_too(tmp_path: Path) -> None:
    # A script that dropped a picture and changed no other pixels.
    root = repository(
        tmp_path / "repository",
        {"docs/images/a.png": png(), "docs/images/gone.png": png()},
    )
    (root / "docs/images/gone.png").unlink()
    folder = tmp_path / "kept"
    found = keep(root, folder)
    assert found == Kept((Picture("docs/images/gone.png", "deleted"),))
    assert (folder / "deleted.txt").read_text(
        encoding="utf-8"
    ) == "docs/images/gone.png\n"
    assert not (folder / "files").exists()
    assert kept(folder) == found


def test_keep_names_a_picture_it_cant_read(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository", {"docs/images/a.png": b"\x89PNG\r\n\x1a\nold"}
    )
    write(root, {"docs/images/a.png": png()})
    assert keep(root, tmp_path / "kept").pictures == (
        Picture("docs/images/a.png", "changed", None),
    )


def test_keep_takes_a_new_picture_that_is_staged_already(tmp_path: Path) -> None:
    # As on the machine of a person who added the new files before restore.
    timeline = "docs/demo/timeline.json"
    root = repository(
        tmp_path / "repository", {"README.md": b"# Demo\n", "docs/images/a.png": png()}
    )
    write(
        root,
        {
            "docs/images/new.png": png(),
            "docs/images/gone.png": png(),
            "docs/images/a.png": png(changed=1),
            timeline: b"{}\n",
        },
    )
    git_in(root, "add", "--all")
    write(root, {"docs/images/named.png": png()})
    git_in(root, "add", "--intent-to-add", "docs/images/named.png")
    # Rendered once more after that: the new one differs from the index, one is gone
    # again, which the commit never had, and one looks as in the commit.
    write(root, {"docs/images/new.png": png(changed=2), "docs/images/a.png": png()})
    (root / "docs/images/gone.png").unlink()
    assert keep(root, tmp_path / "kept", (timeline,)).pictures == (
        Picture(timeline, "new", kind="file"),
        Picture("docs/images/named.png", "new"),
        Picture("docs/images/new.png", "new"),
    )
    assert (root / "docs/images/new.png").read_bytes() == png(changed=2)


@pytest.mark.parametrize(
    ("path", "whole"),
    [
        ("docs/images/a.png", png(size=(200, 100), level=0)),
        ("docs/images/a.gif", gif([(1, 2, 3), (200, 100, 0)], [100, 100])),
    ],
)
@pytest.mark.parametrize("committed_before", [True, False])
def test_keep_refuses_a_picture_whose_writing_broke_off(
    tmp_path: Path, path: str, whole: bytes, committed_before: bool
) -> None:
    # It starts as its kind does, and the pull request with it would merge by itself.
    kind = Path(path).suffix[1:].upper()
    root = repository(
        tmp_path / "repository",
        {"README.md": b"# Demo\n", **({path: whole} if committed_before else {})},
    )
    write(root, {path: whole[:72]})
    with pytest.raises(
        ValueError,
        match=rf"wrote {re.escape(path)}, which is a broken {kind} picture: ",
    ):
        keep(root, tmp_path / "kept")


def test_keep_replaces_a_broken_picture_of_the_commit(tmp_path: Path) -> None:
    # A GIF that ends in its second frame, for which Pillow raises an IndexError.
    whole = gif([(1, 2, 3), (200, 100, 0)], [100, 100])
    root = repository(tmp_path / "repository", {"docs/images/a.gif": whole[:72]})
    write(root, {"docs/images/a.gif": whole})
    assert keep(root, tmp_path / "kept").pictures == (
        Picture("docs/images/a.gif", "changed", None),
    )
    assert not same_pixels(whole[:72], whole)


def test_keep_takes_a_picture_with_more_pixels_than_pillow_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository(tmp_path / "repository", {"docs/images/a.png": png()})
    write(
        root,
        {
            "docs/images/a.png": png(size=(80, 80)),
            "docs/images/b.png": png(size=(80, 80)),
        },
    )
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    assert keep(root).pictures == (
        Picture("docs/images/a.png", "changed", None, (4, 1)),
        Picture("docs/images/b.png", "new"),
    )


def test_keep_takes_a_video_whose_bytes_changed(tmp_path: Path) -> None:
    # Pillow reads no video, so a video counts as changed by its bytes alone.
    video = b"\0\0\0\x20ftypisom\0\0\x02\0"
    root = repository(
        tmp_path / "repository",
        {"docs/images/a.mp4": video + b"old", "docs/images/b.mp4": video},
    )
    write(root, {"docs/images/a.mp4": video + b"new", "docs/images/b.mp4": video})
    kept = keep(root, tmp_path / "kept")
    assert kept.pictures == (Picture("docs/images/a.mp4", "changed", None),)
    assert (tmp_path / "kept/files/docs/images/a.mp4").read_bytes() == video + b"new"


def test_keep_takes_a_video_beside_a_gif_only_with_the_gif(tmp_path: Path) -> None:
    # The script records again: the GIF of a.mp4 kept its pixels, that of b.mp4 not.
    video = b"\0\0\0\x20ftypisom\0\0\x02\0"
    root = repository(
        tmp_path / "repository",
        {
            "docs/images/a.gif": gif([(1, 2, 3)], [100]),
            "docs/images/a.mp4": video + b"old",
            "docs/images/b.gif": gif([(1, 2, 3)], [100]),
            "docs/images/b.mp4": video + b"old",
        },
    )
    write(
        root,
        {
            "docs/images/a.gif": gif([(1, 2, 3), (1, 2, 3)], [50, 50]),
            "docs/images/a.mp4": video + b"new",
            "docs/images/b.gif": gif([(255, 255, 255)], [100]),
            "docs/images/b.mp4": video + b"new",
        },
    )
    kept = keep(root, tmp_path / "kept")
    assert [picture.path for picture in kept.pictures] == [
        "docs/images/b.gif",
        "docs/images/b.mp4",
    ]
    assert (root / "docs/images/a.mp4").read_bytes() == video + b"old"
    assert (root / "docs/images/b.mp4").read_bytes() == video + b"new"


def test_keep_fails_on_a_picture_that_is_no_picture(tmp_path: Path) -> None:
    root = repository(tmp_path / "repository", {"README.md": b"# Demo\n"})
    write(root, {"docs/images/a.png": b"<html>an error page</html>"})
    with pytest.raises(
        ValueError, match=r"docs/images/a\.png, which is no PNG picture"
    ):
        keep(root, tmp_path / "kept")


# What the job of the pull request takes


def folder_with(
    tmp_path: Path,
    files: dict[str, bytes],
    pictures: list[Picture],
    name: str = "kept",
    ignored: tuple[str, ...] = (),
    drawn: dict[str, bytes] | None = None,
    unseen: tuple[Picture, ...] | None = None,
) -> Path:
    """The folder of a run of keep with these files, and with the pictures of the
    differences in drawn, by their paths in the folder. Its report names diff only
    for a picture that has one, as a keep before the differences left it, what keep
    measured only for a picture that says whether it is seen, and unseen only when
    there is a list of them, as a keep before the threshold of sight left it."""
    folder = tmp_path / name
    for path, data in [
        *((f"files/{path}", data) for path, data in files.items()),
        *(drawn or {}).items(),
    ]:
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    deleted = [picture.path for picture in pictures if picture.status == "deleted"]
    folder.mkdir(exist_ok=True)
    if deleted:
        (folder / "deleted.txt").write_text(
            "".join(f"{p}\n" for p in deleted), encoding="utf-8"
        )
    (folder / REPORT).write_text(
        json.dumps(
            {
                "pictures": [
                    {
                        "path": p.path,
                        "status": p.status,
                        "share": p.share,
                        "before": p.before,
                        **({"diff": p.diff} if p.diff else {}),
                        **(
                            {
                                "comparison": p.comparison,
                                "frame": p.frame,
                                "frames": p.frames,
                            }
                            if p.comparison
                            else {}
                        ),
                        **(
                            {
                                "pixels": p.pixels,
                                "box": p.box,
                                "seen": p.seen,
                                "all_over": p.all_over,
                            }
                            if p.seen is not None
                            else {}
                        ),
                    }
                    for p in pictures
                ],
                "ignored": list(ignored),
                **(
                    {
                        "unseen": [
                            {
                                "path": p.path,
                                "share": p.share,
                                "pixels": p.pixels,
                                "box": p.box,
                                "seen": False,
                            }
                            for p in unseen
                        ]
                    }
                    if unseen is not None
                    else {}
                ),
            }
        ),
        encoding="utf-8",
    )
    return folder


@pytest.mark.parametrize(
    ("files", "pictures", "message"),
    [
        (
            {"docs/index.md": b"# Hi\n"},
            [Picture("docs/index.md", "new")],
            r"hold docs/index\.md, which is no picture",
        ),
        (
            {".github/workflows/x.png": png()},
            [Picture(".github/workflows/x.png", "new")],
            r"which is no picture",
        ),
        (
            {"docs/a.png": b"<svg/>"},
            [Picture("docs/a.png", "new")],
            r"hold docs/a\.png, which is no PNG picture",
        ),
        (
            {},
            [Picture("README.md", "deleted")],
            r"would delete README\.md, which is no picture",
        ),
        (
            {"docs/a.png": png()},
            [Picture("docs/b.png", "new")],
            r"names other pictures than the run holds",
        ),
        ({}, [], r"hold nothing to commit"),
    ],
)
def test_the_bot_takes_nothing_but_the_pictures_of_the_report(
    tmp_path: Path, files: dict[str, bytes], pictures: list[Picture], message: str
) -> None:
    folder = folder_with(tmp_path, files, pictures)
    with pytest.raises(ValueError, match=message):
        kept(folder)


def test_the_report_names_the_deleted_pictures_too(tmp_path: Path) -> None:
    pictures = [Picture("docs/a.png", "new"), Picture("docs/c.png", "deleted")]
    folder = folder_with(tmp_path, {"docs/a.png": png()}, pictures)
    assert kept(folder).pictures == tuple(pictures)
    (folder / "deleted.txt").unlink()
    with pytest.raises(ValueError, match="names other pictures than the run holds"):
        kept(folder)


@pytest.mark.parametrize("report_text", [None, "not json", '{"pictures": [{}]}', "[]"])
def test_the_bot_needs_a_readable_report(
    tmp_path: Path, report_text: str | None
) -> None:
    folder = folder_with(
        tmp_path, {"docs/a.png": png()}, [Picture("docs/a.png", "new")]
    )
    if report_text is None:
        (folder / REPORT).unlink()
    else:
        (folder / REPORT).write_text(report_text, encoding="utf-8")
    with pytest.raises(ValueError, match=r"no readable report\.json"):
        kept(folder)


@pytest.mark.parametrize("status", ["renamed", "new |\n\nFixes #1", None, 1])
def test_the_bot_takes_only_the_words_of_keep_for_what_happened(
    tmp_path: Path, status: object
) -> None:
    # The word stands in the pull request, which merges by itself.
    folder = folder_with(
        tmp_path, {"docs/a.png": png()}, [Picture("docs/a.png", "new")]
    )
    data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    data["pictures"][0]["status"] = status
    (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=r"is none of new, changed, deleted"):
        kept(folder)


def test_keep_draws_the_difference_of_every_kind_of_picture(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "docs/images/a.png": picture((200, 100)),
            "docs/images/b.webp": picture((200, 100), kind="WEBP"),
            "docs/images/c.gif": animation([0, 0, 0]),
        },
    )
    write(
        root,
        {
            "docs/images/a.png": picture((200, 100), ((1, 1),)),
            "docs/images/b.webp": picture((200, 100), ((2, 2),), kind="WEBP"),
            "docs/images/c.gif": animation([0, 2, 1]),
        },
    )
    folder = tmp_path / "kept"
    found = keep(root, folder)

    assert [(p.path, p.diff) for p in found.pictures] == [
        ("docs/images/a.png", "diff/docs/images/a.png"),
        ("docs/images/b.webp", "diff/docs/images/b.webp.png"),
        ("docs/images/c.gif", "diff/docs/images/c.gif.png"),
    ]
    assert (1, 1) in red_of(looked_at((folder / "diff/docs/images/a.png").read_bytes()))
    assert (2, 2) in red_of(
        looked_at((folder / "diff/docs/images/b.webp.png").read_bytes())
    )
    assert (1, 0) in red_of(
        looked_at((folder / "diff/docs/images/c.gif.png").read_bytes())
    )
    # The comparison of each, of the frame with the most changes: the second of the
    # animation, which changed in two pixels.
    assert [(p.comparison, p.frame, p.frames) for p in found.pictures] == [
        ("comparison/docs/images/a.png", 1, 1),
        ("comparison/docs/images/b.webp.png", 1, 1),
        ("comparison/docs/images/c.gif.png", 2, 3),
    ]
    for one in found.pictures:
        assert one.comparison is not None
        assert looked_at((folder / one.comparison).read_bytes())
    assert kept(folder) == found
    # The pull request takes the pictures from files/, and nothing of diff/ and
    # comparison/.
    assert written(folder) == [p.path for p in found.pictures]
    request = commit_request(folder, "o/r", "bot/screenshots", SHA, "docs: x", "Body")
    changes_of = request["variables"]["input"]["fileChanges"]
    assert changes_of == {
        "additions": [
            {
                "path": p.path,
                "contents": base64.b64encode(
                    (folder / "files" / p.path).read_bytes()
                ).decode(),
            }
            for p in found.pictures
        ],
        "deletions": [],
    }


def test_the_report_names_the_difference_of_a_picture(tmp_path: Path) -> None:
    changed = Picture("docs/a.png", "changed", 0.25, diff="diff/docs/a.png")
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png(changed=1)},
        [changed],
        drawn={"diff/docs/a.png": png()},
    )
    assert kept(folder).pictures == (changed,)
    # A report of a keep before the differences names none.
    data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    del data["pictures"][0]["diff"]
    (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    assert kept(folder).pictures == (Picture("docs/a.png", "changed", 0.25),)


@pytest.mark.parametrize(
    ("change", "drawn"),
    [
        # Another name than keep gives it, also one outside diff/.
        (
            Picture("docs/a.png", "changed", 0.25, diff="diff/docs/b.png"),
            {"diff/docs/b.png": png()},
        ),
        (
            Picture("docs/a.png", "changed", 0.25, diff="diff/../../secret.png"),
            {"diff/../../secret.png": png()},
        ),
        # A new picture has no difference.
        (
            Picture("docs/a.png", "new", diff="diff/docs/a.png"),
            {"diff/docs/a.png": png()},
        ),
        # The report names it, but the run holds none, or no PNG.
        (Picture("docs/a.png", "changed", 0.25, diff="diff/docs/a.png"), {}),
        (
            Picture("docs/a.png", "changed", 0.25, diff="diff/docs/a.png"),
            {"diff/docs/a.png": gif([(0, 0, 0)], [100])},
        ),
    ],
)
def test_the_bot_takes_only_the_differences_that_keep_draws(
    tmp_path: Path, change: Picture, drawn: dict[str, bytes]
) -> None:
    folder = folder_with(tmp_path / "run", {"docs/a.png": png()}, [change], drawn=drawn)
    with pytest.raises(ValueError, match=r"which is no PNG that keep drew for it"):
        kept(folder)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # Another place than keep gives it.
        (
            replace(
                compared_picture("docs/a.png", 0.25),
                comparison="comparison/docs/b.png",
            ),
            r"names comparison/docs/b\.png as the comparison of docs/a\.png, which is "
            r"no PNG that keep drew for it",
        ),
        # A comparison without its frame, a frame without a comparison, and a frame
        # that the picture doesn't have.
        (
            replace(compared_picture("docs/a.png", 0.25), frame=None),
            r"names frame None of 1 for the comparison comparison/docs/a\.png of "
            r"docs/a\.png, which keep doesn't name so",
        ),
        (
            replace(compared_picture("docs/a.png", 0.25), frames=None),
            r"names frame 1 of None",
        ),
        (
            replace(compared_picture("docs/a.png", 0.25), comparison=None),
            r"names frame 1 of 1 for the comparison None",
        ),
        (compared_picture("docs/a.png", 0.25, frame=0, frames=3), r"frame 0 of 3"),
        (compared_picture("docs/a.png", 0.25, frame=4, frames=3), r"frame 4 of 3"),
    ],
)
def test_the_bot_takes_only_the_comparisons_that_keep_draws(
    tmp_path: Path, change: Picture, message: str
) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [change],
        drawn={"diff/docs/a.png": png(), "comparison/docs/a.png": png()},
    )
    if change.comparison is None:
        data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
        data["pictures"][0] |= {"frame": change.frame, "frames": change.frames}
        (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        kept(folder)


@pytest.mark.parametrize("frame", ["2", 1.5, True])
def test_the_frame_of_a_comparison_is_a_whole_number(
    tmp_path: Path, frame: object
) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [compared_picture("docs/a.png", 0.25, frame=1, frames=3)],
        drawn={"diff/docs/a.png": png(), "comparison/docs/a.png": png()},
    )
    assert kept(folder).pictures[0].frame == 1
    data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    data["pictures"][0]["frame"] = frame
    (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=r"no readable report\.json: .* is no whole"):
        kept(folder)


def test_the_bot_takes_no_difference_of_a_file(tmp_path: Path) -> None:
    timeline = "docs/demo/timeline.json"
    folder = folder_with(
        tmp_path,
        {timeline: b"{}\n"},
        [Picture(timeline, "changed", diff=diff_path(timeline))],
        drawn={diff_path(timeline): png()},
    )
    with pytest.raises(ValueError, match=r"which is no PNG that keep drew for it"):
        kept(folder, (timeline,))


def test_the_bot_refuses_a_link_as_a_difference(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [Picture("docs/a.png", "changed", 0.25, diff="diff/docs/a.png")],
    )
    (folder / "diff/docs").mkdir(parents=True)
    target = tmp_path / "secret.png"
    target.write_bytes(png())
    try:
        os.symlink(target, folder / "diff/docs/a.png")
    except OSError:
        pytest.skip("this system makes no symbolic links")
    with pytest.raises(ValueError, match="which is no PNG that keep drew for it"):
        kept(folder)


def test_the_bot_refuses_a_difference_in_a_linked_folder(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [Picture("docs/a.png", "changed", 0.25, diff="diff/docs/a.png")],
    )
    (folder / "diff").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.png").write_bytes(png())
    try:
        os.symlink(outside, folder / "diff/docs", target_is_directory=True)
    except OSError:
        pytest.skip("this system makes no symbolic links")
    with pytest.raises(ValueError, match="which is no PNG that keep drew for it"):
        kept(folder)


def test_the_bot_refuses_a_link(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, {}, [Picture("docs/a.png", "new")])
    (folder / "files/docs").mkdir(parents=True)
    target = tmp_path / "secret.png"
    target.write_bytes(png())
    try:
        os.symlink(target, folder / "files/docs/a.png")
    except OSError:
        pytest.skip("this system makes no symbolic links")
    with pytest.raises(ValueError, match="which is no picture"):
        kept(folder)


def test_large_sets_of_pictures_go_in_parts(tmp_path: Path) -> None:
    big = png(size=(64, 64), level=0)
    folder = folder_with(
        tmp_path,
        {"docs/a.png": big, "docs/b.png": big, "docs/c.png": big},
        [
            Picture("docs/a.png", "new"),
            Picture("docs/b.png", "changed", 0.5),
            Picture("docs/c.png", "new"),
            Picture("docs/d.png", "deleted"),
        ],
    )
    assert [len(part) for part in parts(folder)] == [4]
    # Each part stays below the largest request, one picture at least in each.
    limit = len(big) * 4 // 3 * 2
    assert [[p.path for p in part] for part in parts(folder, limit)] == [
        ["docs/a.png", "docs/b.png"],
        ["docs/c.png", "docs/d.png"],
    ]
    assert [len(part) for part in parts(folder, 1)] == [1, 1, 2]
    assert LARGEST < 10_000_000


def test_the_commits_write_the_pictures_and_the_pages(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [Picture("docs/a.png", "changed", 0.5), Picture("docs/c.png", "deleted")],
    )
    page = Page("docs/index.md", b"# Hi\n", ())
    assert written(folder, [page]) == ["docs/a.png", "docs/c.png", "docs/index.md"]
    assert written(folder) == ["docs/a.png", "docs/c.png"]


def changes(*names: str, **renamed: str) -> list[dict[str, str]]:
    """The files of GitHub's comparison: changed by their names, renamed from the
    names that renamed maps them to."""
    found = [{"filename": name, "status": "modified"} for name in names]
    found += [
        {"filename": new, "status": "renamed", "previous_filename": old}
        for old, new in renamed.items()
    ]
    return found


def test_main_that_changed_no_file_of_the_pull_request_takes_it() -> None:
    # Such as an update of the blueprint that merged while the pictures rendered.
    moved, reason = overtaken(
        ["docs/a.png", "docs/index.md"],
        {"behind_by": 0, "files": changes(".github/workflows/ci.yml", "src/a.py")},
    )
    assert not moved
    assert reason == (
        "`main` changed none of the files of the pull request since the commit that "
        "was rendered."
    )
    assert overtaken(["docs/a.png"], {"behind_by": 0}) == (False, reason)


def test_main_that_changed_a_picture_of_the_pull_request_meanwhile_overtook_it() -> (
    None
):
    # paperless-unified-search#316: the pull request before merged the same GIF while
    # the release rendered.
    moved, reason = overtaken(
        ["docs/images/a.gif", "docs/images/a.mp4", "docs/images/b.gif"],
        {"behind_by": 0, "files": changes("docs/images/a.gif", "docs/images/a.mp4")},
        "trunk",
    )
    assert moved
    assert reason == (
        "`trunk` changed `docs/images/a.gif`, `docs/images/a.mp4` since the commit "
        "that was rendered, so a pull request from that commit would conflict: the "
        "bot renders `trunk` anew."
    )


def test_a_page_or_a_renamed_file_overtakes_the_pull_request_too() -> None:
    assert overtaken(["docs/index.md"], {"files": changes("docs/index.md")})[0]
    # A file that main moved away, and one that it moved there.
    renamed = {"files": changes(**{"docs/old.png": "docs/new.png"})}
    assert overtaken(["docs/old.png"], renamed)[0]
    assert overtaken(["docs/new.png"], renamed)[0]


def test_the_reason_names_five_files_of_the_pull_request_at_most() -> None:
    paths = [f"docs/{number}.png" for number in range(7)]
    moved, reason = overtaken(paths, {"files": changes(*paths)})
    assert moved
    assert "`docs/4.png` and 2 more since" in reason
    assert "docs/5.png" not in reason


def test_main_without_the_commit_that_was_rendered_overtook_it() -> None:
    # After a forced push, main lacks the commit that the pull request would start from.
    assert overtaken(["docs/a.png"], {"behind_by": 2, "files": []}) == (
        True,
        "`main` no longer has the commit that was rendered, so the bot renders `main` "
        "anew.",
    )


def test_a_comparison_too_long_to_list_every_file_overtook_it() -> None:
    files = changes(*(f"src/{number}.py" for number in range(COMPARED_FILES)))
    moved, reason = overtaken(["docs/a.png"], {"behind_by": 0, "files": files})
    assert moved
    assert "more than GitHub lists" in reason
    assert not overtaken(["docs/a.png"], {"files": files[1:]})[0]


def test_the_request_commits_a_part_of_the_pictures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png(), "docs/b.png": png(changed=1)},
        [
            Picture("docs/a.png", "new"),
            Picture("docs/b.png", "changed", 0.25),
            Picture("docs/c.png", "deleted"),
        ],
    )
    request = commit_request(
        folder, "o/r", "bot/screenshots-next", SHA, "docs: x", "Body"
    )
    assert "createCommitOnBranch" in request["query"]
    assert request["variables"]["input"] == {
        "branch": {
            "repositoryNameWithOwner": "o/r",
            "branchName": "bot/screenshots-next",
        },
        "expectedHeadOid": SHA,
        "message": {"headline": "docs: x", "body": "Body"},
        "fileChanges": {
            "additions": [
                {"path": "docs/a.png", "contents": base64.b64encode(png()).decode()},
                {
                    "path": "docs/b.png",
                    "contents": base64.b64encode(png(changed=1)).decode(),
                },
            ],
            "deletions": [{"path": "docs/c.png"}],
        },
    }
    monkeypatch.setattr("blueprint.screenshots.LARGEST", 1)
    second = commit_request(folder, "o/r", "b", SHA, "docs: x", "Body", part=2)
    assert second["variables"]["input"]["message"]["headline"] == "docs: x (2 of 2)"
    assert second["variables"]["input"]["fileChanges"] == {
        "additions": [
            {
                "path": "docs/b.png",
                "contents": base64.b64encode(png(changed=1)).decode(),
            }
        ],
        "deletions": [{"path": "docs/c.png"}],
    }
    with pytest.raises(ValueError, match="have no part 3, of 2"):
        commit_request(folder, "o/r", "b", SHA, "docs: x", "Body", part=3)


# The sizes that the pages name


def encoded(kind: str, size: tuple[int, int] = (660, 878), **options: object) -> bytes:
    """A picture of a kind that Pillow writes, of one color."""
    out = io.BytesIO()
    Image.new("RGB", size, (82, 108, 254)).save(out, kind, **options)
    return out.getvalue()


def animated_webp(size: tuple[int, int]) -> bytes:
    first = Image.new("RGB", size, (82, 108, 254))
    second = Image.new("RGB", size, (255, 255, 255))
    out = io.BytesIO()
    first.save(out, "WEBP", save_all=True, append_images=[second], duration=100)
    return out.getvalue()


PICTURES = {
    "a.png": png(size=(660, 878)),
    "a.gif": encoded("GIF"),
    "a.jpg": encoded("JPEG"),
    "a.jpeg": encoded("JPEG", progressive=True),
    "lossy.webp": encoded("WEBP"),
    "lossless.webp": encoded("WEBP", lossless=True),
    "animated.webp": animated_webp((660, 878)),
}


@pytest.mark.parametrize(("path", "data"), PICTURES.items())
def test_a_picture_names_its_size_in_its_header(path: str, data: bytes) -> None:
    # As Pillow reads it, which the job with the release app doesn't have.
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (660, 878)
    assert picture_size(path, data) == (660, 878)
    assert picture_size(path.upper(), data) == (660, 878)


@pytest.mark.parametrize(("path", "data"), PICTURES.items())
def test_a_broken_picture_has_no_size_and_stops_nothing(path: str, data: bytes) -> None:
    # The files come from a job that ran the script of the project.
    for length in range(min(len(data), 2000)):
        assert picture_size(path, data[:length]) in (None, (660, 878))


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("a.mp4", b"\0\0\0\x18ftypmp42" + bytes(40)),
        ("a.svg", b"<svg/>"),
        ("a.png", b"not a picture at all, and long enough for it"),
        # No header where one belongs, and sizes of no pixels.
        ("a.png", b"\x89PNG\r\n\x1a\n" + bytes(40)),
        ("a.png", png()[:16] + bytes(8) + png()[24:]),
        ("a.gif", b"GIF89a" + bytes(40)),
        ("a.jpg", b"\xff\xd8\xff\xe0\0\x02" + b"\0" + bytes(40)),
        ("a.webp", b"RIFF\0\0\0\0WEBPVP8Z" + bytes(40)),
        ("a.webp", b"RIFF\0\0\0\0WEBPVP8 " + bytes(40)),
    ],
    ids=["video", "svg", "text", "png", "png0", "gif0", "jpeg", "webp", "webp0"],
)
def test_a_file_that_names_no_size_has_none(path: str, data: bytes) -> None:
    assert picture_size(path, data) is None


@pytest.mark.parametrize(
    ("named", "before", "after", "fitted"),
    [
        # The whole picture of another shape, as in paperless-unified-search#274.
        ((660, 788), (660, 788), (660, 878), (660, 878)),
        ((1600, 900), (1600, 900), (1280, 800), (1280, 800)),
        # A single pixel more is another shape too, when the page names the whole.
        ((660, 788), (660, 788), (660, 789), (660, 789)),
        # A smaller picture keeps its width, with the height of the new shape.
        ((120, 260), (390, 844), (390, 900), (120, 277)),
        # A size that fits stays: the new size, a sharper file of the same shape,
        # and rounding to the next pixel at a smaller size.
        ((660, 878), (660, 788), (660, 878), None),
        ((660, 788), (660, 788), (1320, 1576), None),
        ((120, 259), (390, 800), (390, 844), None),
        ((120, 260), (390, 800), (390, 844), None),
    ],
)
def test_the_size_that_a_page_should_name(
    named: tuple[int, int],
    before: tuple[int, int],
    after: tuple[int, int],
    fitted: tuple[int, int] | None,
) -> None:
    assert fitted_size(named, before, after) == fitted


def test_a_very_flat_picture_keeps_a_height_of_one_pixel() -> None:
    assert fitted_size((3, 90), (30, 900), (9000, 1)) == (3, 1)


@pytest.mark.parametrize(
    ("address", "page", "shown"),
    [
        # Relative to the page.
        ("a.png", "README.md", "a.png"),
        ("images/a.png#only-dark", "docs/index.md", "docs/images/a.png"),
        ("./images/a.png?v=1", "docs/index.md", "docs/images/a.png"),
        ("../screenshots/a.png", "docs/index.md", "screenshots/a.png"),
        ("../shot.png", "docs/deep/index.md", "docs/shot.png"),
        # From main of the repository, as the hooks of the website read it.
        ("https://github.com/o/r/raw/main/s/a.png", "docs/x.md", "s/a.png"),
        ("https://github.com/o/r/raw/main/s/a.png#only-dark", "x.md", "s/a.png"),
        ("https://github.com/O/R/raw/HEAD/s/a.png", "x.md", "s/a.png"),
        ("https://github.com/o/r/raw/refs/heads/main/s/a.png", "x.md", "s/a.png"),
        ("https://github.com/o/r/blob/main/s/a.png?raw=true", "x.md", "s/a.png"),
        (
            "https://github.com/o/r/blob/main/s/a.png?a=1&amp;raw=true",
            "x.md",
            "s/a.png",
        ),
        ("https://raw.githubusercontent.com/o/r/main/s/a.png", "x.md", "s/a.png"),
        (
            "https://raw.githubusercontent.com/o/r/refs/heads/main/s/a.png",
            "x",
            "s/a.png",
        ),
        # Anything else shows no picture of this branch of this repository.
        ("https://github.com/o/r/blob/main/s/a.png", "x.md", ""),
        ("https://github.com/o/other/raw/main/s/a.png", "x.md", ""),
        ("https://github.com/o/r/raw/v1.0.0/s/a.png", "x.md", ""),
        ("https://github.com/o/r/raw/main", "x.md", ""),
        ("https://example.com/o/r/raw/main/s/a.png", "x.md", ""),
        ("http://github.com/o/r/raw/main/s/a.png", "x.md", ""),
        ("//github.com/o/r/raw/main/s/a.png", "x.md", ""),
        ("data:image/png;base64,AAAA", "x.md", ""),
        ("https://[broken/a.png", "x.md", ""),
    ],
)
def test_the_picture_that_a_page_shows(address: str, page: str, shown: str) -> None:
    assert shown_picture(address, page, "o/r") == shown


def test_without_a_repository_only_a_relative_address_counts() -> None:
    assert shown_picture("https://github.com/o/r/raw/main/a.png", "x.md", "") == ""
    assert shown_picture("a.png", "x.md", "") == "a.png"


RESIZED = {"s/a.png": ((660, 788), (660, 878))}
FROM_MAIN = "https://github.com/o/r/raw/main/s/a.png"


@pytest.mark.parametrize(
    ("line", "corrected"),
    [
        # Markdown with attributes, as paperless-unified-search#274 has it, in any
        # order, with other attributes, a title, a text with brackets, a fragment.
        (
            f'![A]({FROM_MAIN}#only-dark){{ width="660" height="788" }}',
            f'![A]({FROM_MAIN}#only-dark){{ width="660" height="878" }}',
        ),
        (
            f'  ![A [b] c]({FROM_MAIN} "T"){{ .x height="788" loading=lazy width="660" }}',
            f'  ![A [b] c]({FROM_MAIN} "T"){{ .x height="878" loading=lazy width="660" }}',
        ),
        (
            f"![A](<{FROM_MAIN}>){{: width=660 height='788' }}",
            f"![A](<{FROM_MAIN}>){{: width=660 height='878' }}",
        ),
        # HTML, also on several lines and with a > in its text; a width in the text
        # stays text.
        (
            f'<img src="{FROM_MAIN}" width="660" height="788" alt="A">',
            f'<img src="{FROM_MAIN}" width="660" height="878" alt="A">',
        ),
        (
            f"<IMG\n  alt='a > width=\"3\" b'\n  HEIGHT=788\n  WIDTH=660\n  SRC='{FROM_MAIN}'\n/>",
            f"<IMG\n  alt='a > width=\"3\" b'\n  HEIGHT=878\n  WIDTH=660\n  SRC='{FROM_MAIN}'\n/>",
        ),
        # At a smaller size.
        (
            f'<img src="{FROM_MAIN}" width="330" height="394">',
            f'<img src="{FROM_MAIN}" width="330" height="439">',
        ),
        # A line ending and the rest of the page stay.
        (
            f'Before\r\n![A]({FROM_MAIN}){{ width="660" height="788" }}\r\nAfter é\r\n',
            f'Before\r\n![A]({FROM_MAIN}){{ width="660" height="878" }}\r\nAfter é\r\n',
        ),
    ],
)
def test_a_page_gets_the_size_of_the_new_picture(line: str, corrected: str) -> None:
    fitted, made = fit_page(line, "docs/x.md", RESIZED, "o/r")
    assert fitted == corrected
    assert len(made) == 1
    assert made[0].picture == "s/a.png"
    # Once more changes nothing.
    assert fit_page(fitted, "docs/x.md", RESIZED, "o/r") == (fitted, [])


@pytest.mark.parametrize(
    "line",
    [
        # A width alone leaves the height to the browser.
        f'<img src="{FROM_MAIN}" width="320">',
        f'![A]({FROM_MAIN}){{ width="320" }}',
        # No whole numbers, no size, no picture at all.
        f'<img src="{FROM_MAIN}" width="50%" height="788">',
        f'<img src="{FROM_MAIN}" width="0" height="788">',
        f'<img src="{FROM_MAIN}" data-width="660" data-height="788">',
        f"![A]({FROM_MAIN})",
        '<img width="660" height="788">',
        # Other pictures, and a size that fits already.
        '<img src="https://github.com/o/r/raw/main/s/b.png" width="660" height="788">',
        '![A](s/a.png){ width="660" height="788" }',
        f'<img src="{FROM_MAIN}" width="660" height="878">',
    ],
)
def test_a_page_stays_when_in_doubt(line: str) -> None:
    assert fit_page(line, "docs/x.md", RESIZED, "o/r") == (line, [])


PAGE_OF_274 = (
    f'![A]({FROM_MAIN}#only-light){{ width="660" height="788" }}\n'
    f'![B](https://github.com/o/r/raw/main/s/a.dark.png#only-dark){{ width="660" height="788" }}\n'
)


def repository_with_pages(tmp_path: Path) -> Path:
    """A repository whose script rendered s/a.png taller, with the pages that name
    it, and files that the bot leaves alone."""
    root = repository(
        tmp_path / "repository",
        {
            "s/a.png": png(size=(660, 788)),
            "s/same.png": png(size=(660, 788), changed=1),
            "README.md": b"# Demo\n",
            "README.de.md": PAGE_OF_274.encode(),
            "docs/index.md": PAGE_OF_274.encode(),
            "docs/deep/page.md": b'![A](../../s/a.png){ width="330" height="394" }\n',
            "docs/other.md": b'<img src="../s/same.png" width="660" height="788">\n',
            "docs/latin.md": b'\xe9 ![A](../s/a.png){ width="660" height="788" }\n',
            "docs/with space.md": b'![A](../s/a.png){ width="660" height="788" }\n',
            "tests/page.md": b'![A](../s/a.png){ width="660" height="788" }\n',
            ".github/note.md": b'![A](../s/a.png){ width="660" height="788" }\n',
        },
    )
    write(
        root,
        {
            "s/a.png": png(size=(660, 878)),
            "s/same.png": png(size=(660, 788), changed=3),
        },
    )
    return root


def test_keep_names_the_size_of_a_picture_that_came_out_at_another(
    tmp_path: Path,
) -> None:
    root = repository_with_pages(tmp_path)
    folder = tmp_path / "kept"
    found = keep(root, folder)
    assert found.pictures == (
        Picture("s/a.png", "changed", None, (660, 788)),
        # Of its two new white pixels, the one beside the white one before is an
        # edge that moved by a pixel, which nobody sees.
        compared_picture("s/same.png", 1 / (660 * 788), box=(2, 0, 3, 1)),
    )
    assert kept(folder) == found
    assert resized(found, root) == {"s/a.png": ((660, 788), (660, 878))}
    assert resized(found, folder / "files") == resized(found, root)


def test_the_incident_of_a_pull_request_that_could_not_pass(tmp_path: Path) -> None:
    # paperless-unified-search#274: the bot rendered a picture taller and left the
    # sizes on the pages, whose check then failed until a person corrected them.
    root = repository_with_pages(tmp_path)
    folder = tmp_path / "kept"
    keep(root, folder)
    # The job with the release app has the checkout of main and the artifact.
    git_in(root, "checkout", "--", ".")

    pages = pages_of_folder(root, folder, "o/r")

    # Only pages at the top and in docs/, that git tracks by plain paths, in UTF-8.
    assert [page.path for page in pages] == [
        "README.de.md",
        "docs/deep/page.md",
        "docs/index.md",
    ]
    by_path = {page.path: page for page in pages}
    # The dark picture of the same page didn't change: its size stays.
    assert by_path["docs/index.md"].data.decode() == PAGE_OF_274.replace(
        'only-light){ width="660" height="788"', 'only-light){ width="660" height="878"'
    )
    assert by_path["docs/index.md"].corrections == (
        Correction("s/a.png", (660, 788), (660, 878)),
    )
    # A smaller picture keeps its width.
    assert by_path["docs/deep/page.md"].data == (
        b'![A](../../s/a.png){ width="330" height="439" }\n'
    )

    additions = commit_request(folder, "o/r", "b", SHA, "docs: x", "Body", pages=pages)[
        "variables"
    ]["input"]["fileChanges"]["additions"]
    assert {
        addition["path"]: base64.b64decode(addition["contents"])
        for addition in additions
    } == {
        "s/a.png": png(size=(660, 878)),
        "s/same.png": png(size=(660, 788), changed=3),
        **{page.path: page.data for page in pages},
    }


def test_a_script_reaches_no_page(tmp_path: Path) -> None:
    # A page that a script changed in its job stays out, and so does one that the
    # artifact holds: the text of a page comes from the checkout of main.
    root = repository_with_pages(tmp_path)
    write(root, {"docs/index.md": b"Written by the script\n"})
    folder = tmp_path / "kept"
    found = keep(root, folder)
    assert "docs/index.md" in found.ignored
    git_in(root, "checkout", "--", ".")
    (folder / "pages/docs").mkdir(parents=True)
    (folder / "pages/docs/index.md").write_bytes(b"Written by the script\n")
    pages = {page.path: page for page in pages_of_folder(root, folder, "o/r")}
    assert b"Written by the script" not in pages["docs/index.md"].data
    assert pages["docs/index.md"].data.startswith(b"![A](")


def test_a_lying_report_changes_only_the_numbers(tmp_path: Path) -> None:
    # The report says another size before, which at most decides whether a page
    # keeps its width: the height follows the file, and no other text changes.
    root = repository_with_pages(tmp_path)
    folder = tmp_path / "kept"
    keep(root, folder)
    git_in(root, "checkout", "--", ".")
    written = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    written["pictures"][0]["before"] = [1, 1]
    (folder / REPORT).write_text(json.dumps(written), encoding="utf-8")
    pages = {page.path: page for page in pages_of_folder(root, folder, "o/r")}
    assert pages["docs/index.md"].corrections == (
        Correction("s/a.png", (660, 788), (660, 878)),
    )


@pytest.mark.parametrize("before", ['"a"', "1", "[1]", "[1, 2, 3]", '["a", "b"]'])
def test_the_bot_needs_a_readable_size_in_the_report(
    tmp_path: Path, before: str
) -> None:
    folder = folder_with(
        tmp_path, {"docs/a.png": png()}, [Picture("docs/a.png", "changed", None)]
    )
    written = (folder / REPORT).read_text(encoding="utf-8")
    (folder / REPORT).write_text(
        written.replace('"before": null', f'"before": {before}'), encoding="utf-8"
    )
    with pytest.raises(ValueError, match=r"no readable report\.json"):
        kept(folder)


def test_a_picture_that_names_no_size_leaves_its_pages(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        {"s/a.png": b"\x89PNG\r\n\x1a\n" + bytes(40)},
        [Picture("s/a.png", "changed", None, (660, 788))],
    )
    assert resized(kept(folder), folder / "files") == {}
    # Without a picture of another size, git isn't even asked.
    assert corrected_pages(tmp_path / "nowhere", {}, "o/r") == []


def test_the_bot_follows_no_link_to_a_page(tmp_path: Path) -> None:
    root = repository_with_pages(tmp_path)
    try:
        os.symlink("index.md", root / "docs/link.md")
    except OSError:
        pytest.skip("this system makes no symbolic links")
    git_in(root, "add", "docs/link.md")
    pages = corrected_pages(root, {"s/a.png": ((660, 788), (660, 878))}, "o/r")
    assert "docs/link.md" not in [page.path for page in pages]


def test_a_page_that_a_sparse_checkout_leaves_out_stays(tmp_path: Path) -> None:
    root = repository_with_pages(tmp_path)
    (root / "docs/index.md").unlink()
    pages = corrected_pages(root, {"s/a.png": ((660, 788), (660, 878))}, "o/r")
    assert "docs/index.md" not in [page.path for page in pages]


def test_large_pages_go_in_parts_of_their_own(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, {"s/a.png": png()}, [Picture("s/a.png", "new")])
    pages = [Page("docs/a.md", b"a" * 3000, ()), Page("docs/b.md", b"b" * 3000, ())]
    assert [[c.path for c in part] for part in parts(folder, pages=pages)] == [
        ["s/a.png", "docs/a.md", "docs/b.md"]
    ]
    assert [[c.path for c in part] for part in parts(folder, 5000, pages)] == [
        ["s/a.png", "docs/a.md"],
        ["docs/b.md"],
    ]


def test_the_description_names_the_corrected_sizes(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path, {"s/a.png": png()}, [Picture("s/a.png", "changed", None, (1, 1))]
    )
    assert corrections([]) == ""
    assert "the width and the height" not in report(folder, SHA, RUN)
    pages = [
        Page(
            "docs/index.md",
            b"",
            (
                Correction("s/a.png", (660, 788), (660, 878)),
                Correction("s/a.png", (330, 394), (330, 439)),
            ),
        ),
    ]
    text = report(folder, SHA, RUN, pages=pages)
    assert (
        "| Page | Picture | Named | Now |\n"
        "| --- | --- | ---: | ---: |\n"
        "| `docs/index.md` | `s/a.png` | 660 x 788 | 660 x 878 |\n"
        "| `docs/index.md` | `s/a.png` | 330 x 394 | 330 x 439 |\n"
    ) in text
    assert text.index("look different") < text.index("the width and the height")
    assert text.index("the width and the height") < text.index("merges itself")


@pytest.mark.parametrize(
    ("origin", "found"),
    [
        ("https://github.com/o/r", "o/r"),
        ("https://github.com/o/r.git", "o/r"),
        ("https://github.com/o/r/", "o/r"),
        ("git@github.com:o/r.git", "o/r"),
        ("ssh://git@github.com/o/r.git", "o/r"),
        ("https://example.com/o/r.git", ""),
        ("", ""),
    ],
)
def test_the_repository_of_the_remote(tmp_path: Path, origin: str, found: str) -> None:
    root = repository(tmp_path / "repository", {"a.txt": b"a\n"})
    if origin:
        git_in(root, "remote", "add", "origin", origin)
    assert repository_of(root) == found


def test_the_commands_correct_the_sizes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository_with_pages(tmp_path)
    folder = tmp_path / "kept"
    assert main(["screenshots", "keep", str(folder)], root=root) == 0
    capsys.readouterr()
    git_in(root, "checkout", "--", ".")

    # The bot names the repository, and the size of a part counts the pages.
    assert main(["--repo", "o/r", "screenshots", "parts", str(folder)], root=root) == 0
    assert capsys.readouterr().out == "1\n"
    # Whether main changed a picture or a page of the pull request meanwhile, from
    # GitHub's comparison, which the bot keeps in a file.
    compared = tmp_path / "compared.json"
    ask = ["--repo", "o/r", "screenshots", "overtaken", str(folder)]
    ask += ["--compared", str(compared)]
    compared.write_text(
        json.dumps({"behind_by": 0, "files": changes("docs/index.md")}),
        encoding="utf-8",
    )
    assert main(ask, root=root) == 0
    assert "`main` changed `docs/index.md` since" in capsys.readouterr().out
    compared.write_text(
        json.dumps({"behind_by": 0, "files": changes("README.md")}), encoding="utf-8"
    )
    assert main([*ask, "--base", "trunk"], root=root) == 3
    assert capsys.readouterr().out.startswith("`trunk` changed none of the files")
    commit = ["--repo", "o/r", "screenshots", "commit", str(folder), "--branch", "b"]
    assert main([*commit, "--head", SHA, "--headline", "h"], root=root) == 0
    additions = json.loads(capsys.readouterr().out)["variables"]["input"][
        "fileChanges"
    ]["additions"]
    assert "docs/index.md" in [addition["path"] for addition in additions]
    show = ["screenshots", "report", str(folder), "--sha", SHA, "--run", RUN]
    assert main(["--repo", "o/r", *show], root=root) == 0
    assert "| `docs/index.md` | `s/a.png` | 660 x 788 | 660 x 878 |" in (
        capsys.readouterr().out
    )
    # Without --repo, the remote names it.
    git_in(root, "remote", "add", "origin", "https://github.com/o/r.git")
    assert main(show, root=root) == 0
    assert "| `docs/index.md` | `s/a.png` |" in capsys.readouterr().out
    # The command changes no file of the job.
    assert git_in(root, "status", "--porcelain") == ""


def test_restore_corrects_the_pages_on_your_machine(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository_with_pages(tmp_path)
    git_in(root, "remote", "add", "origin", "git@github.com:o/r.git")
    assert main(["screenshots", "restore"], root=root) == 0
    out = capsys.readouterr().out
    assert "| `docs/index.md` | `s/a.png` | 660 x 788 | 660 x 878 |" in out
    assert (
        b'only-light){ width="660" height="878" }'
        in (root / "docs/index.md").read_bytes()
    )
    # A second run finds them correct, so it says nothing of them.
    assert main(["screenshots", "restore"], root=root) == 0
    assert "| Page |" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["screenshot-bot.yml", "docs-pictures.yml"])
def test_a_picture_bot_checks_out_its_tool_and_pages_without_pictures(
    tmp_path: Path, name: str
) -> None:
    # The job with the release app needs the Markdown and no picture of main; git
    # itself shows what the patterns of the job leave in the work tree.
    workflow = load_yaml(
        (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["pull-request"]
    checkout = next(
        step["with"]
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["persist-credentials"] is False
    assert checkout["sparse-checkout-cone-mode"] is False
    files = {
        path: b"x\n"
        for path in (
            "README.md",
            "README.de.md",
            "CHANGELOG.md",
            "blueprint.py",
            "blueprint/screenshots.py",
            "docs/index.md",
            "docs/deep/er/page.de.md",
            "docs/images/a.png",
            "docs/images/deep/a.webp",
            "screenshots/a.png",
            "screenshots/notes.md",
            "src/secret.py",
            ".github/workflows/ci.yml",
        )
    }
    root = repository(tmp_path / "repository", files)
    git_in(
        root,
        "sparse-checkout",
        "set",
        "--no-cone",
        *checkout["sparse-checkout"].split(),
    )
    present = {path for path in files if (root / path).is_file()}
    assert present == {
        "README.md",
        "README.de.md",
        "CHANGELOG.md",
        "blueprint.py",
        "blueprint/screenshots.py",
        "docs/index.md",
        "docs/deep/er/page.de.md",
    }
    # Each command of the bot reads the same pages, for the same repository.
    script = "\n".join(step.get("run", "") for step in job["steps"])
    for command in ("parts", "commit", "report"):
        assert f'--repo "$GH_REPO" screenshots {command} "$kept"' in script


def test_the_tool_of_a_repository_is_in_the_checkout_of_the_screenshot_bot(
    tmp_path: Path,
) -> None:
    workflow = load_yaml(
        (ROOT / ".github/workflows/screenshot-bot.yml").read_text(encoding="utf-8")
    )
    checkout = next(
        step["with"]
        for step in workflow["jobs"]["pull-request"]["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    )
    files = {
        path: b"x\n"
        for path in (
            ".github/blueprint.py",
            ".github/blueprint/screenshots.py",
            ".github/other.yml",
        )
    }
    root = repository(tmp_path / "repository", files)
    git_in(
        root,
        "sparse-checkout",
        "set",
        "--no-cone",
        *checkout["sparse-checkout"].split(),
    )
    assert {path for path in files if (root / path).is_file()} == {
        ".github/blueprint.py",
        ".github/blueprint/screenshots.py",
    }


# What the bot says


def test_the_listing_shows_each_picture_with_its_change() -> None:
    found = Kept(
        (
            Picture("docs/a.png", "changed", 0.25),
            Picture("docs/b.png", "new"),
            Picture("docs/c.png", "deleted"),
        )
    )
    assert listing(found) == (
        "| Picture | Change | Pixels changed |\n"
        "| --- | --- | ---: |\n"
        "| `docs/a.png` | changed | 25.00 % |\n"
        "| `docs/b.png` | new |  |\n"
        "| `docs/c.png` | deleted |  |\n"
    )
    # An animation names the frame that its comparison shows, a still picture none.
    compared_ones = Kept(
        (
            compared_picture("docs/a.webp", 0.0066, frame=12, frames=25),
            compared_picture("docs/b.png", 0.5),
        )
    )
    assert listing(compared_ones).endswith(
        "| `docs/a.webp` | changed, most in frame 12 of 25 | 0.66 % |\n"
        "| `docs/b.png` | changed | 50.00 % |\n"
    )


def test_the_summary_says_what_keep_found() -> None:
    assert (
        summary(Kept(())) == "Every picture looks as committed, so no file changes.\n"
    )
    text = summary(Kept((Picture("docs/a.png", "new"),), ("README.md",)))
    assert text.startswith("These pictures look different:\n\n| Picture |")
    assert "diff/" not in text
    drawn = Kept((Picture("docs/a.png", "changed", 0.5, diff="diff/docs/a.png"),))
    assert drawn_differences(drawn) in summary(drawn)
    assert drawn_differences(drawn).startswith(
        "The artifact of the run also holds, for each of them that kept its size and "
        "frames, in `comparison/` the place of the change before and after"
    )
    assert drawn_differences(Kept(())) == ""
    assert text.endswith(
        "\nThe script changed other files too, which the bot leaves out, because it "
        "takes only pictures from the script, and the files that "
        "`.github/screenshots.toml` names: `README.md`.\n"
    )


def test_a_name_that_the_script_gave_a_file_stays_a_name() -> None:
    text = summary(Kept((), ("a`\n\nFixes #1.md", "notes.txt")))
    assert text.endswith("names: `a'`, `notes.txt`.\n")
    assert "Fixes" not in text


def test_a_picture_left_out_for_its_name_says_so() -> None:
    pictures = ("docs/icon@2x.png", "docs/two words.WEBP")
    alone = summary(Kept((), pictures))
    assert alone == (
        "Every picture looks as committed, so no file changes.\n\n"
        "The bot leaves out these pictures of the script for their names: it takes "
        "only a path of letters, digits, dots, underscores and hyphens, so rename "
        "them in the script: `docs/icon@2x.png`, `docs/two words.WEBP`.\n"
    )
    both = summary(Kept((), (*pictures, "docs/a.svg", ".github/workflows/x.png")))
    assert both == alone + (
        "\nThe script changed other files too, which the bot leaves out, because it "
        "takes only pictures from the script, and the files that "
        "`.github/screenshots.toml` names: `docs/a.svg`, `.github/workflows/x.png`.\n"
    )


def test_the_description_of_the_pull_request(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        {"docs/a.png": png(), ".github/social-preview.png": png()},
        [
            Picture(".github/social-preview.png", "changed", 1.0),
            Picture("docs/a.png", "new"),
        ],
    )
    text = report(folder, SHA, RUN)
    assert text.startswith(
        f"`bash scripts/screenshots.sh` rendered the pictures of `main` anew, on {SHA}"
    )
    assert "| `.github/social-preview.png` | changed | 100 % |" in text
    assert "upload it under **Settings → General → Social preview**" in text
    # A private repository shows no social preview, and its look asks for nothing.
    assert "the bot-health bot of a public repository keeps the issue" in text
    assert "leaves out" not in text
    assert "diff/" not in text
    assert text.endswith(f"keeps the pictures for three days: {RUN}\n")
    drawn = folder_with(
        tmp_path,
        {"docs/a.png": png()},
        [Picture("docs/a.png", "changed", 0.5, diff="diff/docs/a.png")],
        name="drawn",
        drawn={"diff/docs/a.png": png()},
    )
    assert "| `docs/a.png` | changed | 50.00 % |\n\nThe artifact of the run also " in (
        report(drawn, SHA, RUN)
    )
    assert report(folder, SHA, RUN, Path("scripts/docs-pictures.sh")).startswith(
        "`bash scripts/docs-pictures.sh` rendered"
    )


def test_the_description_names_ten_other_files_at_most(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path, {"docs/a.png": png()}, [Picture("docs/a.png", "new")]
    )
    data = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    data["ignored"] = [f"notes/{number}.md" for number in range(12)]
    (folder / REPORT).write_text(json.dumps(data), encoding="utf-8")
    text = report(folder, SHA, RUN)
    assert "`notes/9.md` and 2 more.\n" in text
    assert "upload it" not in text


# The settings: shards, files besides pictures and hosts


def settings_in(tmp_path: Path, text: str | bytes) -> Path:
    """A checkout whose .github/screenshots.toml holds text."""
    file = tmp_path / ".github/screenshots.toml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text if isinstance(text, bytes) else text.encode())
    return tmp_path


def test_without_settings_one_job_renders_every_picture(tmp_path: Path) -> None:
    # One job, named all, whose script renders every picture, and Harden-Runner only
    # records the traffic, as before the settings.
    assert settings(tmp_path) == Settings()
    assert plan(Settings()) == (
        'shards=[{"shard":"","id":"all"}]\npolicy=audit\nhosts=\nskip_wait=\n'
        f"timeout_minutes={MOST_MINUTES}\nfailure_folder=\n"
    )
    # A file of comments alone sets nothing either.
    assert settings(settings_in(tmp_path, "# Nothing yet\n")) == Settings()


def test_the_settings_name_shards_files_and_hosts(tmp_path: Path) -> None:
    root = settings_in(
        tmp_path,
        "# HomeDarts for Autodarts\n"
        'shards = ["en-1", "en-2", "de.1", "timeline_2"]\n'
        'files = ["docs/demo/timeline.json"]\n'
        'hosts = ["ghcr.io:443", "*.data.mcr.microsoft.com:443", "apt.example:80"]\n',
    )
    found = settings(root)
    assert found == Settings(
        ("en-1", "en-2", "de.1", "timeline_2"),
        ("docs/demo/timeline.json",),
        ("ghcr.io:443", "*.data.mcr.microsoft.com:443", "apt.example:80"),
    )
    lines = plan(found).splitlines()
    assert json.loads(lines[0].removeprefix("shards=")) == [
        {"shard": "en-1", "id": "en-1"},
        {"shard": "en-2", "id": "en-2"},
        {"shard": "de.1", "id": "de.1"},
        {"shard": "timeline_2", "id": "timeline_2"},
    ]
    # Hosts turn the block on, for every host but these and those of the jobs; the
    # script gets the most time that the settings may give, which ends before the
    # job does, so that a hung render fails its step and keeps its folder, and a failed render keeps nothing.
    assert lines[1:] == [
        "policy=block",
        "hosts=ghcr.io:443 *.data.mcr.microsoft.com:443 apt.example:80",
        "skip_wait=",
        f"timeout_minutes={MOST_MINUTES}",
        "failure_folder=",
    ]
    assert settings(root, Path("other.toml")) == Settings()


def test_the_settings_skip_hosts_limit_the_script_and_keep_a_failure(
    tmp_path: Path,
) -> None:
    root = settings_in(
        tmp_path,
        'hosts = ["ghcr.io:443", "launchpad.net:443", "launchpadlibrarian.net:443"]\n'
        'skip_wait = ["launchpad.net:443"]\n'
        "timeout_minutes = 21\n"
        'failure_folder = "tests/e2e/artifacts"\n',
    )
    found = settings(root)
    assert found == Settings(
        hosts=("ghcr.io:443", "launchpad.net:443", "launchpadlibrarian.net:443"),
        skip_wait=("launchpad.net:443",),
        timeout_minutes=21,
        failure_folder="tests/e2e/artifacts",
    )
    # The jobs still allow the host that they don't wait for.
    assert plan(found).splitlines()[2:] == [
        "hosts=ghcr.io:443 launchpad.net:443 launchpadlibrarian.net:443",
        "skip_wait=launchpad.net:443",
        "timeout_minutes=21",
        "failure_folder=tests/e2e/artifacts",
    ]
    # From a minute up to the longest that leaves the steps after the script their
    # time, and a folder at the top of the repository as well.
    for minutes in (1, MOST_MINUTES):
        root = settings_in(
            tmp_path, f'timeout_minutes = {minutes}\nfailure_folder = "logs"\n'
        )
        assert settings(root) == Settings(
            timeout_minutes=minutes, failure_folder="logs"
        )
    assert settings(settings_in(tmp_path, 'failure_folder = ""\n')) == Settings()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("shards = [", r"\.github/screenshots\.toml is no TOML that the bot can read"),
        (b'shards = ["\xff"]\n', r"is no TOML that the bot can read"),
        (
            "host = []\n",
            r"sets host, which the bot doesn't know; it knows shards, files, hosts, "
            r"skip_wait, timeout_minutes and failure_folder\.",
        ),
        ('shards = "en"\n', r"shards is a list of strings"),
        ("files = [1]\n", r"files is a list of strings"),
        ('shards = ["en", "de", "en"]\n', r"shards names en twice"),
        ('shards = ["-en"]\n', r"the shard '-en' is no plain name"),
        ('shards = ["a/b"]\n', r"the shard 'a/b' is no plain name"),
        (f'shards = ["{"x" * 65}"]\n', r"is no plain name"),
        (
            "shards = [" + ", ".join(f'"s{n}"' for n in range(257)) + "]\n",
            r"names 257 shards, more than the 256 jobs",
        ),
        ('files = ["../x.json"]\n', r"the file '\.\./x\.json' is no path of plain"),
        ('files = ["docs/a b.json"]\n', r"is no path of plain names"),
        ('files = [".github/data.json"]\n', r"is in \.git or \.github"),
        ('files = [".git/config"]\n', r"is in \.git or \.github"),
        ('files = ["docs/a.PNG"]\n', r"is a picture, which the bot takes anyway"),
        ('hosts = ["ghcr.io"]\n', r"the host 'ghcr\.io' is no host and port"),
        ('hosts = ["GHCR.io:443"]\n', r"is no host and port"),
        ('hosts = ["localhost:443"]\n', r"is no host and port"),
        ('hosts = ["ghcr.io:0"]\n', r"is no host and port"),
        ('hosts = ["ghcr.io:65536"]\n', r"is no host and port"),
        ('hosts = ["ghcr.io:443 evil.example:443"]\n', r"is no host and port"),
        ('hosts = ["-ghcr.io:443"]\n', r"is no host and port"),
        # The jobs leave out of their wait only a host that the settings allow.
        ('skip_wait = "ghcr.io:443"\n', r"skip_wait is a list of strings"),
        (
            'hosts = ["ghcr.io:443"]\nskip_wait = ["ghcr.io:80"]\n',
            r"skip_wait names 'ghcr\.io:80', which hosts doesn't name",
        ),
        ('skip_wait = ["pypi.org:443"]\n', r"which hosts doesn't name"),
        (
            'hosts = ["ghcr.io:443"]\nskip_wait = ["ghcr.io:443", "ghcr.io:443"]\n',
            r"skip_wait names ghcr\.io:443 twice",
        ),
        ('timeout_minutes = "21"\n', r"timeout_minutes is a whole number of minutes"),
        ("timeout_minutes = 21.5\n", r"timeout_minutes is a whole number of minutes"),
        ("timeout_minutes = true\n", r"timeout_minutes is a whole number of minutes"),
        ("timeout_minutes = 0\n", r"timeout_minutes is 0, but the script may take"),
        ("timeout_minutes = -5\n", r"from 1 to 45 minutes"),
        (
            f"timeout_minutes = {MOST_MINUTES + 1}\n",
            rf"timeout_minutes is {MOST_MINUTES + 1}, .* in the job of {JOB_MINUTES}",
        ),
        ('failure_folder = ["logs"]\n', r"failure_folder is a string"),
        ('failure_folder = "../logs"\n', r"the failure_folder '\.\./logs' is no path"),
        ('failure_folder = "/tmp/logs"\n', r"is no path of plain names"),
        ('failure_folder = "tests/e2e/artifacts/"\n', r"is no path of plain names"),
        ('failure_folder = "."\n', r"is no path of plain names"),
        ('failure_folder = "logs/*"\n', r"is no path of plain names"),
        ('failure_folder = "a\\nb"\n', r"is no path of plain names"),
        ('failure_folder = ".git"\n', r"repository outside \.git"),
        ('failure_folder = ".git/logs"\n', r"repository outside \.git"),
    ],
)
def test_the_bot_refuses_settings_it_cant_take(
    tmp_path: Path, text: str | bytes, message: str
) -> None:
    # A typo never drops a host, a shard or a file without a word: the run fails and
    # says what is wrong.
    with pytest.raises(ValueError, match=message):
        settings(settings_in(tmp_path, text))


def test_a_shard_may_be_as_long_as_a_name_of_github_allows(tmp_path: Path) -> None:
    longest = "x" * 64
    root = settings_in(tmp_path, f'shards = ["{longest}"]\nhosts = ["a.b:65535"]\n')
    assert settings(root).shards == (longest,)


# Files besides pictures


TIMELINE = "docs/demo/timeline.json"


def test_keep_takes_the_files_that_the_settings_name(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "README.md": b"# Demo\n",
            TIMELINE: b'{"games": 1}\n',
            "docs/demo/gone.json": b"{}\n",
            "docs/demo/other.json": b"{}\n",
            "docs/images/a.png": png(),
        },
    )
    write(
        root,
        {
            TIMELINE: b'{"games": 2}\n',
            "docs/demo/new.json": b"[]\n",
            # Not named: left out, as before.
            "docs/demo/other.json": b'{"x": 1}\n',
            "docs/images/a.png": png(changed=1),
        },
    )
    (root / "docs/demo/gone.json").unlink()
    files = (TIMELINE, "docs/demo/new.json", "docs/demo/gone.json")
    folder = tmp_path / "kept"
    found = keep(root, folder, files)

    assert found == Kept(
        (
            Picture("docs/demo/gone.json", "deleted", kind="file"),
            Picture("docs/demo/new.json", "new", kind="file"),
            Picture(TIMELINE, "changed", kind="file"),
            compared_picture("docs/images/a.png", 0.25, all_over=True),
        ),
        ("docs/demo/other.json",),
    )
    assert (folder / "files" / TIMELINE).read_bytes() == b'{"games": 2}\n'
    assert (folder / "deleted.txt").read_text(encoding="utf-8") == (
        "docs/demo/gone.json\n"
    )
    # The job that commits takes them only as main names them.
    assert kept(folder, files) == found
    with pytest.raises(
        ValueError,
        match=r"hold docs/demo/new\.json, which is no picture and no file that "
        r"\.github/screenshots\.toml names",
    ):
        kept(folder)
    # A file whose bytes are the same never shows in git's status, so it stays.
    assert keep(root, None, (TIMELINE, "README.md")).pictures[-1].path == (
        "docs/images/a.png"
    )


def test_keep_fails_on_a_named_file_that_is_no_text(tmp_path: Path) -> None:
    root = repository(tmp_path / "repository", {"README.md": b"# Demo\n"})
    write(root, {TIMELINE: b"\xff\xfe binary"})
    with pytest.raises(
        ValueError, match=r"wrote docs/demo/timeline\.json, which .* no text in UTF-8"
    ):
        keep(root, tmp_path / "kept", (TIMELINE,))


@pytest.mark.parametrize(
    ("stored", "pictures", "files", "message"),
    [
        (
            {TIMELINE: b"\xff\xfe"},
            [Picture(TIMELINE, "changed")],
            (TIMELINE,),
            r"hold docs/demo/timeline\.json, which is no text in UTF-8",
        ),
        (
            {},
            [Picture(TIMELINE, "deleted")],
            (),
            r"would delete docs/demo/timeline\.json, which is no picture and no file",
        ),
        # A list that names a file the settings refuse, as a run can't pass it.
        (
            {".github/data.json": b"{}"},
            [Picture(".github/data.json", "new")],
            (".github/data.json",),
            r"hold \.github/data\.json, which is no picture and no file",
        ),
    ],
)
def test_the_bot_takes_a_file_only_as_text_and_as_main_names_it(
    tmp_path: Path,
    stored: dict[str, bytes],
    pictures: list[Picture],
    files: tuple[str, ...],
    message: str,
) -> None:
    folder = folder_with(tmp_path, stored, pictures)
    with pytest.raises(ValueError, match=message):
        kept(folder, files)


def test_the_kind_of_each_change_comes_from_its_path(tmp_path: Path) -> None:
    # A report that gives a file a size changes no page: the size of a file besides
    # pictures is none.
    folder = folder_with(
        tmp_path,
        {TIMELINE: b"{}\n", "docs/a.png": png(size=(8, 2))},
        [Picture(TIMELINE, "changed", 0.5, (4, 1)), Picture("docs/a.png", "new")],
    )
    found = kept(folder, (TIMELINE,))
    assert [picture.kind for picture in found.pictures] == ["file", "picture"]
    assert resized(found, folder / "files") == {}
    request = commit_request(folder, "o/r", "b", SHA, "h", "", files=(TIMELINE,))
    additions = request["variables"]["input"]["fileChanges"]["additions"]
    assert [addition["path"] for addition in additions] == [TIMELINE, "docs/a.png"]
    assert written(folder, files=(TIMELINE,)) == [TIMELINE, "docs/a.png"]
    assert len(parts(folder, files=(TIMELINE,))) == 1


def test_the_summary_and_the_description_name_the_files(tmp_path: Path) -> None:
    table = (
        "These files that `.github/screenshots.toml` names besides pictures changed:"
        "\n\n| File | Change |\n| --- | --- |\n"
        "| `docs/demo/timeline.json` | changed |\n"
    )
    only = Kept((Picture(TIMELINE, "changed", kind="file"),))
    assert (
        listing(only) == "| Picture | Change | Pixels changed |\n| --- | --- | ---: |\n"
    )
    assert summary(only) == f"Every picture looks as committed.\n\n{table}"
    both = Kept((Picture("docs/a.png", "new"), *only.pictures))
    assert summary(both) == (
        "These pictures look different:\n\n| Picture | Change | Pixels changed |\n"
        f"| --- | --- | ---: |\n| `docs/a.png` | new |  |\n\n{table}"
    )
    folder = folder_with(
        tmp_path, {TIMELINE: b"{}\n"}, [Picture(TIMELINE, "changed")], name="files"
    )
    text = report(folder, SHA, RUN, files=(TIMELINE,))
    assert text.startswith(
        f"`bash scripts/screenshots.sh` rendered the pictures of `main` anew, on {SHA}"
        f", and every picture looks as committed.\n\n{table}\nA picture whose pixels"
    )
    folder = folder_with(
        tmp_path,
        {TIMELINE: b"{}\n", "docs/a.png": png()},
        [Picture("docs/a.png", "new"), Picture(TIMELINE, "changed")],
        name="both",
    )
    text = report(folder, SHA, RUN, files=(TIMELINE,))
    assert ", and these look different:\n\n| Picture |" in text
    assert f"| `docs/a.png` | new |  |\n\n{table}" in text


# Shards


# A picture whose pixels differ only below the threshold of sight, as keep names it.
FAINT = Picture(
    "docs/images/en/faint.png",
    "changed",
    0.5,
    pixels=4,
    box=(0, 0, 4, 1),
    seen=False,
)


def test_collect_puts_the_shards_together(tmp_path: Path) -> None:
    english = folder_with(
        tmp_path / "shards",
        {"docs/images/en/a.png": png(changed=1)},
        [
            compared_picture("docs/images/en/a.png", 0.25, (4, 2), 3, 7),
            Picture("docs/images/en/old.png", "deleted"),
        ],
        name="screenshots-en",
        ignored=("README.md",),
        drawn={
            EN_DIFFERENCE: png(color=(*RED, 255)),
            EN_COMPARISON: png(color=(*RED, 128)),
        },
        unseen=(FAINT,),
    )
    german = folder_with(
        tmp_path / "shards",
        {"docs/images/de/a.png": png(), TIMELINE: b"{}\n"},
        [Picture(TIMELINE, "changed"), Picture("docs/images/de/a.png", "new")],
        name="screenshots-de",
        ignored=("README.md", "notes.txt"),
    )
    folder = tmp_path / "screenshots"
    found = collect(folder, [english, german], (TIMELINE,))

    assert found == Kept(
        (
            Picture(TIMELINE, "changed", kind="file"),
            Picture("docs/images/de/a.png", "new"),
            compared_picture("docs/images/en/a.png", 0.25, (4, 2), 3, 7),
            Picture("docs/images/en/old.png", "deleted"),
        ),
        ("README.md", "notes.txt"),
        (FAINT,),
    )
    # As one run of keep over every picture would have left it, and checked alike.
    assert kept(folder, (TIMELINE,)) == found
    assert (folder / "files/docs/images/en/a.png").read_bytes() == png(changed=1)
    assert (folder / EN_DIFFERENCE).read_bytes() == png(color=(*RED, 255))
    assert (folder / EN_COMPARISON).read_bytes() == png(color=(*RED, 128))
    assert (folder / "files" / TIMELINE).read_bytes() == b"{}\n"
    assert (folder / "deleted.txt").read_text(encoding="utf-8") == (
        "docs/images/en/old.png\n"
    )
    report_of = json.loads((folder / REPORT).read_text(encoding="utf-8"))
    assert report_of["ignored"] == ["README.md", "notes.txt"]
    assert report_of["pictures"][2] == {
        "path": "docs/images/en/a.png",
        "status": "changed",
        "share": 0.25,
        "before": [4, 2],
        "diff": EN_DIFFERENCE,
        "comparison": EN_COMPARISON,
        "frame": 3,
        "frames": 7,
        "pixels": 1,
        "box": [0, 0, 1, 1],
        "seen": True,
        "all_over": False,
    }
    assert report_of["unseen"] == [
        {
            "path": "docs/images/en/faint.png",
            "share": 0.5,
            "pixels": 4,
            "box": [0, 0, 4, 1],
            "seen": False,
        }
    ]
    assert report_of["pictures"][1]["diff"] is None
    assert report_of["pictures"][1]["comparison"] is None


def test_each_picture_belongs_to_one_shard(tmp_path: Path) -> None:
    one = folder_with(
        tmp_path, {"docs/a.png": png()}, [Picture("docs/a.png", "new")], name="one"
    )
    two = folder_with(tmp_path, {}, [Picture("docs/a.png", "deleted")], name="two")
    with pytest.raises(
        ValueError,
        match=r"The shards one and two both changed docs/a\.png, which only one",
    ):
        collect(tmp_path / "screenshots", [one, two])
    assert not (tmp_path / "screenshots").exists()


def test_collect_checks_each_shard(tmp_path: Path) -> None:
    # A shard runs the script of the project, so its folder is data to check, as the
    # job with the release app checks it.
    shard = folder_with(
        tmp_path, {"docs/index.md": b"# Hi\n"}, [Picture("docs/index.md", "new")]
    )
    with pytest.raises(ValueError, match=r"hold docs/index\.md, which is no picture"):
        collect(tmp_path / "screenshots", [shard])


def test_collect_leaves_the_folder_away_when_no_shard_kept_anything(
    tmp_path: Path,
) -> None:
    assert collect(tmp_path / "screenshots", []) == Kept((), ())
    assert not (tmp_path / "screenshots").exists()


# The commands


def test_the_commands_of_the_screenshot_bot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = rendered(tmp_path)
    assert main(["screenshots", "due"], root=root) == 1
    assert "no `scripts/screenshots.sh`" in capsys.readouterr().out
    (root / "scripts").mkdir()
    (root / "scripts/screenshots.sh").write_text(
        "#!/usr/bin/env bash\n", encoding="utf-8"
    )
    assert main(["screenshots", "due"], root=root) == 0
    assert "renders the pictures" in capsys.readouterr().out
    assert (
        main(["screenshots", "due", "--since", "HEAD", "--until", "HEAD"], root=root)
        == 1
    )
    capsys.readouterr()
    (root / "scripts/screenshots.sh").unlink()

    folder = tmp_path / "kept"
    assert main(["screenshots", "keep", str(folder)], root=root) == 0
    assert capsys.readouterr().out.startswith("These pictures look different:")
    assert main(["screenshots", "restore"], root=root) == 0
    restored = capsys.readouterr().out
    assert "| `docs/images/other.png` | changed all over | 25.00 % |" in restored
    # Without Pillow, the command names what installs it.
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(sys.modules, "PIL", None)
        assert main(["screenshots", "restore"], root=root) == 2
        assert (
            "screenshots restore needs PIL: python3 -m pip install --require-hashes"
            " -r stacks/screenshots/requirements.txt"
        ) in capsys.readouterr().err
        (root / ".github").mkdir()
        (root / ".github/screenshots-requirements.txt").write_text(
            "pillow\n", encoding="utf-8"
        )
        assert main(["screenshots", "keep", str(folder)], root=root) == 2
        assert (
            "screenshots keep needs PIL: python3 -m pip install --require-hashes"
            " -r .github/screenshots-requirements.txt"
        ) in capsys.readouterr().err
        shutil.rmtree(root / ".github")
    assert main(["screenshots", "parts", str(folder)], root=root) == 0
    assert capsys.readouterr().out == "1\n"

    assert (
        main(
            [
                "screenshots",
                "commit",
                str(folder),
                "--branch",
                "b",
                "--head",
                SHA,
                "--headline",
                "h",
            ],
            root=root,
        )
        == 2
    )
    assert "needs --repo" in capsys.readouterr().err
    arguments = ["--repo", "o/r", "screenshots", "commit", str(folder), "--branch", "b"]
    assert (
        main([*arguments, "--head", SHA, "--headline", "h", "--part", "1"], root=root)
        == 0
    )
    request = json.loads(capsys.readouterr().out)
    assert request["variables"]["input"]["fileChanges"]["deletions"] == [
        {"path": "docs/images/gone.png"}
    ]
    assert (
        main([*arguments, "--head", SHA, "--headline", "h", "--part", "2"], root=root)
        == 2
    )
    assert "have no part 2, of 1" in capsys.readouterr().err

    assert (
        main(
            ["screenshots", "report", str(folder), "--sha", SHA, "--run", RUN],
            root=root,
        )
        == 0
    )
    assert capsys.readouterr().out.startswith("`bash scripts/screenshots.sh` rendered")
    assert (
        main(
            [
                "screenshots",
                "report",
                str(tmp_path / "none"),
                "--sha",
                SHA,
                "--run",
                RUN,
            ],
            root=root,
        )
        == 2
    )
    assert "no readable report.json" in capsys.readouterr().err


def test_the_commands_of_the_settings_and_the_shards(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(
        tmp_path / "repository",
        {"README.md": b"# Demo\n", TIMELINE: b"{}\n", "docs/a.png": png()},
    )
    assert main(["screenshots", "plan"], root=root) == 0
    assert capsys.readouterr().out == (
        'shards=[{"shard":"","id":"all"}]\npolicy=audit\nhosts=\nskip_wait=\n'
        f"timeout_minutes={MOST_MINUTES}\nfailure_folder=\n"
    )
    settings_in(
        root,
        f'shards = ["en"]\nfiles = ["{TIMELINE}"]\nhosts = ["ghcr.io:443"]\n',
    )
    assert main(["screenshots", "plan"], root=root) == 0
    assert capsys.readouterr().out == (
        'shards=[{"shard":"en","id":"en"}]\npolicy=block\nhosts=ghcr.io:443\n'
        f"skip_wait=\ntimeout_minutes={MOST_MINUTES}\nfailure_folder=\n"
    )
    # The shard's keep takes the file that the settings name.
    write(root, {TIMELINE: b'{"games": 2}\n', "docs/a.png": png(changed=1)})
    shard = tmp_path / "shards/screenshots-en"
    assert main(["screenshots", "keep", str(shard)], root=root) == 0
    assert "| `docs/demo/timeline.json` | changed |" in capsys.readouterr().out
    # The job collect puts the shards together, and the job with the release app
    # takes the file by the settings of its checkout.
    folder = tmp_path / "screenshots"
    assert main(["screenshots", "collect", str(folder), str(shard)], root=root) == 0
    assert capsys.readouterr().out.startswith("These pictures look different:")
    assert main(["screenshots", "collect", str(tmp_path / "none")], root=root) == 0
    assert capsys.readouterr().out == (
        "Every picture looks as committed, so no file changes.\n"
    )
    arguments = ["--repo", "o/r", "screenshots", "commit", str(folder), "--branch", "b"]
    assert main([*arguments, "--head", SHA, "--headline", "h"], root=root) == 0
    request = json.loads(capsys.readouterr().out)
    assert [
        addition["path"]
        for addition in request["variables"]["input"]["fileChanges"]["additions"]
    ] == ["docs/a.png", TIMELINE]
    assert main(["--repo", "o/r", "screenshots", "parts", str(folder)], root=root) == 0
    assert capsys.readouterr().out == "1\n"
    compared = tmp_path / "compared.json"
    compared.write_text(
        json.dumps({"behind_by": 0, "files": [{"filename": TIMELINE}]}),
        encoding="utf-8",
    )
    overtaken_arguments = ["screenshots", "overtaken", str(folder)]
    assert main([*overtaken_arguments, "--compared", str(compared)], root=root) == 0
    assert "`docs/demo/timeline.json`" in capsys.readouterr().out
    report_arguments = ["screenshots", "report", str(folder), "--sha", SHA]
    assert main([*report_arguments, "--run", RUN], root=root) == 0
    assert "| `docs/demo/timeline.json` | changed |" in capsys.readouterr().out
    # Settings that the bot can't take stop every command that reads them, with
    # what is wrong.
    settings_in(root, 'shard = ["en"]\n')
    assert main(["screenshots", "plan"], root=root) == 2
    assert (
        "blueprint.py: .github/screenshots.toml sets shard, which the bot doesn't know"
    ) in capsys.readouterr().err
    assert main(["screenshots", "restore"], root=root) == 2
    capsys.readouterr()
