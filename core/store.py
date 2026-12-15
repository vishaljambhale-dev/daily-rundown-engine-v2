"""Read/write text files in the repo's data branch via the GitHub Contents API.

Every write passes the file's last-seen SHA, so two people saving at once
cannot silently overwrite each other: the second write raises ConflictError.
LocalStore offers the same interface on disk (tests, or running without secrets).
"""
import base64
import hashlib
from pathlib import Path

import requests

API = "https://api.github.com"


class StoreError(Exception):
    pass


class ConflictError(StoreError):
    pass


class GitHubStore:
    def __init__(self, repo: str, branch: str, token: str, session=None):
        if not (repo and branch and token):
            raise StoreError("GITHUB_REPO, DATA_BRANCH and GITHUB_TOKEN must all be set")
        self.repo, self.branch = repo, branch
        self.http = session or requests.Session()
        self.headers = {"Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def _url(self, path: str) -> str:
        return f"{API}/repos/{self.repo}/{path}"

    def ensure_branch(self) -> None:
        r = self.http.get(self._url(f"branches/{self.branch}"), headers=self.headers, timeout=20)
        if r.status_code == 200:
            return
        if r.status_code != 404:
            raise StoreError(f"checking branch failed: HTTP {r.status_code} {r.text[:200]}")
        repo = self.http.get(self._url("").rstrip("/"), headers=self.headers, timeout=20)
        if repo.status_code != 200:
            raise StoreError(
                f"reading repo '{self.repo}' failed: HTTP {repo.status_code}. "
                "404 means the name is wrong or the token has no access to this repo; "
                "401 means the token is invalid or expired.")
        default = repo.json()["default_branch"]
        ref = self.http.get(self._url(f"git/ref/heads/{default}"), headers=self.headers, timeout=20)
        if ref.status_code != 200:
            raise StoreError(f"reading {default} failed: HTTP {ref.status_code}")
        made = self.http.post(self._url("git/refs"), headers=self.headers, timeout=20,
                              json={"ref": f"refs/heads/{self.branch}", "sha": ref.json()["object"]["sha"]})
        if made.status_code not in (200, 201):
            raise StoreError(f"creating branch {self.branch} failed: HTTP {made.status_code} {made.text[:200]}")

    def read_text(self, path: str) -> tuple[str | None, str | None]:
        r = self.http.get(self._url(f"contents/{path}"), params={"ref": self.branch},
                          headers=self.headers, timeout=20)
        if r.status_code == 404:
            return None, None
        if r.status_code != 200:
            raise StoreError(f"reading {path} failed: HTTP {r.status_code} {r.text[:200]}")
        meta = r.json()
        content = meta.get("content") or ""
        if meta.get("encoding") != "base64" or not content:      # files over 1 MB
            blob = self.http.get(meta["git_url"], headers=self.headers, timeout=30)
            if blob.status_code != 200:
                raise StoreError(f"reading large file {path} failed: HTTP {blob.status_code}")
            content = blob.json()["content"]
        return base64.b64decode(content).decode("utf-8"), meta["sha"]

    def write_text(self, path: str, text: str, message: str, sha: str | None) -> str:
        body = {"message": message, "branch": self.branch,
                "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha
        r = self.http.put(self._url(f"contents/{path}"), json=body, headers=self.headers, timeout=30)
        if r.status_code in (409, 422):
            raise ConflictError(f"{path} was changed by someone else since it was loaded")
        if r.status_code not in (200, 201):
            raise StoreError(f"writing {path} failed: HTTP {r.status_code} {r.text[:200]}")
        return r.json()["content"]["sha"]


class LocalStore:
    def __init__(self, root):
        self.root = Path(root)

    def ensure_branch(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _sha(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def read_text(self, path: str):
        p = self.root / path
        if not p.exists():
            return None, None
        text = p.read_text(encoding="utf-8")
        return text, self._sha(text)

    def write_text(self, path: str, text: str, message: str, sha: str | None) -> str:
        current, cur_sha = self.read_text(path)
        if current is not None and sha != cur_sha:
            raise ConflictError(f"{path} was changed by someone else since it was loaded")
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return self._sha(text)
