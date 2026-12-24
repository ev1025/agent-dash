"""deploy/backup_var.py(PC 예약 작업: 서버 var를 묶어 구글 드라이브에 올림)의 순수 부분"""
import importlib.util
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("backup_var", Path(__file__).resolve().parents[2] / "deploy" / "backup_var.py")
backup_var = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_var)


def test_remote_command_leaves_out_secrets():
    cmd = backup_var.remote_cmd("/srv/my dash/backend")
    assert "cd '/srv/my dash/backend'" in cmd  # 빈칸 든 경로도 한 인자로
    for skip in ("var/token", "var/keys", "var/run"):
        assert f"--exclude={skip}" in cmd
    assert "exit 3" in cmd  # var가 없으면(배치 전) 3으로 끝나 건너뛴다
    for ext in ("png", "jpg", "jpeg", "webp"):  # 작업이 만든 그림은 다시 만들 수 있어 뺀다(설정 · 결과 글은 남김). 서버 셸이 *를 풀지 않게 따옴표
        assert f"--exclude='var/jobs/*/out/*.{ext}'" in cmd


def test_old_keeps_newest_and_ignores_other_files():
    names = [f"agent_dash_var_202612{d:02d}_1640.tar.gz" for d in range(1, 11)] + ["메모.txt", "agent_dash_var_x.tar.gz"]
    assert backup_var.old(names, 7) == [f"agent_dash_var_202612{d:02d}_1640.tar.gz" for d in (1, 2, 3)]
    assert backup_var.old(names[:5], 7) == []


def test_file_changed_while_packing_is_still_uploaded(tmp_path, monkeypatch):
    """도는 서버를 묶으면 GNU tar가 '읽는 사이 바뀜 · 지워짐'으로 1을 낸다(묶음은 온전). 2 이상 · 빈 묶음만 실패"""
    (tmp_path / "backup.local.json").write_text('{"ssh": "x", "remote": "/d", "folder": "f", "gws": "g", "ssh_exe": "s"}')
    monkeypatch.setattr(backup_var, "HERE", tmp_path)
    monkeypatch.setattr(backup_var, "gws", lambda cfg, *a, **kw: {"files": []})
    got = {}

    def fake(cmd, stdout, **kw):
        stdout.write(got["body"])
        return subprocess.CompletedProcess(cmd, got["rc"], stderr=b"tar: var/dash.sqlite: file changed as we read it")

    monkeypatch.setattr(backup_var.subprocess, "run", fake)
    got.update(rc=1, body=b"x" * 200)
    assert backup_var.main().startswith("올림")
    for rc, body in ((1, b""), (2, b"x" * 200), (255, b"x" * 200)):
        got.update(rc=rc, body=body)
        with pytest.raises(RuntimeError):
            backup_var.main()
