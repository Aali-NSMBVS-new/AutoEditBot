from pathlib import Path

from autoeditbot.utils.files import human_size, output_name, safe_name, workspace


def test_safe_name_strips_paths_and_specials() -> None:
    assert safe_name("../../etc/pa ss wd.mp3") == "pa_ss_wd.mp3"
    assert safe_name("***") == "input"


def test_human_size() -> None:
    assert human_size(512) == "512.0B"
    assert human_size(1024 * 1024 * 3) == "3.0MB"


def test_output_name() -> None:
    assert output_name("My Song.wav", "trim", ".mp3") == "My_Song_trim.mp3"


def test_workspace_is_removed(tmp_path: Path) -> None:
    with workspace(tmp_path) as directory:
        (directory / "scratch.txt").write_text("x")
        created = directory
    assert not created.exists()
    assert tmp_path.exists()
