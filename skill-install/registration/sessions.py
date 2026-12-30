import hashlib
from contextlib import contextmanager

from .protection import AccessStopped, access_dir, site_key, site_lock
from .records import origin


def login_dir(url):
    return (
        access_dir().parent
        / "browser"
        / hashlib.sha256(origin(url).encode()).hexdigest()
    )


def forget_login(url):
    import shutil

    folder = login_dir(url)
    if not folder.exists():
        return "没有该网站的专用浏览器资料"
    access_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    with site_lock(site_key(url)):
        shutil.rmtree(folder)
    return "已清除该网站的专用浏览器资料，未联网"


@contextmanager
def login_session(chromium, flags, url, remember, private):
    directory = login_dir(url)
    if private or not (remember or (directory / ".consent").is_file()):
        yield None
        return
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if remember:
        (directory / ".consent").touch(mode=0o600)
    # Never attach to the user's everyday Chrome or export browser credentials.
    options = {
        "offline": True,
        "headless": False,
        "args": flags,
        "service_workers": "block",
        "accept_downloads": False,
    }
    from playwright.sync_api import Error

    try:
        ctx = chromium.launch_persistent_context(
            str(directory), channel="chrome", **options
        )
    except Error:
        ctx = chromium.launch_persistent_context(str(directory), **options)
    try:
        if len(ctx.pages) != 1 or ctx.pages[0].url != "about:blank":
            raise AccessStopped("专用浏览器未打开空白页，已停止。")
        yield ctx
    finally:
        ctx.close()
