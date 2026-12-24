"""Bounded, passive download evidence for the active test command (Chromium CDP)."""
import json
import os
from pathlib import Path
import re
import shutil
import time

from .session import get_session_meta_file, get_steps_file
from .url_util import url_allowed

_GUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\Z")


def download_dir(session_id):
    # The existing profile cleanup also owns the contents of this directory.
    return Path(get_session_meta_file(session_id)).parent / ("profile_" + session_id) / "e2e-downloads"


class DownloadCapture:
    """Track download starts from the selected white-listed page, not from URL guesses.

    Chromium writes to the isolated session profile. The browser-provided filename is
    display metadata only. The code does not open, parse, execute or re-fetch the file.
    """
    def __init__(self, browser, page, session_id, prefixes):
        self.page = page
        self.session_id = session_id
        self.prefixes = prefixes
        self.events = {}
        self.frames = {}
        self.cdp = self.page_cdp = None
        self.available = False
        self.policy_applied = False
        try:
            if page.is_closed() or not self._allowed(page.url):
                return
            self.cdp = browser.new_browser_cdp_session()
            self.page_cdp = page.context.new_cdp_session(page)
            info = self.page_cdp.send("Target.getTargetInfo").get("targetInfo", {})
            self.policy_context = ({"browserContextId": info["browserContextId"]}
                                   if info.get("browserContextId") else {})
            self.page_cdp.on("Page.frameNavigated", self._navigated)
            self.page_cdp.on("Page.navigatedWithinDocument", self._same_document)
            self.page_cdp.on("Page.frameDetached", lambda event: self.frames.pop(event.get("frameId"), None))
            self.page_cdp.send("Page.enable")
            self._frame_tree(self.page_cdp.send("Page.getFrameTree")["frameTree"])
            # Chromium versions may deliver download notifications to the page session
            # as well as (or instead of) the separately attached browser session.
            self.page_cdp.on("Page.downloadWillBegin", self._started)
            self.page_cdp.on("Page.downloadProgress", self._progress)
            self.cdp.on("Browser.downloadWillBegin", self._started)
            self.cdp.on("Browser.downloadProgress", self._progress)
            directory = download_dir(session_id)
            if directory.resolve() != directory.absolute():
                raise OSError("Invalid download directory")
            directory.mkdir(parents=True, exist_ok=True)
            self.cdp.send("Browser.setDownloadBehavior", {
                "behavior": "allowAndName", "downloadPath": str(directory), "eventsEnabled": True,
                **self.policy_context,
            })
            self.policy_applied = True
            self.available = True
        except Exception:
            self.close()

    def _allowed(self, url):
        return url_allowed(url, self.prefixes)

    def _navigated(self, event):
        frame = event["frame"]
        self.frames[frame["id"]] = (frame.get("url", "") + (frame.get("urlFragment") or ""),
                                      frame.get("parentId"))

    def _same_document(self, event):
        frame_id = event.get("frameId")
        if frame_id in self.frames:
            _, parent = self.frames[frame_id]
            self.frames[frame_id] = (event.get("url", ""), parent)

    def _trusted_frame(self, frame_id):
        first = self.frames.get(frame_id)
        seen = set()
        while frame_id is not None:
            if frame_id in seen or frame_id not in self.frames:
                return None
            seen.add(frame_id)
            url, frame_id = self.frames[frame_id]
            if not self._allowed(url):
                return None
        return first[0] if first else None

    def _frame_tree(self, node):
        self._navigated(node)
        for child in node.get("childFrames", []):
            self._frame_tree(child)

    def _started(self, event):
        guid = event.get("guid", "")
        frame_url = self._trusted_frame(event.get("frameId"))
        source_url = self.page.url
        if not isinstance(guid, str) or not _GUID.fullmatch(guid) or not frame_url or not self._allowed(source_url):
            return
        url = event.get("url", "")
        if not isinstance(url, str):
            return
        if url.startswith(("blob:", "data:")):
            url = url.split(":", 1)[0] + ":<browser-generated>"
        if guid in self.events:
            return
        if not _destination_allowed(url, self.prefixes):
            # The event arrives after the request; reject evidence without collecting the target or filename.
            self.events[guid] = {"download_id": guid, "source_url": source_url,
                                 "source_frame_url": frame_url, "status": "out_of_scope", "ts": time.time()}
            return
        self.events[guid] = {
            "download_id": guid, "filename": str(event.get("suggestedFilename", "")),
            "url": url, "source_url": source_url, "source_frame_url": frame_url,
            "status": "pending", "ts": time.time(),
        }

    def _progress(self, event):
        row = self.events.get(event.get("guid"))
        if row is not None and row['status'] != 'out_of_scope':
            row["status"] = {"completed": "completed", "canceled": "canceled"}.get(event.get("state"), "pending")
            row["received_bytes"] = event.get("receivedBytes")
            row["total_bytes"] = event.get("totalBytes")

    def collect(self, wait_ms=0):
        if self.available and wait_ms:
            deadline = time.monotonic() + wait_ms / 1000
            while time.monotonic() < deadline:
                if self.events and all(row["status"] != "pending" for row in self.events.values()):
                    break
                try:
                    self.page.wait_for_timeout(min(100, max(1, round((deadline - time.monotonic()) * 1000))))
                except Exception:
                    break
        return [resolve_download(self.session_id, row, prefixes=self.prefixes) for row in self.events.values()]

    def close(self):
        if self.policy_applied and self.cdp is not None:
            try:
                self.cdp.send("Browser.setDownloadBehavior", {"behavior": "default", "eventsEnabled": False,
                                                              **self.policy_context})
            except Exception:
                # A lost connection cannot prove that the policy was reset.
                import sys
                print("WARN: Could not reset the session browser's download policy.", file=sys.stderr)
            finally:
                self.policy_applied = False
        for client in (self.page_cdp, self.cdp):
            if client is not None:
                try:
                    client.detach()
                except Exception:
                    pass
        self.page_cdp = self.cdp = None


