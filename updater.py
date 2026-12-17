import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from config import APP_VERSION, BASE_DIR, GITHUB_REPO


def _parse_version(v: str) -> tuple[int, ...]:
    clean = (v or "").strip().lstrip("vV")
    parts = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def check_for_update() -> dict:
    """Consulta a última Release no GitHub e compara com APP_VERSION."""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"PotenciaExpress/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {
                "update_available": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "message": "Nenhuma release publicada no GitHub ainda.",
            }
        return {"update_available": False, "current_version": APP_VERSION, "error": f"HTTP {exc.code}"}
    except Exception:
        return {"update_available": False, "current_version": APP_VERSION, "offline": True}

    latest_tag = str(data.get("tag_name") or "").strip()
    assets = data.get("assets") or []
    exe_asset = next(
        (a for a in assets if str(a.get("name", "")).lower().endswith(".exe")),
        None,
    )

    is_newer = bool(latest_tag) and _parse_version(latest_tag) > _parse_version(APP_VERSION)
    return {
        "update_available": is_newer and exe_asset is not None,
        "current_version": APP_VERSION,
        "latest_version": latest_tag.lstrip("vV") or APP_VERSION,
        "download_url": exe_asset.get("browser_download_url") if exe_asset else "",
        "release_notes": (data.get("body") or "").strip(),
        "html_url": data.get("html_url") or "",
    }


def download_and_apply_update(download_url: str) -> dict:
    """Baixa o novo .exe e agenda substituição automática após encerrar o processo atual."""
    if not download_url:
        raise ValueError("URL de download da atualização não informada.")

    if not getattr(sys, "frozen", False):
        raise RuntimeError("A atualização automática só funciona no executável (.exe).")

    current_exe = Path(sys.executable).resolve()
    new_exe = current_exe.with_name(current_exe.name + ".new")

    req = urllib.request.Request(download_url, headers={"User-Agent": f"PotenciaExpress/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        new_exe.write_bytes(resp.read())

    bat_path = BASE_DIR / "_update_potencia.bat"
    pid = os.getpid()
    bat_content = f"""@echo off
timeout /t 2 /nobreak >nul
:waitloop
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
    timeout /t 1 /nobreak >nul
    goto waitloop
)
move /Y "{new_exe}" "{current_exe}" >nul
start "" "{current_exe}"
del "%~f0"
"""
    bat_path.write_text(bat_content, encoding="utf-8")

    subprocess.Popen(
        ["cmd", "/c", str(bat_path)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )

    threading.Timer(0.6, lambda: os._exit(0)).start()
    return {"ok": True, "restarting": True}
