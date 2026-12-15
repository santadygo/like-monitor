"""GitHub Actions 触发与安全配置。

令牌只从以下两处读取：
1. 环境变量 PANEL_METRICS_GITHUB_PAT（优先）；
2. data/github_pat 文件（已被 .gitignore 忽略）。

任何接口都只返回「已配置/未配置」和来源，不返回令牌、令牌长度或前后缀。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from panel_metrics import config

PAT_ENV = "PANEL_METRICS_GITHUB_PAT"
PAT_ENV_FALLBACK = "GITHUB_PAT"
DEFAULT_REPO = "santadygo/panel-metrics"
DEFAULT_WORKFLOW = "collect.yml"
DEFAULT_REF = "main"
API = "https://api.github.com"
PAT_RE = re.compile(r"^(github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,})$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class GithubConfigError(Exception):
    """可安全展示给界面的 GitHub 配置错误（不含令牌）。"""


def _pat_path(cfg: dict) -> Path:
    return config.resolve(cfg.get("github_pat_file") or "data/github_pat")


def _read_pat(cfg: dict) -> tuple[str, str]:
    for name in (PAT_ENV, PAT_ENV_FALLBACK):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value, "env"
    try:
        path = _pat_path(cfg)
        if path.exists():
            value = path.read_text(encoding="utf-8", errors="ignore").strip()
            if value:
                return value, "file"
    except OSError:
        pass
    return "", "none"


def pat_status(cfg: dict) -> dict:
    token, source = _read_pat(cfg)
    if not token:
        return {
            "configured": False,
            "source": "none",
            "label": "未配置",
            "message": f"设置环境变量 {PAT_ENV}，或写入 data/github_pat",
        }
    if not PAT_RE.match(token):
        return {
            "configured": False,
            "source": "invalid",
            "label": "配置格式不正确",
            "message": "只支持 ghp_ / gho_ / github_pat_ 等 GitHub 令牌",
        }
    return {
        "configured": True,
        "source": source,
        "label": "已配置",
        "message": "令牌只从安全配置读取，不会发送到页面",
    }


def _settings(cfg: dict) -> tuple[str, str, str]:
    repo = str(cfg.get("github_repo") or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO)
    workflow = str(cfg.get("github_workflow") or DEFAULT_WORKFLOW)
    ref = str(cfg.get("github_ref") or DEFAULT_REF)
    if not REPO_RE.match(repo):
        raise GithubConfigError("仓库格式应为 owner/repo")
    if not workflow.strip("/"):
        raise GithubConfigError("工作流文件不能为空")
    if not ref.strip():
        raise GithubConfigError("分支不能为空")
    return repo, workflow, ref


def _request_json(path: str, token: str, method: str = "GET",
                  payload: dict | None = None) -> tuple[int, dict]:
    body = None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "panel-metrics",
    }
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{API}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read(2 * 1024 * 1024)
            try:
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, ValueError):
                data = {}
            return int(resp.status), data if isinstance(data, dict) else {}
    except urllib.error.HTTPError as exc:
        # 不把响应体写进异常：错误体可能被中间层附加其他内容。
        raise GithubConfigError(f"GitHub API 返回 HTTP {exc.code}") from None
    except urllib.error.URLError:
        raise GithubConfigError("无法连接 GitHub API，请检查网络或代理") from None
    except OSError:
        raise GithubConfigError("读取 GitHub API 响应失败") from None


def load_config(cfg: dict) -> dict:
    """返回可自动填写到页面的非敏感字段；没有 PAT 也返回默认值。"""
    repo, workflow, ref = _settings(cfg)
    status = pat_status(cfg)
    result = {
        "pat": status,
        "repository": repo,
        "workflow": workflow,
        "ref": ref,
        "workflow_name": "",
        "default_branch": "",
        "verified": False,
        "message": status["message"],
    }
    if not status["configured"]:
        return result

    token, _ = _read_pat(cfg)
    try:
        code, repo_data = _request_json(f"/repos/{repo}", token)
        if code != 200:
            raise GithubConfigError(f"仓库读取失败（HTTP {code}）")
        full_name = str(repo_data.get("full_name") or repo)
        default_branch = str(repo_data.get("default_branch") or ref)
        workflow_path = workflow.strip("/")
        code, wf_data = _request_json(
            f"/repos/{full_name}/actions/workflows/{urllib.parse.quote(workflow_path, safe='')}",
            token,
        )
        if code != 200:
            raise GithubConfigError(f"工作流读取失败（HTTP {code}）")
        result.update({
            "repository": full_name,
            "workflow": str(wf_data.get("path") or workflow_path).rsplit("/", 1)[-1],
            "ref": default_branch or ref,
            "workflow_name": str(wf_data.get("name") or ""),
            "default_branch": default_branch,
            "verified": True,
            "message": "已从 GitHub 安全读取仓库与工作流信息",
        })
    except GithubConfigError as exc:
        result["message"] = str(exc)
    return result


def runs(cfg: dict, limit: int = 8, workflow: str | None = None) -> dict:
    """读取最近的 Actions 运行记录；只返回展示所需字段，不含令牌。"""
    repo, default_workflow, _ = _settings(cfg)
    status = pat_status(cfg)
    limit = max(1, min(20, int(limit or 8)))
    if not status["configured"]:
        return {
            "configured": False,
            "repository": repo,
            "workflow": workflow or default_workflow,
            "runs": [],
            "message": "PAT 未配置，无法读取 Actions 运行状态",
        }
    token, _ = _read_pat(cfg)
    chosen_workflow = (workflow or default_workflow).strip().strip("/")
    code, data = _request_json(
        f"/repos/{repo}/actions/runs?per_page={min(30, limit * 3)}", token
    )
    if code != 200:
        raise GithubConfigError(f"读取运行记录失败（HTTP {code}）")
    workflow_path = f".github/workflows/{chosen_workflow}"
    rows = []
    for run in data.get("workflow_runs") or []:
        path = str(run.get("path") or "")
        if chosen_workflow and path and path != workflow_path:
            continue
        rows.append({
            "id": run.get("id"),
            "name": run.get("name") or "",
            "display_title": run.get("display_title") or "",
            "status": run.get("status") or "",
            "conclusion": run.get("conclusion") or "",
            "event": run.get("event") or "",
            "branch": run.get("head_branch") or "",
            "run_number": run.get("run_number"),
            "created_at": run.get("created_at") or "",
            "updated_at": run.get("updated_at") or "",
            "html_url": run.get("html_url") or "",
        })
        if len(rows) >= limit:
            break
    return {
        "configured": True,
        "repository": repo,
        "workflow": chosen_workflow,
        "runs": rows,
        "message": "已读取最近运行记录" if rows else "还没有匹配的工作流运行记录",
    }


def dispatch(cfg: dict, ref: str | None = None, workflow: str | None = None) -> dict:
    repo, default_workflow, default_ref = _settings(cfg)
    status = pat_status(cfg)
    if not status["configured"]:
        raise GithubConfigError("GitHub PAT 未配置，无法触发")
    token, _ = _read_pat(cfg)
    chosen_ref = (ref or default_ref).strip()
    chosen_workflow = (workflow or default_workflow).strip().strip("/")
    if not chosen_ref:
        raise GithubConfigError("分支不能为空")
    if not chosen_workflow:
        raise GithubConfigError("工作流文件不能为空")
    code, _ = _request_json(
        f"/repos/{repo}/actions/workflows/{urllib.parse.quote(chosen_workflow, safe='')}/dispatches",
        token,
        method="POST",
        payload={"ref": chosen_ref},
    )
    if code not in (200, 201, 204):
        raise GithubConfigError(f"触发失败（HTTP {code}）")
    return {
        "message": f"已触发 {repo} / {chosen_workflow}（{chosen_ref}）",
        "http_status": code,
        "repository": repo,
        "workflow": chosen_workflow,
        "ref": chosen_ref,
    }
