"""部署流程的靜態回歸保證（R-119）：不讀取真實 secrets、不執行部署，只固定既有設計的安全界線。

刻意不涵蓋 known-design §40（job-scoped GHCR token 經 remote command line 傳遞）與 §14
（StrictHostKeyChecking=no）——兩者為已接受的決策，本測試不要求改寫。
"""

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = (_ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
_DEPLOY_SH = (_ROOT / "deploy/scripts/deploy.sh").read_text(encoding="utf-8")

_EXPECTED_PERMISSIONS = {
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
