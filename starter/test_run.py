import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import run


class LauncherTests(unittest.TestCase):
    def test_isolated_config_has_only_loopback_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'folder with spaces'
            run.configure(state, '4b')
            config = (state / 'codex-home/config.toml').read_text()
            self.assertIn('http://127.0.0.1:11434/v1', config)
            self.assertNotIn('api.openai.com', config)
            self.assertNotIn('[mcp_servers.', config)
            self.assertIn('web_search = "disabled"', config)
            self.assertEqual(json.loads((state/'catalog.json').read_text())['models'][0]['context_window'],8192)
            self.assertIn('PARAMETER num_ctx 8192', (state/'Modelfile').read_text())

    def test_cloud_credentials_and_remote_endpoints_not_inherited(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY':'secret','CODEX_OSS_BASE_URL':'https://example.com',
                                     'OLLAMA_HOST':'remote:11434','HTTPS_PROXY':'https://proxy'}, clear=True):
            env=run.child_env(Path('/tmp/local-test'))
        self.assertNotIn('OPENAI_API_KEY',env)
        self.assertNotIn('CODEX_OSS_BASE_URL',env)
        self.assertNotIn('HTTPS_PROXY',env)
        self.assertEqual(env['OLLAMA_HOST'],'127.0.0.1:11434')
        self.assertEqual(env['CODEX_HOME'],'/tmp/local-test/codex-home')

    def test_memory_stops_and_fresh_baseline(self):
        baseline={'swap_mb':2000}
        self.assertIsNone(run.stop_reason({'pressure':1,'swap_mb':2000},baseline,0))
        self.assertIsNotNone(run.stop_reason({'pressure':4,'swap_mb':2000},baseline,0))
        self.assertIsNotNone(run.stop_reason({'pressure':1,'swap_mb':2768},baseline,0))
        self.assertIsNone(run.stop_reason({'pressure':2,'swap_mb':2000},baseline,59))
        self.assertIsNotNone(run.stop_reason({'pressure':2,'swap_mb':2000},baseline,60))

    def test_prompt_remains_one_argument_and_approvals_remain_enabled(self):
        prompt='Hello; $(do-not-execute)'
        args=run.command(Path('/tmp/folder with spaces'),prompt)
        self.assertEqual(args[-1],prompt)
        self.assertIn('--no-daemon',args)
        self.assertIn('on-request',args)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',args)


if __name__ == '__main__':
    unittest.main()
