import pytest
from pathlib import Path
from subalign.batch import find_video_subtitle_pairs, extract_episode_id, get_synced_output_path


def test_extract_episode_id():
    assert extract_episode_id("Breaking.Bad.S01E05.720p.mkv") == "s01e05"
    assert extract_episode_id("show_1x03.mp4") == "s01e03"
    assert extract_episode_id("Show.S02E01-E02.1080p.mkv") == "s02e01-e02"
    assert extract_episode_id("Show.S02E01-02.1080p.mkv") == "s02e01-e02"
    assert extract_episode_id("Show.02x01-02.1080p.mkv") == "s02e01-e02"
    assert extract_episode_id("Movie.2024.1080p.mkv") is None


def test_get_synced_output_path():
    video = Path("/videos/Inception.2010.mkv")
    sub = Path("/videos/Inception.2010.en.srt")
    out = get_synced_output_path(video, sub)
    assert out.name == "Inception.2010.en[synced].srt"

    # If video already had .en in stem
    video2 = Path("/videos/Inception.2010.en.mkv")
    out2 = get_synced_output_path(video2, sub)
    assert out2.name == "Inception.2010.en[synced].srt"


def test_find_video_subtitle_pairs(tmp_path: Path):
    # Create test files
    (tmp_path / "Series.S01E01.1080p.mkv").touch()
    (tmp_path / "Series.S01E01.en.srt").touch()

    (tmp_path / "Series.S01E02.1080p.mkv").touch()
    (tmp_path / "Series.S01E02.1080p.en.srt").touch()

    (tmp_path / "Movie.2023.mp4").touch()
    (tmp_path / "Movie.2023.srt").touch()

    # Create an already synced file that should be ignored
    (tmp_path / "Series.S01E01.1080p.en[synced].srt").touch()

    # Non-video file
    (tmp_path / "notes.txt").touch()

    pairs = find_video_subtitle_pairs(tmp_path)
    assert len(pairs) == 3

    # Check pair 1
    v1, s1, o1 = pairs[0]
    assert v1.name == "Movie.2023.mp4"
    assert s1.name == "Movie.2023.srt"
    assert o1.name == "Movie.2023.en[synced].srt"

    # Check S01E01
    ep1_pair = [p for p in pairs if "S01E01" in p[0].name][0]
    assert ep1_pair[1].name == "Series.S01E01.en.srt"
    assert ep1_pair[2].name == "Series.S01E01.1080p.en[synced].srt"

    # Check S01E02
    ep2_pair = [p for p in pairs if "S01E02" in p[0].name][0]
    assert ep2_pair[1].name == "Series.S01E02.1080p.en.srt"
    assert ep2_pair[2].name == "Series.S01E02.1080p.en[synced].srt"


def test_turkish_subtitles_matching(tmp_path: Path):
    """Test pairing and output naming when target subtitle language is Turkish."""
    (tmp_path / "Show.S01E01.1080p.mkv").touch()
    (tmp_path / "Show.S01E01.en.srt").touch()
    (tmp_path / "Show.S01E01.tr.srt").touch()

    # When sub_lang="tr", it should pick the .tr.srt file and output .tr[synced].srt
    pairs = find_video_subtitle_pairs(tmp_path, sub_lang="tr")
    assert len(pairs) == 1
    v, s, o = pairs[0]
    assert s.name == "Show.S01E01.tr.srt"
    assert o.name == "Show.S01E01.1080p.tr[synced].srt"
