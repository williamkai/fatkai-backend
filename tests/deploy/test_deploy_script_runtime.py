"""在暫存目錄以 fake Docker 執行部署腳本，驗證既有流程與錯誤界線。"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_TOKEN = "fake-ghcr-token-for-deploy-regression"
_FAKE_DOCKER = """
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
is_login = args[0] == "login"
token_matches = sys.stdin.read() == os.environ["GHCR_PAT"] + "\\n" if is_login else False
record = {"args": args, "token_matches": token_matches, "profiles": os.environ.get("COMPOSE_PROFILES")}
with Path(os.environ["FAKE_DOCKER_CALLS"]).open("a") as output:
    output.write(json.dumps(record) + "\\n")
if is_login and not token_matches:
    sys.exit(98)
if args[-2:] == ["config", "--services"]:
    print("backend\\nnginx")
    if os.environ["COMPOSE_PROFILES"] == "workers":
        print("image_toon")
if args[0] == "inspect" and os.environ.get("FAKE_BACKUP_EXISTS") == "0":
    sys.exit(1)
if args[:2] == ["volume", "ls"] and os.environ.get("FAKE_PG_VOLUME"):
    print(os.environ["FAKE_PG_VOLUME"])
if args[0] == "run":
    print(os.environ.get("FAKE_PG_VOLUME_CONTENT", ""))
if args[:2] == ["inspect", "-f"]:
    print(os.environ.get("FAKE_BACKUP_RUNNING", "true"))
failure = os.environ["FAKE_DOCKER_FAILURE"]
if failure and " ".join(args).endswith(failure):
    print("模擬 Docker 指令失敗", file=sys.stderr)
    sys.exit(23)
