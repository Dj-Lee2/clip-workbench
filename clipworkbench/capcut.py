"""Editable pyCapCut 0.0.4 drafts with portable, validated local resources.

API/schema references (checked against installed 0.0.4 sources and live tag):
https://github.com/GuanYixuan/pyCapCut/blob/0.0.4/english_readme.md
https://github.com/GuanYixuan/pyCapCut/blob/0.0.4/pycapcut/local_materials.py
https://github.com/GuanYixuan/pyCapCut/blob/0.0.4/pycapcut/draft_folder.py

No flattened output is used as a video material. All track serialization and
schema templates come from the real pinned library. A narrowly scoped material
adapter supplies genuinely probed metadata if native libmediainfo is missing;
it never changes installed packages or monkey-patches global MediaInfo state.
Windows CapCut itself has NOT been exercised by Linux verification.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path, PurePosixPath
import shutil
import time
import uuid
import wave

SCHEMA = "clip-workbench-capcut/1"
COMPATIBILITY_NOTICE = "CapCut 초안은 pyCapCut 0.0.4 기반입니다. Windows CapCut 실제 열기와 화면 일치는 아직 검증하지 않았습니다."


def _library():
    try:
        if importlib.metadata.version("pycapcut") != "0.0.4":
            raise RuntimeError("이 버전은 pyCapCut 0.0.4만 지원합니다. 설치 버전을 확인해 주세요.")
        import pycapcut as cc
        return cc
    except (ImportError, importlib.metadata.PackageNotFoundError):
        raise RuntimeError("편집용 초안을 만들 pyCapCut 0.0.4가 설치되어 있지 않습니다.") from None


def _sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_json(path: Path) -> dict:
    try:
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("초안 정보 파일이 너무 큽니다.")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("초안 정보 형식이 올바르지 않습니다.")
        return data
    except (OSError, json.JSONDecodeError, UnicodeError):
        raise ValueError("초안 정보 파일을 읽을 수 없습니다.") from None


def _inside(root: Path, relative: str) -> Path:
    if (not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative
            or PurePosixPath(relative).is_absolute() or any(part in (".", "..") for part in relative.split("/"))):
        raise ValueError("프로젝트 리소스 경로가 안전하지 않습니다.")
    candidate = root.joinpath(*PurePosixPath(relative).parts)
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("프로젝트 리소스가 폴더 밖에 있거나 존재하지 않습니다.")
    except (OSError, RuntimeError):
        raise ValueError("프로젝트 리소스를 찾을 수 없습니다.") from None
    return resolved


def _visual_material(cc, path: Path, *, info: dict | None = None, photo: bool = False):
    """Keep upstream serializers even without Linux's optional native library.

    Fields below are the complete VideoMaterial constructor contract in 0.0.4;
    export_json is still upstream's implementation. Sizes/durations are measured
    from Pillow/FFprobe, never hardcoded fixture metadata.
    """
    if photo:
        from PIL import Image
        with Image.open(path) as image:
            width, height = image.size
        duration = 10_800_000_000  # Upstream's still-image material duration.
    else:
        if info is None:
            from .media import probe_media
            info = probe_media(path)
        width, height = info["width"], info["height"]
        duration = round(info["duration"] * 1_000_000)
    fallback = False
    try:
        material = cc.VideoMaterial(str(path), material_name="레이아웃 이미지" if photo else "원본 영상")
    except (OSError, ValueError, RuntimeError):
        fallback = True
        material = cc.VideoMaterial.__new__(cc.VideoMaterial)
        material.material_id = uuid.uuid4().hex
        material.local_material_id = ""
        material.material_name = "레이아웃 이미지" if photo else "원본 영상"
        material.path = str(path)
        material.crop_settings = cc.CropSettings()
    material.duration = duration
    material.width, material.height = width, height
    material.material_type = "photo" if photo else "video"
    return material, fallback


def _audio_material(cc, path: Path, name: str):
    try:
        with wave.open(str(path), "rb") as audio:
            if audio.getnframes() <= 0 or audio.getcomptype() != "NONE":
                raise ValueError("초안 오디오가 올바른 PCM WAV가 아닙니다.")
            duration = round(audio.getnframes() / audio.getframerate() * 1_000_000)
    except (OSError, wave.Error, EOFError):
        raise ValueError("초안 오디오 정보를 읽을 수 없습니다.") from None
    fallback = False
    try:
        material = cc.AudioMaterial(str(path), material_name=name)
    except (OSError, ValueError, RuntimeError):
        fallback = True
        material = cc.AudioMaterial.__new__(cc.AudioMaterial)
        material.material_id = uuid.uuid4().hex
        material.material_name = name
        material.path = str(path)
    # PCM frame count is exact; MediaInfo may round short WAV lengths to ms.
    material.duration = duration
    return material, fallback


def export_project(source_path: Path, project_dir: Path, *, options: dict, preset: dict,
                   source_info: dict, cues: list[dict], visuals: dict, source_start: float | None = None,
                   move_inputs: bool = False, music_audio: Path | None = None, music_volume: float = 0.0,
                   original_audio: Path | None, speech_rows: list[dict],
                   original_volume: float, timing_mode: str) -> dict:
    options = {key: value for key, value in options.items() if not key.startswith("_tts_")}
    gemini = options.get("tts_mode") == "gemini"
    if gemini and len(speech_rows) != 1:
        raise ValueError("Gemini 음성은 저장된 전체 대본 WAV 한 개여야 합니다.")
    cc = _library()
    project = Path(project_dir).resolve()
    if project.exists():
        raise ValueError("기존 CapCut 프로젝트는 덮어쓰지 않습니다.")
    project.parent.mkdir(parents=True, exist_ok=True)
    try:
        script = cc.DraftFolder(str(project.parent)).create_draft(
            project.name, options["width"], options["height"], options["fps"],
            maintrack_adsorb=False, allow_replace=False,
        )
    except (OSError, ValueError):
        raise RuntimeError("CapCut 초안 폴더를 만들 수 없습니다.") from None
    media_dir, resources_dir = project / "media", project / "resources"
    media_dir.mkdir()
    resources_dir.mkdir()
    resources = []
    native_fallback = False

    def record(material, path: Path, kind: str):
        relative = path.relative_to(project).as_posix()
        material.path = relative
        resources.append({"material_id": material.material_id, "kind": kind,
                          "path": relative, "sha256": _sha256(path)})
        return material

    suffix = source_path.suffix.lower()
    if suffix not in {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mpeg", ".mpg",
                       ".ts", ".mts", ".m2ts", ".ogg", ".ogv", ".wmv", ".flv", ".3gp"}:
        suffix = ".bin"
    copied_source = media_dir / f"source{suffix}"
    # move_inputs: the caller hands over render-owned temporary files (the range clip and
    # the range WAV) so the job folder never holds two copies of them at once.
    (shutil.move if move_inputs else shutil.copyfile)(source_path, copied_source)
    duration = round(options["duration"] * 1_000_000)
    # source_path may already be just the selected range (render_project passes 0.0).
    source_start = round((options["start"] if source_start is None else source_start) * 1_000_000)
    full_range = cc.Timerange(0, duration)

    title_style = preset.get("title_style", "banner")
    caption_style = preset.get("caption_style", "box")
    layers = [("배경", visuals["background_path"], 0)]
    if title_style == "banner":
        layers.append(("제목 배경 오버레이", visuals["header_path"], 2))
    for name, source, index in layers:
        copied = resources_dir / ("background.png" if index == 0 else "header.png")
        shutil.copyfile(source, copied)
        material, fallback = _visual_material(cc, copied, photo=True)
        native_fallback |= fallback
        record(material, copied, "photo")
        script.add_track(cc.TrackType.video, name, absolute_index=index)
        script.add_segment(cc.VideoSegment(material, cc.Timerange(0, duration), volume=0), name)

    material, fallback = _visual_material(cc, copied_source, info=source_info)
    native_fallback |= fallback
    record(material, copied_source, "video")
    source_width, source_height = source_info["width"], source_info["height"]
    contain_scale = min(options["width"] / source_width, options["height"] / source_height)
    cover_scale = max(options["width"] / source_width, options["height"] / source_height)
    scale = cover_scale / contain_scale if preset["fit"] == "cover" else 1.0
    script.add_track(cc.TrackType.video, "원본 영상", absolute_index=1)
    script.add_segment(cc.VideoSegment(
        material, cc.Timerange(0, duration), source_timerange=cc.Timerange(source_start, duration),
        volume=0, clip_settings=cc.ClipSettings(scale_x=scale, scale_y=scale),
    ), "원본 영상")

    def rgb(value: str):
        return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))

    if title_style != "hidden" and visuals["title_text"]:
        script.add_track(cc.TrackType.text, "제목 (텍스트 편집)", absolute_index=10)
        script.add_segment(cc.TextSegment(
            visuals["title_text"], full_range,
            style=cc.TextStyle(size=visuals["title_size"] / 6, color=rgb(preset["title_color"]),
                               align=1, auto_wrapping=True, max_line_width=0.86),
            clip_settings=cc.ClipSettings(transform_y=1 - 2 * visuals["title_center_y"] / options["height"]),
            border=cc.TextBorder(width=24) if title_style == "plain" else None,
        ), "제목 (텍스트 편집)")
    if cues:
        script.add_track(cc.TrackType.text, "자막 (텍스트·시간 편집)", absolute_index=11)
        for cue in cues:
            start, end = round(cue["start"] * 1_000_000), round(cue["end"] * 1_000_000)
            script.add_segment(cc.TextSegment(
                cue["text"], cc.Timerange(start, end - start),
                style=cc.TextStyle(size=preset["font_size"] / 6, color=rgb(preset["caption_color"]),
                                   align=1, auto_wrapping=True, max_line_width=0.86),
                clip_settings=cc.ClipSettings(transform_y=1 - 2 * preset["caption_y"]),
                border=cc.TextBorder(width=36 if caption_style == "outline" else 12),
                background=(cc.TextBackground(color="#0C121C", alpha=0.84, round_radius=0.12)
                            if caption_style == "box" else None),
            ), "자막 (텍스트·시간 편집)")
    if original_audio is not None:
        copied_audio = media_dir / "original-audio.wav"
        (shutil.move if move_inputs else shutil.copyfile)(original_audio, copied_audio)
        material, fallback = _audio_material(cc, copied_audio, "선택 구간 원본 오디오")
        native_fallback |= fallback
        record(material, copied_audio, "audio")
        script.add_track(cc.TrackType.audio, "원본 오디오", absolute_index=20)
        script.add_segment(cc.AudioSegment(material, cc.Timerange(0, duration), volume=original_volume), "원본 오디오")
    if speech_rows:
        track_name = "Gemini 음성 (전체 대본)" if gemini else "Windows 로컬 음성 (문장별)"
        script.add_track(cc.TrackType.audio, track_name, absolute_index=21)
        cursor = 0
        for index, row in enumerate(speech_rows):
            copied_audio = media_dir / ("narration.wav" if gemini else f"speech-{index:04}.wav")
            shutil.copyfile(row["path"], copied_audio)
            material, fallback = _audio_material(cc, copied_audio,
                                                 "Gemini 전체 대본 음성" if gemini else f"로컬 음성 {index + 1}")
            native_fallback |= fallback
            record(material, copied_audio, "audio")
            if cursor + material.duration > duration + 1:
                raise ValueError("Gemini 음성 트랙이 영상 구간보다 깁니다."
                                 if gemini else "로컬 음성 트랙이 영상 구간보다 깁니다.")
            script.add_segment(cc.AudioSegment(material, cc.Timerange(cursor, material.duration), volume=1.0),
                               track_name)
            cursor += material.duration

    if music_audio is not None:
        copied_music = media_dir / "music.wav"
        (shutil.move if move_inputs else shutil.copyfile)(music_audio, copied_music)
        material, fallback = _audio_material(cc, copied_music, "배경음악")
        native_fallback |= fallback
        record(material, copied_music, "audio")
        script.add_track(cc.TrackType.audio, "배경음악", absolute_index=22)
        script.add_segment(cc.AudioSegment(material, cc.Timerange(0, duration), volume=music_volume), "배경음악")

    project_id = str(uuid.uuid4()).upper()
    script.content["id"] = project_id
    script.content["name"] = options["project_name"]
    script.content["path"] = "."
    # In upstream 0.0.4 TextSegment inherits a Speed reference, while
    # ScriptFile.add_segment registers speeds only for video/audio. Register
    # these real upstream Speed objects as well: no dangling references.
    for track in script.tracks.values():
        if track.track_type == cc.TrackType.text:
            for segment in track.segments:
                script.materials.speeds.append(segment.speed)
    script.save()
    draft = _read_json(project / "draft_content.json")
    draft["canvas_config"]["ratio"] = "9:16"
    draft["static_cover_image_path"] = "draft_cover.jpg"
    _write_json(project / "draft_content.json", draft)

    from .media import _run, ffmpeg_executable
    _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", "-i",
          str(project.parent / "video.mp4"), "-frames:v", "1", "-q:v", "3", "-n", str(project / "draft_cover.jpg")],
         timeout=30, error="프로젝트 표지 이미지를 생성하지 못했습니다.")
    shutil.copyfile(project.parent / "subtitles.srt", project / "subtitles.srt")
    shutil.copyfile(visuals["title_preview_path"], resources_dir / "title-preview.png")
    meta = _read_json(project / "draft_meta_info.json")
    meta.update({"draft_id": project_id, "draft_name": options["project_name"],
                 "draft_fold_path": ".", "draft_root_path": "", "draft_cover": "draft_cover.jpg",
                 "tm_duration": duration, "tm_draft_create": time.time_ns() // 1000,
                 "tm_draft_modified": time.time_ns() // 1000,
                 "draft_timeline_materials_size_": sum((project / row["path"]).stat().st_size for row in resources)})
    _write_json(project / "draft_meta_info.json", meta)
    manifest = {"schema": SCHEMA, "generator": "Clip Workbench", "pycapcut_version": "0.0.4",
                "project_id": project_id, "portable": True, "timing_mode": timing_mode,
                "windows_capcut_open_verified": False, "native_mediainfo_fallback": native_fallback,
                "resources": resources, "supplementary": ["draft_cover.jpg", "subtitles.srt", "resources/title-preview.png"]}
    _write_json(project / "clipworkbench_manifest.json", manifest)
    speech_description = "Gemini 전체 음성" if gemini else "로컬 음성"
    (project / "README.txt").write_text(
        "클립작업실 편집용 프로젝트\n\n"
        f"선택 구간만 담은 원본 영상 사본, 배경/제목 배경 이미지, 제목 텍스트, 자막 텍스트, 분리된 원본 오디오와 {speech_description}은 각각 독립 트랙입니다.\n"
        "원본 영상 트랙의 내장 소리는 0이며 별도 '원본 오디오' 트랙에서 음량을 편집합니다.\n"
        "video.mp4를 원본으로 사용한 평면 영상 프로젝트가 아닙니다. 자막 텍스트와 타이밍을 직접 바꿀 수 있습니다.\n"
        f"자막 시간 방식: {timing_mode} (estimated는 음성 인식이 아닌 추정 배분)\n\n"
        "프로그램의 'CapCut으로 보내기'는 새 폴더를 복사한 뒤 경로를 재배치합니다. 수동 복사만 하면 상대 경로를 읽지 못할 수 있습니다.\n"
        "직접 설치 시 Python의 clipworkbench.capcut.relocate_project(복사한_프로젝트_폴더)를 실행하세요.\n"
        "CapCut을 다시 실행하거나 프로젝트 목록을 새로 고친 뒤 확인하세요. 기존 프로젝트는 덮어쓰지 마세요.\n\n"
        + COMPATIBILITY_NOTICE + "\n"
        "CapCut 버전에 따라 글꼴·텍스트 크기·UI 인식이 다를 수 있습니다. 편집 후 확인하여 수동으로 내보내세요.\n"
        "초안의 검사 통과는 JSON·미디어 참조·길이 검증이며 Windows CapCut 열기 성공을 뜻하지 않습니다.\n",
        encoding="utf-8-sig")
    (project / "ATTRIBUTION.txt").write_text(
        "Draft serialization: pyCapCut 0.0.4, GuanYixuan/gary318\n"
        "https://github.com/GuanYixuan/pyCapCut/tree/0.0.4\n"
        "Uses installed upstream Python APIs and templates; no vendored library source.\n"
        "Upstream PyPI license metadata is UNKNOWN; GitHub repository license is unspecified.\n"
        "No MIT or other redistribution license is asserted. Review upstream terms before redistributing upstream code.\n"
        "Background/header PNGs are generated locally by Clip Workbench.\n"
        "Synthetic demo, when selected, is original local test material, not fetched YouTube content.\n"
        "Other input media remains subject to the user's rights. OS font binaries are not copied or redistributed.\n",
        encoding="utf-8")
    validate_project(project)
    warnings = [COMPATIBILITY_NOTICE]
    if native_fallback:
        warnings.append("MediaInfo 대신 실제 FFmpeg/Pillow/WAV 측정값으로 pyCapCut 소재 정보를 구성했습니다.")
    return {"folder": "capcut", "warnings": warnings}


def _load_project(project_dir: Path):
    root = Path(project_dir).resolve()
    manifest = _read_json(root / "clipworkbench_manifest.json")
    draft = _read_json(root / "draft_content.json")
    meta = _read_json(root / "draft_meta_info.json")
    if manifest.get("schema") != SCHEMA or manifest.get("generator") != "Clip Workbench":
        raise ValueError("클립작업실에서 생성한 프로젝트만 재배치할 수 있습니다.")
    if not isinstance(manifest.get("resources"), list) or not manifest["resources"]:
        raise ValueError("프로젝트 리소스 목록이 없습니다.")
    resource_map = {}
    for item in manifest["resources"]:
        if not isinstance(item, dict) or not isinstance(item.get("material_id"), str):
            raise ValueError("프로젝트 리소스 목록이 올바르지 않습니다.")
        if item["material_id"] in resource_map:
            raise ValueError("프로젝트 리소스 ID가 중복되었습니다.")
        _inside(root, item.get("path"))
        resource_map[item["material_id"]] = item
    for relative in manifest.get("supplementary", []):
        _inside(root, relative)
    return root, manifest, draft, meta, resource_map


def _validate_graph(root: Path, manifest: dict, draft: dict, meta: dict, resource_map: dict,
                    *, check_current_paths: bool = True, verify_hashes: bool = True) -> dict:
    if draft.get("id") != meta.get("draft_id") or draft.get("id") != manifest.get("project_id"):
        raise ValueError("프로젝트 ID가 일치하지 않습니다.")
    duration = draft.get("duration")
    if type(duration) is not int or duration <= 0 or duration > 180_000_000 or meta.get("tm_duration") != duration:
        raise ValueError("프로젝트 길이 정보가 일치하지 않습니다.")
    materials = draft.get("materials")
    if not isinstance(materials, dict):
        raise ValueError("프로젝트 소재 목록이 올바르지 않습니다.")
    all_materials = {}
    media_ids = set()
    for kind, items in materials.items():
        if not isinstance(items, list):
            raise ValueError("프로젝트 소재 형식이 올바르지 않습니다.")
        for item in items:
            if not isinstance(item, dict) or not item.get("id") or item["id"] in all_materials:
                raise ValueError("프로젝트 소재 ID가 없거나 중복되었습니다.")
            all_materials[item["id"]] = item
            if kind in ("videos", "audios"):
                media_ids.add(item["id"])
                resource = resource_map.get(item["id"])
                if resource is None:
                    raise ValueError("소재 리소스 참조가 없습니다.")
                expected = _inside(root, resource["path"])
                if check_current_paths:
                    current = item.get("path", "")
                    if not isinstance(current, str) or not current:
                        raise ValueError("소재 경로가 올바르지 않습니다.")
                    path = Path(current)
                    actual = path.resolve() if path.is_absolute() else _inside(root, current)
                    if actual != expected:
                        raise ValueError("소재 경로가 리소스 목록과 일치하지 않습니다.")
                if verify_hashes and _sha256(expected) != resource.get("sha256"):
                    raise ValueError("프로젝트 소재 파일이 원래 내보낸 파일과 다릅니다.")
    if media_ids != set(resource_map):
        raise ValueError("프로젝트에 연결되지 않은 리소스가 있습니다.")
    segment_ids, track_ids = set(), set()
    tracks = draft.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ValueError("프로젝트 트랙이 없습니다.")
    for track in tracks:
        if not isinstance(track, dict) or not track.get("id") or track["id"] in track_ids:
            raise ValueError("프로젝트 트랙 ID가 올바르지 않습니다.")
        track_ids.add(track["id"])
        previous_end = 0
        for segment in track.get("segments", []):
            if not isinstance(segment, dict) or not segment.get("id") or segment["id"] in segment_ids:
                raise ValueError("프로젝트 세그먼트 ID가 올바르지 않습니다.")
            segment_ids.add(segment["id"])
            material = all_materials.get(segment.get("material_id"))
            if material is None or any(ref not in all_materials for ref in segment.get("extra_material_refs", [])):
                raise ValueError("프로젝트 세그먼트가 없는 소재를 참조합니다.")
            target = segment.get("target_timerange", {})
            start, length = target.get("start"), target.get("duration")
            if (type(start) is not int or type(length) is not int or start < previous_end or length <= 0
                    or start + length > duration + 1):
                raise ValueError("트랙 시간이 겹치거나 영상 구간을 벗어났습니다.")
            previous_end = start + length
            source = segment.get("source_timerange")
            if source is not None:
                if (type(source.get("start")) is not int or type(source.get("duration")) is not int
                        or source["start"] < 0 or source["duration"] <= 0
                        or source["start"] + source["duration"] > material.get("duration", 0) + 1):
                    raise ValueError("소스 트림 구간이 원본 소재 길이를 벗어났습니다.")
    return {"valid": True, "resources": len(resource_map), "tracks": len(track_ids),
            "segments": len(segment_ids), "duration": duration / 1_000_000,
            "windows_capcut_open_verified": False}


def validate_project(project_dir: Path) -> dict:
    """Verify paths, hashes, graph references, no overlaps, and actual ranges."""
    loaded = _load_project(project_dir)
    return _validate_graph(*loaded)


def relocate_project(project_dir: Path) -> dict:
    """Rewrite only a newly copied Workbench project's media paths.

    The immutable relative resource map permits a second copy/move even after a
    previous relocation. Validation and traversal checks happen before writes.
    The parent owns selecting the CapCut directory and creating the unique copy;
    this function never scans or overwrites sibling projects/global CapCut state.
    """
    root, manifest, draft, meta, resources = _load_project(project_dir)
    _validate_graph(root, manifest, draft, meta, resources, check_current_paths=False)
    if manifest.get("portable") is True:
        # Each fresh installation is a new project, even when the same export
        # package is installed twice. Further relocation keeps that identity.
        installed_id = str(uuid.uuid4()).upper()
        draft["id"] = installed_id
        meta["draft_id"] = installed_id
        manifest["project_id"] = installed_id
    for kind in ("videos", "audios"):
        for item in draft["materials"].get(kind, []):
            item["path"] = _inside(root, resources[item["id"]]["path"]).as_posix()
    draft["path"] = root.as_posix()
    draft["static_cover_image_path"] = (root / "draft_cover.jpg").as_posix()
    meta["draft_fold_path"] = root.as_posix()
    meta["draft_root_path"] = root.parent.as_posix()
    meta["draft_cover"] = (root / "draft_cover.jpg").as_posix()
    manifest["portable"] = False
    # Each file is atomically replaced. The manifest intentionally retains the
    # original relative resources; repeated relocation never discovers paths by
    # substituting arbitrary strings in JSON/user text.
    for name, data in [("draft_content.json", draft), ("draft_meta_info.json", meta),
                       ("clipworkbench_manifest.json", manifest)]:
        temp = root / f".{uuid.uuid4().hex}.json"
        try:
            _write_json(temp, data)
            temp.replace(root / name)
        finally:
            temp.unlink(missing_ok=True)
    return validate_project(root)
