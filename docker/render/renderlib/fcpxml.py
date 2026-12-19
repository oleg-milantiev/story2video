"""Генерация FCPXML 1.9 для финального таймлайна."""

import html
from fractions import Fraction
from pathlib import Path

from .media import MediaInfo, as_fraction, probe, probe_audio


def fcpx_time(value: Fraction) -> str:
    """Fraction -> время FCPXML («5s» или «48000/1001s»)."""
    if value.denominator == 1:
        return f"{value.numerator}s"
    return f"{value.numerator}/{value.denominator}s"


def xml_escape(value: str) -> str:
    return html.escape(value, quote=True)


def make_fcpxml(mp4_files: list[Path], durations: list[float],
                starts: list[float], mp3_path: Path, name: str,
                video_duration: Fraction) -> str:
    """Генерирует FCPXML 1.9 из списка файлов, длительностей, смещений и MP3."""

    # FPS берём из первого файла
    first_mp4 = mp4_files[0]
    first_info: MediaInfo = probe(first_mp4)
    fps = first_info.fps
    width = first_info.width - first_info.width % 2
    height = first_info.height - first_info.height % 2

    # Пробиваем MP3
    mp3_dur, mp3_sr = probe_audio(mp3_path)

    assets = []
    ids = {}

    for i, (mp4_path, dur) in enumerate(zip(mp4_files, durations), 1):
        ref = f"r{i}"
        abs_path = mp4_path.resolve()
        dur_frac = as_fraction(dur)
        ids[i] = ref

        assets.append(
            f'        <asset id="{ref}" '
            f'name="{xml_escape(mp4_path.name)}" '
            f'uid="{xml_escape(str(abs_path))}" '
            f'duration="{fcpx_time(dur_frac)}" '
            f'hasVideo="1" '
            f'hasAudio="1">'
            f'<media-rep kind="original-media" '
            f'src="{xml_escape(abs_path.as_uri())}"/>'
            f'</asset>'
        )

    # Добавляем MP3 как аудио-ресурс
    mp3_ref = f"r{len(mp4_files) + 1}"
    mp3_abs = mp3_path.resolve()
    ids[mp3_path] = mp3_ref

    assets.append(
        f'        <asset id="{mp3_ref}" '
        f'name="{xml_escape(mp3_path.name)}" '
        f'uid="{xml_escape(str(mp3_abs))}" '
        f'duration="{fcpx_time(mp3_dur)}" '
        f'hasVideo="0" '
        f'hasAudio="1">'
        f'<media-rep kind="original-media" '
        f'src="{xml_escape(mp3_abs.as_uri())}"/>'
        f'</asset>'
    )

    # Видео-клипы
    video_clips = []
    for i, (mp4_path, dur) in enumerate(zip(mp4_files, durations), 1):
        start_on_timeline = starts[i - 1]
        dur_frac = as_fraction(dur)
        offset_frac = as_fraction(start_on_timeline)

        video_clips.append(
            f'                        <asset-clip '
            f'name="{xml_escape(mp4_path.stem)} [{i:02d}]" '
            f'ref="{ids[i]}" lane="1" '
            f'offset="{fcpx_time(offset_frac)}" '
            f'start="0s" '
            f'duration="{fcpx_time(dur_frac)}" '
            f'enabled="1"/>'
        )

    # Аудио-клип на длину видео (не больше MP3)
    audio_clip_dur = min(video_duration, mp3_dur)
    audio_clip = (
        f'                        <asset-clip '
        f'name="{xml_escape(mp3_path.stem)}" '
        f'ref="{mp3_ref}" lane="-1" '
        f'offset="0s" '
        f'start="0s" '
        f'duration="{fcpx_time(audio_clip_dur)}" '
        f'enabled="1"/>'
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.9">
    <resources>
        <format id="r-format"
                name="FFVideoFormat{width}x{height}"
                frameDuration="{fcpx_time(1 / fps)}"
                width="{width}"
                height="{height}"
                colorSpace="1-1-1 (Rec. 709)"/>
{chr(10).join(assets)}
    </resources>
    <library>
        <event name="{xml_escape(name)}">
            <project name="{xml_escape(name)}">
                <sequence format="r-format"
                          duration="{fcpx_time(video_duration)}"
                          tcStart="0s"
                          tcFormat="NDF"
                          audioLayout="stereo"
                          audioRate="48k">
                    <spine>
                        <gap name="Timeline" offset="0s" duration="{fcpx_time(video_duration)}">
{chr(10).join(video_clips)}
                            {audio_clip}
                        </gap>
                    </spine>
                </sequence>
            </project>
        </event>
    </library>
</fcpxml>
"""
