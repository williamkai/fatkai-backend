"""部署流程的靜態回歸保證：不讀取真實 secrets、不執行部署，只固定既有設計的安全界線。

刻意不涵蓋 known-design §40（job-scoped GHCR token 經 remote command line 傳遞）與 §14
（StrictHostKeyChecking=no）——兩者為已接受的決策，本測試不要求改寫。
"""

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = (_ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
_COMPOSE = (_ROOT / "deploy/docker/docker-compose-deploy.yml").read_text(encoding="utf-8")
_DEPLOY_SH = (_ROOT / "deploy/scripts/deploy.sh").read_text(encoding="utf-8")
_MIGRATION_ENV = (_ROOT / "deploy/migrations/env.py").read_text(encoding="utf-8")

_EXPECTED_PERMISSIONS = {
    "test": {"contents": "read"},
    "build-and-push": {"contents": "read", "packages": "write"},
    "deploy": {"contents": "read", "packages": "read"},
    "back-merge-to-dev": {"contents": "write"},
}


def _job_blocks(workflow: str) -> dict[str, str]:
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    matches = list(re.finditer(r"^  ([\w-]+):\n", jobs_section, flags=re.MULTILINE))
    return {
        match.group(1): jobs_section[match.end() : matches[i + 1].start() if i + 1 < len(matches) else None]
        for i, match in enumerate(matches)
    }


def _job_permissions(block: str) -> dict[str, str]:
    match = re.search(r"^    permissions:\n((?:      [\w-]+: \w+\n)+)", block, flags=re.MULTILINE)
    assert match is not None, "job 必須明確宣告 permissions"
    return dict(line.strip().split(": ") for line in match.group(1).splitlines())


@pytest.mark.unit
def test_workflow_given_each_job_will_declare_minimal_explicit_permissions() -> None:
    jobs = _job_blocks(_WORKFLOW)

    assert set(jobs) == set(_EXPECTED_PERMISSIONS)
    assert {name: _job_permissions(block) for name, block in jobs.items()} == _EXPECTED_PERMISSIONS
    assert "write-all" not in _WORKFLOW
    assert not re.search(r"^permissions:", _WORKFLOW, flags=re.MULTILINE), "不使用放寬到所有 job 的頂層 permissions"


@pytest.mark.unit
def test_workflow_given_secrets_will_never_be_echoed_to_log() -> None:
    for line in _WORKFLOW.splitlines():
        stripped = line.strip()
        if "secrets." in stripped and stripped.startswith(("echo", "run: echo", "printf 'secret")):
            pytest.fail(f"secret 不得直接輸出到 Actions log：{stripped}")
    assert "set -x" not in _WORKFLOW
    assert "ACTIONS_STEP_DEBUG" not in _WORKFLOW


@pytest.mark.unit
def test_deploy_script_given_ghcr_token_will_reach_docker_login_only_through_stdin() -> None:
    script_lines = [line.strip() for line in _DEPLOY_SH.splitlines()]
    token_lines = [line for line in script_lines if "GHCR_PAT" in line and not line.startswith("#")]

    assert token_lines == [
        'GHCR_PAT="${GHCR_PAT:?需要設定 GHCR_PAT}"',
        'echo "${GHCR_PAT}" | docker login ghcr.io -u "${GITHUB_ACTOR}" --password-stdin',
    ]
    assert not re.search(r"^\s*set\s+-\w*x", _DEPLOY_SH, flags=re.MULTILINE)
    login_lines = [line for line in _DEPLOY_SH.splitlines() if "docker login" in line]
    assert len(login_lines) == 1
    assert "--password-stdin" in login_lines[0]
    assert "--password " not in login_lines[0] and " -p " not in login_lines[0]


@pytest.mark.unit
def test_workflow_given_release_ref_will_validate_semver_tag_before_any_publish_step() -> None:
    build_block = _job_blocks(_WORKFLOW)["build-and-push"]
    first_step = build_block.split("    steps:\n", 1)[1].split("      - name:", 2)[1]
    assert first_step.startswith(" Validate release tag"), "ref 驗證必須是第一個 step，早於 push"

    pattern_match = re.search(r"=~ (\^refs/tags/v\[0-9\]\+.*?\$)\s*\]\]", build_block)
    assert pattern_match is not None
    pattern = re.compile(pattern_match.group(1).replace("[0-9]+", r"\d+"))
    assert pattern.match("refs/tags/v1.2.3")
    for bad in (
        "refs/tags/vbad.name.1",
        "refs/heads/dev",
        "refs/tags/v1.2",
        "refs/tags/v1.2.3-rc.1",
        "refs/tags/v1.2.3.4",
    ):
        assert pattern.match(bad) is None, bad


@pytest.mark.unit
def test_compose_given_image_toon_worker_will_use_dedicated_redis_user_not_default() -> None:
    """Worker 以專用 Redis 使用者連線；該使用者不得取得 @all 或 API auth 相關 key。"""
    assert "--aclfile" in _COMPOSE
    assert "--requirepass" not in _COMPOSE, "改用 aclfile 後不應再以全域 requirepass 啟動"

    worker_url = re.search(r"IMAGE_TOON_REDIS_URL=(\S+)", _COMPOSE)
    assert worker_url is not None
    assert "@" not in worker_url.group(1), "帳密不可直接放進 URL（未編碼），改由 worker 組裝"
    assert "IMAGE_TOON_REDIS_USERNAME=image_toon" in _COMPOSE
    assert "IMAGE_TOON_REDIS_PASSWORD=${IMAGE_TOON_REDIS_PASSWORD:?" in _COMPOSE
    assert "DATABASE__REDIS__PASSWORD" not in worker_url.group(1)

    acl_line = next(line for line in _COMPOSE.splitlines() if '"user image_toon on' in line)
    assert "-@all" in acl_line and "+@all" not in acl_line
    key_patterns = set(re.findall(r"~(\S+)", acl_line))
    assert key_patterns == {"jobs:image_toon", "jobs:image_toon:results", "jobs:image_toon:dead", "image_toon:models"}
    assert not any(key.startswith(("permission_epoch", "*", "system_modules")) for key in key_patterns)


@pytest.mark.unit
def test_compose_given_nginx_ports_will_bind_loopback_only() -> None:
    nginx_block = _COMPOSE.split("  nginx:\n", 1)[1].split("\n  # ====", 1)[0]
    ports = re.findall(r'^\s+- "([^"]*:80)"', nginx_block, flags=re.MULTILINE)

    assert ports == ["127.0.0.1:8080:80"], "nginx 只能綁 127.0.0.1，避免繞過 Cloudflare Tunnel 偽造 CF-Connecting-IP"


@pytest.mark.unit
def test_deploy_script_given_compose_up_will_run_backup_before_it_and_abort_on_failure() -> None:
    """部署前備份必須早於會觸發自動 migrate 的 compose up，且失敗要中止部署。"""
    call_match = re.search(r"^    backup_before_deploy \|\| exit 1$", _DEPLOY_SH, flags=re.MULTILINE)
    up_match = re.search(r"^    COMPOSE_PROFILES= docker compose .* up -d --build ", _DEPLOY_SH, flags=re.MULTILINE)
    assert call_match is not None, "主流程必須呼叫 backup_before_deploy 且失敗即 exit"
    assert up_match is not None
    assert call_match.start() < up_match.start(), "備份必須在 compose up 之前"

    func_body = _DEPLOY_SH.split("backup_before_deploy() {", 1)[1].split("\n}\n", 1)[0]
    assert "docker exec -u backupuser" in func_body and "/app/backup.sh" in func_body
    assert func_body.count("return 1") == 3, "資料 volume 已有資料、備份容器未執行與備份失敗都必須中止部署"
    assert "首次部署" in func_body, "容器不存在時必須跳過並說明"


@pytest.mark.unit
def test_migration_env_given_online_engine_will_set_lock_timeout_but_not_statement_timeout() -> None:
    assert re.search(r'^_MIGRATION_LOCK_TIMEOUT_MS = "\d+"$', _MIGRATION_ENV, flags=re.MULTILINE)
    assert '"server_settings": {"lock_timeout": _MIGRATION_LOCK_TIMEOUT_MS}' in _MIGRATION_ENV
    assert "statement_timeout" not in _MIGRATION_ENV.replace("不設 statement_timeout", ""), (
        "資料型 migration 可能很久，不得設 statement_timeout"
    )
    online_part = _MIGRATION_ENV.split("async def run_async_migrations", 1)[1]
    assert "connect_args" in online_part.split("def run_migrations_online", 1)[0]
