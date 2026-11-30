"""daily-routine.sh / weekly-routine.sh の失敗モードを守るテスト（ADR-002）。

守るのは「取得したデータを失わない・他の書き手を上書きしない」の2点。
実 private や vaio には触れず、bare repo を remote にした一時 clone で回す。
"""
import fcntl
import os
import shutil
import subprocess
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parent.parent / 'scripts' / 'ops'
SCRIPT = OPS / 'daily-routine.sh'
WEEKLY = OPS / 'weekly-routine.sh'

pytestmark = pytest.mark.skipif(shutil.which('flock') is None, reason='flock が無い')


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def clone(remote, dest):
    subprocess.run(['git', 'clone', '-q', str(remote), str(dest)], check=True, capture_output=True)
    git(dest, 'config', 'user.name', 'test')
    git(dest, 'config', 'user.email', 'test@example.com')
    return dest


@pytest.fixture
def env(tmp_path):
    remote = tmp_path / 'remote.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True)
    seed = clone(remote, tmp_path / 'seed')
    (seed / 'data.csv').write_text('base\n')
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'init')
    git(seed, 'push', '-q', 'origin', 'HEAD:main')
    private = clone(remote, tmp_path / 'private')
    marker = tmp_path / 'ran'
    return remote, private, marker, tmp_path


def run(private, tmp_path, marker, body, script=SCRIPT, fetch_var='DAILYBUILD_FETCH'):
    stub = tmp_path / 'stub.sh'
    stub.write_text(f'#!/bin/bash\ntouch {marker}\ncd {private}\n{body}\n')
    stub.chmod(0o755)
    e = {**os.environ, 'DAILYBUILD_PRIVATE': str(private), fetch_var: str(stub),
         'DAILYBUILD_ROUTINE_LOG_DIR': str(tmp_path / 'logs')}
    return subprocess.run(['bash', str(script)], env=e, capture_output=True, text=True)


def run_weekly(private, tmp_path, marker, body):
    return run(private, tmp_path, marker, body, script=WEEKLY, fetch_var='DAILYBUILD_WEEKLY_FETCH')


def routine_log(tmp_path):
    """その回の日次ログ。routine_entry が git の失敗を書く先"""
    logs = sorted((tmp_path / 'logs').glob('*.log'))
    assert len(logs) == 1
    return logs[0].read_text()


def warning_lines(text):
    # journal_skeleton.collect_last_run が STATE.md の「ログの警告」に拾う行と同じ条件
    return [line for line in text.splitlines() if line.lstrip().startswith(('⚠', '!'))]


def test_routine失敗でもcommitとpushを行い終了コードを保つ(env):
    remote, private, marker, tmp = env
    r = run(private, tmp, marker,
            'echo fetched > data.csv\necho "=== 失敗した取得: toggl mf ==="\nexit 1')
    assert r.returncode == 1
    assert git(remote, 'show', 'main:data.csv') == 'fetched'
    subject = git(remote, 'log', '-1', '--format=%s', 'main')
    assert subject.startswith('data: daily routine ')
    assert '(failed: toggl mf)' in subject


def test_差分が無ければcommitしない(env):
    remote, private, marker, tmp = env
    r = run(private, tmp, marker, 'true')
    assert r.returncode == 0
    assert git(remote, 'rev-list', '--count', 'main') == '1'