def _destination_allowed(url, prefixes):
    return url in ('blob:<browser-generated>', 'data:<browser-generated>') or url_allowed(url, prefixes)


def _download_prefixes(session_id):
    try:
        with open(get_session_meta_file(session_id), encoding='utf-8') as stream:
            return json.load(stream).get('prefixes') or []
    except (OSError, ValueError, AttributeError):
        return []


def resolve_download(session_id, record, archive=None, *, prefixes=None):
    """Refresh a previously attributed download; never search other files or use its suggested name."""
    item = dict(record)
    guid = item.get("download_id", "")
    item.pop("file", None)
    if not isinstance(guid, str) or not _GUID.fullmatch(guid):
        item["status"] = "invalid"
        return item
    if prefixes is None:
        prefixes = _download_prefixes(session_id)
    if (item.get('status') == 'out_of_scope' or not url_allowed(item.get('source_url'), prefixes)
            or not url_allowed(item.get('source_frame_url'), prefixes)
            or not _destination_allowed(item.get('url'), prefixes)):
        return {'download_id': guid, 'status': 'out_of_scope'}
    if item.get("status") == "canceled":
        return item
    source = download_dir(session_id) / guid
    try:
        if source.is_symlink() or not source.is_file() or source.resolve().parent != download_dir(session_id).absolute():
            if item.get("status") == "completed":
                item["status"] = "unavailable"
            return item
        item["status"] = "completed"
        item["received_bytes"] = source.stat().st_size
        if archive is not None:
            dest = Path(archive) / (guid + ".download")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as inp:
                # Never replace an existing file/link or write outside this report.
                if dest.parent.resolve() != dest.parent.absolute():
                    raise OSError("invalid report downloads directory")
                if not dest.exists() and not dest.is_symlink():
                    with dest.open("xb") as out:
                        shutil.copyfileobj(inp, out)
                elif dest.is_symlink() or not dest.is_file():
                    raise OSError("invalid download evidence target")
            item["file"] = "downloads/" + dest.name
    except OSError:
        item["status"] = "unavailable"
    return item


def list_downloads(session_id):
    """Offline inspection; discovery is limited to the events already in steps.jsonl."""
    prefixes = _download_prefixes(session_id)
    with open(get_steps_file(session_id), encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                step = json.loads(line)
                for record in step.get("downloads", []):
                    yield {"step_seq": step["seq"], "gid": step.get("gid"),
                           **resolve_download(session_id, record, prefixes=prefixes)}
