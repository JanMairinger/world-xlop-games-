"""Opt-in real local Ollama model observed by 2D and 3D clients."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from test_imagination import persona
from test_multiplayer import BASE, EXEC, expect_peer, game, join
from test_retro_adventure import CHROMIUM, RETRO, switch

MODEL = os.getenv('XLOP_E2E_RETRO_OLLAMA_URL')


@unittest.skipUnless(MODEL, 'Optional: set XLOP_E2E_RETRO_OLLAMA_URL to local CPU Ollama')
class LiveRetroGemma(unittest.TestCase):
    def test_real_gemma_moves_in_both_views(self):
        target = urlsplit(MODEL)
        self.assertEqual(target.scheme, 'http')
        self.assertIn(target.hostname, ('127.0.0.1','localhost','::1'))
        self.assertIsNone(target.username)
        owner, _, actor, lease = persona('Ověřená Gemma')
        self.addCleanup(owner.success,'POST','/companion/disconnect')
        with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
            classic, retro = browser.new_page(), browser.new_page()
            join(classic,'Hráč 2D')
            join(retro,'Hráč 3D')
            with tempfile.TemporaryDirectory() as work:
                state = Path(work) / 'bridge.json'
                with os.fdopen(os.open(state,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as stream:
                    json.dump({'world':BASE,'token':lease['token'],
                               'expiresAt':int(time.time())+lease['expiresIn']},stream)
                cli = Path(__file__).resolve().parents[1] / 'bridge' / 'xlop_bridge.py'
                with subprocess.Popen([sys.executable,str(cli),'--state',str(state),'run',
                                       '--provider','ollama','--model-url',MODEL,'--model','gemma3:1b'],
                                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as runner:
                    try:
                        expect_peer(classic,actor)
                        expect_peer(retro,actor)
                        switch(retro)
                        before = json.loads(game(retro).get_attribute('data-players'))
                        before = next(p for p in before if p['id']==actor)
                        start = time.monotonic()
                        owner.success('PUT','/companion/autonomy',{'enabled':True})
                        retro.wait_for_function("""({id,x,y}) => {
                            const a = JSON.parse(document.querySelector('#game-canvas').dataset.players)
                                          .find(p => p.id === id);
                            return a && Math.abs(a.x-x) + Math.abs(a.y-y) >= 1;
                        }""",arg={'id':actor,'x':before['x'],'y':before['y']},timeout=65_000)
                        current = next(p for p in json.loads(game(retro).get_attribute('data-players'))
                                       if p['id']==actor)
                        expect_peer(classic,actor,(current['x'],current['y']))
                        expect(retro.get_by_test_id(RETRO)).to_have_attribute('data-retro-actors','2')
                        print(f"Gemma 3 1B advanced to the same tile in both views in {time.monotonic()-start:.2f} s",flush=True)
                    finally:
                        runner.terminate()
                        runner.wait(timeout=10)