def test_lock保持中は実行せず75で終わる(env):
    remote, private, marker, tmp = env
    with open(private / '.git' / 'dailybuild-routine.lock', 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = run(private, tmp, marker, 'echo x > data.csv')
    assert r.returncode == 75
    assert not marker.exists()


def test_rebase衝突では強制pushせずabortする(env):
    remote, private, marker, tmp = env
    other = clone(remote, tmp / 'other')
    (other / 'data.csv').write_text('theirs\n')
    git(other, 'commit', '-q', '-am', 'other')
    other_head = git(other, 'rev-parse', 'HEAD')
    # routine の実行中に他の clone が先に push した状況を作る（pull 後・push 前）
    r = run(private, tmp, marker,
            f'echo mine > data.csv\ngit -C {other} push -q origin HEAD:main')
    assert r.returncode != 0
    assert git(remote, 'rev-parse', 'main') == other_head
    gitdir = private / '.git'
    assert not (gitdir / 'rebase-merge').exists()
    assert not (gitdir / 'rebase-apply').exists()


def test_衝突が残ったままの次回も取得してローカルにcommitする(env):
    remote, private, marker, tmp = env
    other = clone(remote, tmp / 'other')
    (other / 'data.csv').write_text('theirs\n')
    git(other, 'commit', '-q', '-am', 'other')
    git(other, 'push', '-q', 'origin', 'HEAD:main')
    # 前回の衝突で push できなかった commit が残っている状態
    (private / 'data.csv').write_text('mine\n')
    git(private, 'commit', '-q', '-am', 'stuck')
    r = run(private, tmp, marker, 'echo fetched > new.csv')
    assert r.returncode != 0
    assert marker.exists()
    assert (private / 'new.csv').exists()
    assert git(private, 'status', '--porcelain') == ''
    gitdir = private / '.git'
    assert not (gitdir / 'rebase-merge').exists()
    assert not (gitdir / 'rebase-apply').exists()


def test_weeklyはlabelをweeklyにしてcommitする(env):
    remote, private, marker, tmp = env
    r = run_weekly(private, tmp, marker,
                   'echo weekly > data.csv\necho "=== 失敗した取得: Dawarich 軌跡 ==="\nexit 1')
    assert r.returncode == 1
    assert git(remote, 'show', 'main:data.csv') == 'weekly'
    subject = git(remote, 'log', '-1', '--format=%s', 'main')
    assert subject.startswith('data: weekly routine ')
    assert subject.endswith('(failed: Dawarich 軌跡)')


def test_weeklyは日次とlockを共有する(env):
    remote, private, marker, tmp = env
    with open(private / '.git' / 'dailybuild-routine.lock', 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = run_weekly(private, tmp, marker, 'echo x > data.csv')
    assert r.returncode == 75
    assert not marker.exists()


def test_最初のpullの失敗を日次ログに警告として残す(env):
    # 2026-11-30 の vaio: git 管理外の data/grip.csv が最初の pull を止め、
    # push 前の rebase も add/add で衝突した。どちらも journal にしか出ていなかった
    remote, private, marker, tmp = env
    other = clone(remote, tmp / 'other')
    (other / 'grip.csv').write_text('theirs\n')
    git(other, 'add', 'grip.csv')
    git(other, 'commit', '-q', '-m', 'grip')
    git(other, 'push', '-q', 'origin', 'HEAD:main')
    (private / 'grip.csv').write_text('mine\n')
    r = run(private, tmp, marker, 'true')
    assert r.returncode != 0
    assert marker.exists()  # pull に失敗しても取得は続ける
    text = routine_log(tmp)
    warnings = warning_lines(text)
    assert any(w.startswith('⚠️') and 'pull --rebase' in w for w in warnings)
    assert 'untracked working tree files would be overwritten' in text
    assert 'grip.csv' in text
    assert any(w.startswith('!!!') and 'rebase' in w for w in warnings)
    assert 'CONFLICT (add/add)' in text


def test_最後のrebase衝突を日次ログに残す(env):
    remote, private, marker, tmp = env
    other = clone(remote, tmp / 'other')
    (other / 'data.csv').write_text('theirs\n')
    git(other, 'commit', '-q', '-am', 'other')
    r = run(private, tmp, marker,
            f'echo mine > data.csv\ngit -C {other} push -q origin HEAD:main')
    assert r.returncode != 0
    text = routine_log(tmp)
    assert any(w.startswith('!!!') and 'CONFLICT' in w for w in warning_lines(text))
    assert 'CONFLICT (content)' in text


def test_gitが成功した回は日次ログに警告を書かない(env):
    remote, private, marker, tmp = env
    r = run(private, tmp, marker, 'echo fetched > data.csv')
    assert r.returncode == 0
    logs = list((tmp / 'logs').glob('*.log'))
    assert all(warning_lines(p.read_text()) == [] for p in logs)
