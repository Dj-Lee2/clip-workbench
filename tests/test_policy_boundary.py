import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipworkbench import speech


class PolicyBoundaryTests(unittest.TestCase):
    def test_local_speech_does_not_override_execution_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            def fake(args, **kwargs):
                calls.append((args, kwargs))
                raise OSError('synthetic process blocker')
            with patch.object(speech, '_powershell_executable', return_value='powershell.exe'), patch.object(speech.subprocess, 'run', side_effect=fake):
                with self.assertRaises(RuntimeError):
                    speech._run_powershell({'mode': 'list'}, Path(tmp), 10)
            args, kwargs = calls[0]
            self.assertNotIn('-ExecutionPolicy', args)
            self.assertNotIn('Bypass', args)
            self.assertNotIn('-EncodedCommand', args)
            self.assertFalse(kwargs['shell'])


if __name__ == '__main__':
    unittest.main()
