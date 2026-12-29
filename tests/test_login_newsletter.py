"""Exercise social sign-in with a fake Google exchange and the real users schema."""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess

from bs4 import BeautifulSoup
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_social_login_has_no_newsletter_choice():
    for path in ('web/login/index.html', 'web/en/login/index.html', 'scripts/templates/en_login.html'):
        html = BeautifulSoup((ROOT / path).read_text(), 'html.parser')
        assert not html.select('input, #kg-news')
        assert {b['data-provider'] for b in html.select('#kg-login button')} == {'google', 'kakao'}
    client = (ROOT / 'web/auth.js').read_text()
    assert 'kg-news' not in client and 'news=' not in client


@pytest.fixture(scope='module')
def sign_ins(tmp_path_factory):
    # Load the Cloudflare modules as ESM even on Node versions that default to CommonJS.
    tmp = tmp_path_factory.mktemp('social-login')
    shutil.copytree(ROOT / 'functions', tmp / 'functions')
    (tmp / 'package.json').write_text('{"type":"module"}')
    js = r'''
import assert from 'node:assert/strict';
import {onRequestGet as start} from './functions/auth/google/start.js';
import {onRequestGet as callback} from './functions/auth/google/callback.js';
import {onRequestGet as kakao} from './functions/auth/kakao/start.js';
import {sign, verify} from './functions/_lib/session.js';

const base = 'https://example.test/auth/';
const env = {GOOGLE_CLIENT_ID:'test', GOOGLE_CLIENT_SECRET:'test', SESSION_SECRET:'test'};
const claims = {iss:'https://accounts.google.com', aud:'test', sub:'subject', email:'new@example.test',
                email_verified:true, exp:Math.floor(Date.now()/1000)+600};
globalThis.fetch = async url => {
  assert.equal(url, 'https://oauth2.googleapis.com/token');
  return Response.json({id_token:'test.'+Buffer.from(JSON.stringify(claims)).toString('base64url')+'.test'});
};
const results = {};
for (const news of ['', '0', '1', 'legacy']) {
  const query = '?next=/en/' + (news && news!=='legacy' ? '&news='+news : '');
  const writes = [];
  let user = null;
  env.DB = {prepare(sql) { return {bind(...args) { return {
    first:async()=>user, run:async()=>writes.push([sql,args])
  }}}}};
  const response = await start({request:new Request(base+'google/start'+query), env});
  assert.equal(response.status, 302);
  const state = new URL(response.headers.get('Location')).searchParams.get('state');
  let cookie = response.headers.get('Set-Cookie').match(/kg_oauth=([^;]+)/)[1];
  const tx = await verify(cookie, env.SESSION_SECRET);
  assert.equal(tx.state, state);
  assert.ok(!tx.news);
  if (news==='legacy') cookie = await sign({...tx, news:true}, env.SESSION_SECRET);
  for (user of [null, {id:'active'}, {id:'returning',withdrawn_at:'2026-10-01'}]) {
    const request = new Request(base+'google/callback?code=test&state='+state, {headers:{Cookie:'kg_oauth='+cookie}});
    const result = await callback({request,env});
    assert.equal(result.headers.get('Location'), '/en/');
    assert.match(result.headers.get('Set-Cookie'), /kg_session=/);
  }
  const disabled = await kakao({request:new Request(base+'kakao/start'+query),env});
  assert.match(disabled.headers.get('Location'), /kakao_disabled/);
  assert.equal(writes.length,3);
  results[news] = writes;
}
console.log(JSON.stringify(results));
'''
    process = subprocess.run(['node', '--input-type=module'], cwd=tmp, input=js,
                             text=True, stdout=subprocess.PIPE, check=True)
    return json.loads(process.stdout)


@pytest.mark.parametrize('news', ['', '0', '1', 'legacy'], ids=['omitted', 'zero', 'one', 'old-opt-in-cookie'])
def test_off_preserves_newsletter_consent(sign_ins, news):
    new, active, returning = sign_ins[news]
    with sqlite3.connect(':memory:') as db:
        db.executescript((ROOT / 'migrations/0001_users.sql').read_text())
        db.execute(*new)
        assert db.execute('SELECT newsletter_opt_in, consent_at FROM users').fetchone() == (0, None)
        for uid, statement in [('active', active), ('returning', returning)]:
            db.execute("INSERT INTO users VALUES (?, 'google', ?, 'old@example.test', 1, 'prior', 'created', ?)",
                       (uid, uid, 'withdrawn' if uid == 'returning' else None))
            db.execute(*statement)
            row = db.execute('SELECT email, withdrawn_at, newsletter_opt_in, consent_at FROM users WHERE id=?',
                             (uid,)).fetchone()
            assert row == ('new@example.test', None, 1, 'prior')
