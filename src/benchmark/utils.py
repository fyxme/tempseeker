from __future__ import annotations

import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable, List, Tuple, Dict, Optional
from urllib.parse import urlparse, unquote
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
import time

# chatgpt code - cbf changing, its good for what we need it for
def download_files(
    urls: Iterable[str],
    dest_dir: str | os.PathLike,
    *,
    max_workers: int = 4,
    timeout: int = 30,
    retries: int = 2,
    backoff: float = 1.8,
    overwrite: bool = False,
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
) -> Dict[str, Tuple[bool, Optional[str]]]:
    """
    Download multiple files concurrently and save them to `dest_dir`.

    Parameters
    ----------
    urls : iterable of str
        The list of URLs to download.
    dest_dir : str | PathLike
        Target directory. Created if it doesn't exist.
    max_workers : int
        Number of parallel downloads (threads).
    timeout : int
        Per-request timeout in seconds.
    retries : int
        Retry attempts per URL (in addition to the first try).
    backoff : float
        Exponential backoff factor between retries.
    overwrite : bool
        If False, auto-suffix filenames to avoid overwriting.
    user_agent : str
        User-Agent header to send.

    Returns
    -------
    dict
        Mapping of url -> (success: bool, path_or_error: str|None).
        On success, the second item is the saved file path.
        On failure, it's an error message.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    def _filename_from_headers(disposition: Optional[str]) -> Optional[str]:
        if not disposition:
            return None
        # Try RFC 5987/6266 filename* first
        m = re.search(r'filename\*\s*=\s*[^\'"]*\'[^\'"]*\'([^;]+)', disposition, flags=re.I)
        if m:
            return unquote(m.group(1).strip())
        # Fallback: filename="..."
        m = re.search(r'filename\s*=\s*"([^"]+)"', disposition, flags=re.I)
        if m:
            return m.group(1).strip()
        # Fallback: filename=bare
        m = re.search(r'filename\s*=\s*([^;]+)', disposition, flags=re.I)
        if m:
            return m.group(1).strip().strip("'")
        return None

    def _filename_from_url(u: str) -> str:
        path = urlparse(u).path
        name = unquote(Path(path).name)
        return name or "download"

    def _sanitize(name: str) -> str:
        # Remove control characters and reserved characters on common OSes
        name = re.sub(r"[\x00-\x1f]", "", name)
        name = re.sub(r'[\\/:*?"<>|]', "_", name)
        name = name.strip()
        return name or "download"

    def _unique_path(base_dir: Path, name: str) -> Path:
        p = base_dir / name
        if overwrite or not p.exists():
            return p
        stem, suffix = os.path.splitext(name)
        i = 1
        while True:
            cand = base_dir / f"{stem} ({i}){suffix}"
            if not cand.exists():
                return cand
            i += 1

    def _download_one(url: str) -> Tuple[bool, str]:
        attempt = 0
        last_err = ""
        while attempt <= retries:
            try:
                req = Request(url, headers={"User-Agent": user_agent})
                with urlopen(req, timeout=timeout) as resp:
                    # Decide filename
                    disp = resp.headers.get("Content-Disposition")
                    fname = _filename_from_headers(disp) or _filename_from_url(url)
                    fname = _sanitize(fname)
                    out_path = _unique_path(dest, fname)

                    # Write to a temp file, then atomically move
                    with tempfile.NamedTemporaryFile(delete=False, dir=dest) as tmp:
                        tmp_path = Path(tmp.name)
                        # Stream to disk
                        chunk = resp.read(64 * 1024)
                        while chunk:
                            tmp.write(chunk)
                            chunk = resp.read(64 * 1024)

                    tmp_path.replace(out_path)  # atomic on same filesystem
                    return True, str(out_path)
            except (HTTPError, URLError, TimeoutError) as e:
                last_err = f"{type(e).__name__}: {e}"
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
            attempt += 1
            if attempt <= retries:
                time.sleep((backoff ** attempt))
        return False, last_err or "Unknown error"

    results: Dict[str, Tuple[bool, Optional[str]]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        future_map = {ex.submit(_download_one, u): u for u in urls}
        for fut in as_completed(future_map):
            url = future_map[fut]
            try:
                ok, info = fut.result()
                results[url] = (ok, info)
            except Exception as e:
                results[url] = (False, f"Unexpected error: {e}")
    return results

def download_task_files(urls, base_dir, task_id):
    target_dir = os.path.join(base_dir, task_id)
    if not os.path.exists(target_dir):
        os.mkdir(target_dir)

    return download_files(urls, target_dir)
