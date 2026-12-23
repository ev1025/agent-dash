"""deploy/backup_var.py(PC 예약 작업: 서버 var를 묶어 구글 드라이브에 올림)의 순수 부분"""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("backup_var", Path(__file__).resolve().parents[2] / "deploy" / "backup_var.py")
backup_var = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_var)


def test_remote_command_leaves_out_secrets():
    cmd = backup_var.remote_cmd("/srv/my dash/dashboard")
    assert "cd '/srv/my dash/dashboard'" in cmd  # 빈칸 든 경로도 한 인자로
    for skip in ("var/token", "var/keys", "var/run"):
        assert f"--exclude={skip}" in cmd
    assert "exit 3" in cmd  # var가 없으면(배치 전) 3으로 끝나 건너뛴다
    for ext in ("png", "jpg", "jpeg", "webp"):  # 작업이 만든 그림은 다시 만들 수 있어 뺀다(설정 · 결과 글은 남김). 서버 셸이 *를 풀지 않게 따옴표
        assert f"--exclude='var/jobs/*/out/*.{ext}'" in cmd


def test_old_keeps_newest_and_ignores_other_files():
    names = [f"agent_dash_var_202612{d:02d}_1640.tar.gz" for d in range(1, 11)] + ["메모.txt", "agent_dash_var_x.tar.gz"]
    assert backup_var.old(names, 7) == [f"agent_dash_var_202612{d:02d}_1640.tar.gz" for d in (1, 2, 3)]
    assert backup_var.old(names[:5], 7) == []
