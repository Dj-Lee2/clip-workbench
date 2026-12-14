"""Bound each FFmpeg input decoder, not only the output encoder."""
from pathlib import Path
import hashlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from clipworkbench import media
from clipworkbench.storage import DEFAULT_PRESETS
from clipworkbench.web import supervised_render


class DecoderThreadLimitTests(unittest.TestCase):
    def test_every_encode_input_has_explicit_decoder_thread_limit(self):
        options = {'start': 0.0, 'duration': 6.0}
        original = Path('/owned/original.wav')
        narration = Path('/owned/narration.wav')
        audio_cases = [(None, None, 0.0), (original, None, 1.0),
                       (None, narration, 0.0), (original, narration, 0.18),
                       (original, None, 0.0)]
        for fit in ('contain', 'cover'):
            for audio, voice, gain in audio_cases:
                with self.subTest(fit=fit, audio=audio, voice=voice, gain=gain):
                    with patch.object(media, 'ffmpeg_executable', return_value='ffmpeg'), patch.object(media, '_run') as run:
                        media._encode(Path('/owned/source.mp4'), Path('/owned/result.mp4'),
                                      Path('/owned/overlays.ffconcat'), audio, voice,
                                      options, {**DEFAULT_PRESETS[0], 'fit': fit}, gain)
                    command = run.call_args.args[0]
                    inputs = [index for index, value in enumerate(command) if value == '-i']
                    self.assertGreaterEqual(len(inputs), 3)
                    for index in inputs:
                        self.assertEqual(command[index - 2:index], ['-threads', '2'])
                    self.assertEqual(command.count('-threads'), len(inputs) + 1)
                    self.assertEqual(command[command.index('-filter_complex_threads') + 1], '1')
                    self.assertEqual(command[-1], '/owned/result.mp4')

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux supervised worker resource limits')
    def test_multiline_demo_renders_under_unchanged_worker_limits(self):
        with tempfile.TemporaryDirectory(prefix='clip-bounded-decoders-') as temporary:
            root = Path(temporary)
            (root / 'tmp').mkdir()
            source = root / 'source.mp4'
            media.generate_demo_source(source)
            source_hash = hashlib.sha256(source.read_bytes()).digest()
            folder = root / 'render'
            folder.mkdir()
            options = {'project_name': '입력 디코딩 제한 검증',
                       'title': 'Sites에서 실제로 만든 영상',
                       'script': '기존 화면과 기능을 유지했습니다.\n영상 처리는 안전하게 서버에서 진행합니다.',
                       'start': 0.0, 'end': 6.0, 'mute_original': False,
                       'tts_mode': 'none', 'voice_id': None, 'width': 720,
                       'height': 1280, 'fps': 30}
            result = supervised_render(source, folder, options, DEFAULT_PRESETS[0],
                                       lambda *args: None, budget=255 * 1024 * 1024,
                                       timeout=90, disk_root=root, reserve_free=0)
            self.assertEqual(result['video_file'], 'video.mp4')
            self.assertEqual(result['timing_mode'], 'estimated')
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), source_hash)
            info = media.probe_media(folder / 'video.mp4')
            self.assertEqual((info['width'], info['height']), (720, 1280))
            self.assertAlmostEqual(info['duration'], 6.0, delta=0.08)
            media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-xerror',
                        '-threads', '2', '-i', str(folder / 'video.mp4'), '-f', 'null', '-'],
                       timeout=60)
            self.assertTrue((folder / 'subtitles.srt').is_file())
            self.assertTrue((folder / 'capcut' / 'draft_content.json').is_file())


if __name__ == '__main__':
    unittest.main()