"""


class DockerCall(TypedDict):
    args: list[str]
    token_matches: bool
    profiles: str | None


@dataclass(frozen=True)
class DeployRun:
    result: subprocess.CompletedProcess[str]
    calls: list[DockerCall]
    log: str
    rotated_log: str


def _run_deploy(
    tmp_path: Path, *, workers: bool, failure: str = "", extra_env: dict[str, str] | None = None
) -> DeployRun:
    project = tmp_path / "project"
    logs = project / "logs"
    logs.mkdir(parents=True)
    (logs / "deploy.log").write_text("前次部署紀錄\n", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text(f"#!{sys.executable}\n{_FAKE_DOCKER}", encoding="utf-8")
    docker.chmod(0o700)
    source = (_ROOT / "deploy/scripts/deploy.sh").read_text(encoding="utf-8")
    target = 'PROJECT_DIR="/home/william/fatkai-api"'
    assert source.count(target) == 1, "只替換暫存執行目錄，其他腳本內容必須維持原樣"
    script = tmp_path / "deploy.sh"
    script.write_text(source.replace(target, f'PROJECT_DIR="{project}"'), encoding="utf-8")
    calls_path = tmp_path / "docker-calls.jsonl"
    env = {
        "PATH": f"{fake_bin}{os.pathsep}{os.defpath}",
        "GHCR_PAT": _TOKEN,
        "GITHUB_ACTOR": "test-actor",
        "COMPOSE_PROFILES": "workers" if workers else "",
        "FAKE_DOCKER_CALLS": str(calls_path),
        "FAKE_DOCKER_FAILURE": failure,
        **(extra_env or {}),
    }
    # 只執行由版本庫複製的腳本與測試產生的假 Docker，沒有外部輸入。
    result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(script)], env=env, capture_output=True, text=True, timeout=15, check=False
    )
    calls: list[DockerCall] = [json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines()]
    return DeployRun(result, calls, (logs / "deploy.log").read_text(), (logs / "deploy.log.1").read_text())


@pytest.mark.unit
@pytest.mark.parametrize("workers", [False, True])
def test_deploy_given_success_will_pass_token_by_stdin_rotate_log_and_deploy_enabled_services(
    tmp_path: Path, workers: bool
) -> None:
    run = _run_deploy(tmp_path, workers=workers)
    assert run.result.returncode == 0, run.result.stderr
    login = run.calls[0]
    assert login["args"] == ["login", "ghcr.io", "-u", "test-actor", "--password-stdin"]
    assert login["token_matches"] is True
    assert run.rotated_log == "前次部署紀錄\n"
    assert _TOKEN not in run.result.stdout + run.result.stderr + run.log
    assert all(_TOKEN not in " ".join(call["args"]) for call in run.calls)
    core_up = next(call for call in run.calls if call["args"][-1] == "--remove-orphans")
    assert core_up["profiles"] == ""
    worker_calls = [call for call in run.calls if call["args"][-2:] == ["pull", "image_toon"]]
    assert len(worker_calls) == int(workers)
    steps = [" ".join(call["args"][5:] if call["args"][0] == "compose" else call["args"]) for call in run.calls]
    expected = [
        "login ghcr.io -u test-actor --password-stdin",
        "pull backend",
        "inspect fatkai_api_backup",
        "inspect -f {{.State.Running}} fatkai_api_backup",
        "exec -u backupuser fatkai_api_backup /app/backup.sh",
        "up -d --build --wait --wait-timeout 180 --remove-orphans",
        "restart nginx",
        "config --services",
    ]
    if workers:
        expected.extend(["pull image_toon", "up -d --wait --wait-timeout 120 image_toon"])
    assert steps == [*expected, "image prune -f"]
    assert run.calls[-1]["args"] == ["image", "prune", "-f"]
    assert "部署成功" in run.log


@pytest.mark.unit
@pytest.mark.parametrize("failure", ["--password-stdin", "pull backend", "--remove-orphans", "restart nginx"])
def test_deploy_given_core_failure_will_exit_nonzero_collect_logs_and_skip_prune(tmp_path: Path, failure: str) -> None:
    run = _run_deploy(tmp_path, workers=True, failure=failure)
    assert run.result.returncode != 0
    assert run.calls[-1]["args"][-3:] == ["logs", "--tail=50", "backend"]
    assert not any(call["args"] == ["image", "prune", "-f"] for call in run.calls)
    assert "部署失敗" in run.log
    assert "部署成功" not in run.log
    assert _TOKEN not in run.result.stdout + run.result.stderr + run.log


@pytest.mark.unit
@pytest.mark.parametrize("failure", ["pull image_toon", "--wait-timeout 120 image_toon"])
def test_deploy_given_worker_failure_will_warn_collect_worker_logs_and_keep_api_success(
    tmp_path: Path, failure: str
) -> None:
    run = _run_deploy(tmp_path, workers=True, failure=failure)
    assert run.result.returncode == 0
    assert any(call["args"][-3:] == ["logs", "--tail=50", "image_toon"] for call in run.calls)
    assert run.calls[-1]["args"] == ["image", "prune", "-f"]
    assert "worker 部署失敗，API 不受影響" in run.result.stdout
    assert "部署成功" in run.log
    assert _TOKEN not in run.result.stdout + run.result.stderr + run.log


def _compose_up_called(run: DeployRun) -> bool:
    return any(call["args"][-1] == "--remove-orphans" for call in run.calls)


@pytest.mark.unit
def test_deploy_given_backup_failure_will_abort_before_compose_up(tmp_path: Path) -> None:
    run = _run_deploy(tmp_path, workers=False, failure="/app/backup.sh")
    assert run.result.returncode != 0
    assert not _compose_up_called(run)
    assert "部署前備份失敗" in run.result.stdout
    assert not any(call["args"] == ["image", "prune", "-f"] for call in run.calls)


@pytest.mark.unit
def test_deploy_given_backup_container_not_running_will_abort_before_compose_up(tmp_path: Path) -> None:
    run = _run_deploy(tmp_path, workers=False, extra_env={"FAKE_BACKUP_RUNNING": "false"})
    assert run.result.returncode != 0
    assert not _compose_up_called(run)
    assert not any(call["args"][:1] == ["exec"] for call in run.calls)
    assert "未執行" in run.result.stdout


@pytest.mark.unit
def test_deploy_given_no_backup_container_will_skip_backup_as_first_deploy(tmp_path: Path) -> None:
    run = _run_deploy(tmp_path, workers=False, extra_env={"FAKE_BACKUP_EXISTS": "0"})
    assert run.result.returncode == 0, run.result.stderr
    assert _compose_up_called(run)
    assert not any(call["args"][:1] == ["exec"] for call in run.calls)
    assert "首次部署" in run.result.stdout


@pytest.mark.unit
def test_deploy_given_no_backup_container_but_pg_volume_has_data_will_abort_before_compose_up(tmp_path: Path) -> None:
    """備份容器被誤刪但資料庫 volume 仍有資料時，不可當成首次部署而在 migration 前不備份。"""
    env = {"FAKE_BACKUP_EXISTS": "0", "FAKE_PG_VOLUME": "docker_fatkai_api_pg_data", "FAKE_PG_VOLUME_CONTENT": "18"}
    run = _run_deploy(tmp_path, workers=False, extra_env=env)
    assert run.result.returncode != 0
    assert not _compose_up_called(run)
    assert "已有資料" in run.result.stdout


@pytest.mark.unit
def test_deploy_given_no_backup_container_and_empty_pg_volume_will_skip_backup_as_first_deploy(tmp_path: Path) -> None:
    env = {"FAKE_BACKUP_EXISTS": "0", "FAKE_PG_VOLUME": "docker_fatkai_api_pg_data", "FAKE_PG_VOLUME_CONTENT": ""}
    run = _run_deploy(tmp_path, workers=False, extra_env=env)
    assert run.result.returncode == 0, run.result.stderr
    assert _compose_up_called(run)
    assert "首次部署" in run.result.stdout
